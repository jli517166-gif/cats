#!/usr/bin/env python3
"""Build the two release archives.

Layout rules (both learned the hard way):

* the legacy archive contains the add-on inside a ``cats/`` folder, which is what
  "Install from File" expects;
* the extension archive contains ``blender_manifest.toml`` and the module files **at the ZIP root** -
  Blender creates the ``<manifest id>/`` folder itself, so wrapping the files in a folder of that
  name produced ``cats_blender_plugin/cats_blender_plugin`` and the add-on refused to load.

Entries are always written with forward slashes (``Compress-Archive`` writes backslashes, which
breaks extraction on Linux and macOS).
"""
import argparse
import hashlib
import io
import os
import shutil
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(ROOT, 'build_gpt', 'cats')
MANIFEST = os.path.join(SOURCE, 'blender_manifest.toml')
SKIP = {'.gitignore', '.travis.yml'}


def collect():
    files = []
    for folder, _, names in os.walk(SOURCE):
        if '__pycache__' in folder:
            continue
        for name in sorted(names):
            if name.endswith(('.pyc', '.pyo')) or name in SKIP:
                continue
            path = os.path.join(folder, name)
            files.append((path, os.path.relpath(path, SOURCE).replace('\\', '/')))
    return files


def extension_id():
    with io.open(MANIFEST, encoding='utf-8') as handle:
        for line in handle:
            if line.strip().startswith('id'):
                return line.split('=', 1)[1].strip().strip('"')
    raise SystemExit('blender_manifest.toml has no id')


def sha256(path):
    digest = hashlib.sha256()
    with io.open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description='build the CATS release archives')
    parser.add_argument('--dist', default=os.path.join(ROOT, 'dist'))
    parser.add_argument('--delivery', default=r'E:\BaiduNetdiskDownload')
    parser.add_argument('--no-delivery', action='store_true')
    args = parser.parse_args()

    files = collect()
    if not files:
        raise SystemExit('nothing to package - is build_gpt/cats present?')
    if not os.path.isfile(MANIFEST):
        raise SystemExit('blender_manifest.toml is missing from %s' % SOURCE)

    os.makedirs(args.dist, exist_ok=True)
    legacy = os.path.join(args.dist, 'cats-blender-plugin-5.0-blender52.zip')
    extension = os.path.join(args.dist, 'cats-blender-plugin-5.0-extension.zip')
    identifier = extension_id()

    with zipfile.ZipFile(legacy, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path, relative in files:
            archive.write(path, 'cats/' + relative)
    with zipfile.ZipFile(extension, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path, relative in files:
            archive.write(path, relative)

    lines = ['%s  %s' % (sha256(legacy), os.path.basename(legacy)),
             '%s  %s' % (sha256(extension), os.path.basename(extension))]
    sums = os.path.join(args.dist, 'SHA256SUMS.txt')
    with io.open(sums, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('\n'.join(lines) + '\n')

    # --- verification -------------------------------------------------------------------------
    payload = len(files)
    with zipfile.ZipFile(legacy) as archive:
        names = [n for n in archive.namelist() if not n.endswith('/')]
        assert archive.testzip() is None, 'legacy archive is corrupt'
        assert len(names) == len(set(names)), 'legacy archive contains duplicate entries'
        assert all(n.startswith('cats/') for n in names), 'legacy entries must live under cats/'
        assert 'cats/__init__.py' in names, 'legacy archive lacks cats/__init__.py'
        assert len(names) == payload, 'legacy payload count mismatch'
        print('LEGACY   entries=%d root=cats/ pycache=%d' % (
            len(names), len([n for n in names if '__pycache__' in n or n.endswith('.pyc')])))
    with zipfile.ZipFile(extension) as archive:
        names = [n for n in archive.namelist() if not n.endswith('/')]
        assert archive.testzip() is None, 'extension archive is corrupt'
        assert len(names) == len(set(names)), 'extension archive contains duplicate entries'
        assert len(names) == payload, 'extension payload count mismatch'
        assert 'blender_manifest.toml' in names, 'manifest must sit at the ZIP root'
        assert '__init__.py' in names, 'module files must sit at the ZIP root, not in a sub folder'
        assert not any(n.startswith(identifier + '/') for n in names), \
            'do not wrap the payload in %s/ - Blender creates that folder itself' % identifier
        assert not any('\\' in n for n in archive.namelist()), 'entries must use forward slashes'
        print('EXTENSION entries=%d manifest=root module=root id=%s pycache=%d' % (
            len(names), identifier,
            len([n for n in names if '__pycache__' in n or n.endswith('.pyc')])))

    if not args.no_delivery:
        release_dir = os.path.join(args.delivery, '正式发布')
        os.makedirs(release_dir, exist_ok=True)
        keep = {os.path.basename(legacy), os.path.basename(extension), 'SHA256SUMS.txt'}
        for folder in (args.delivery, release_dir):
            for name in os.listdir(folder):
                if name.startswith('cats-blender-plugin') and name not in keep:
                    os.remove(os.path.join(folder, name))
        for folder in (args.delivery, release_dir):
            for name in keep:
                shutil.copy2(os.path.join(args.dist, name), os.path.join(folder, name))
        print('DELIVERED %s' % args.delivery)

    print('SHA256')
    for line in lines:
        print('  ' + line)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
