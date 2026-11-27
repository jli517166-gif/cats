"""Publish the textures referenced by an FBX as files Unity can import immediately."""

from contextlib import contextmanager
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

import bpy
from bpy_extras.node_shader_utils import PrincipledBSDFWrapper


def check_source_names(objects):
    """Blender embeds once per destination filename, so reject conflicting source images early."""
    from io_scene_fbx.export_fbx_bin import PRINCIPLED_TEXTURE_SOCKETS_TO_FBX, _get_image_filepath

    materials = {slot.material for obj in objects if obj.type == 'MESH'
                 for slot in obj.material_slots if slot.material}
    by_name = {}
    for material in materials:
        shader = PrincipledBSDFWrapper(material, is_readonly=True)
        for socket, _ in PRINCIPLED_TEXTURE_SOCKETS_TO_FBX:
            texture = getattr(shader, socket)
            if texture is None or texture.image is None:
                continue
            image = texture.image
            source = bpy.path.abspath(_get_image_filepath(image), library=image.library)
            by_name.setdefault(PureWindowsPath(source).name.casefold(), {})[image] = source

    for name, images in by_name.items():
        if len(images) < 2:
            continue
        first = None
        for image, filepath in images.items():
            data = image.packed_file.data if image.packed_file else Path(filepath).read_bytes()
            if first is not None and first != data:
                raise ValueError('Different textures share the FBX filename %s. Rename one before export.' % name)
            first = data
    print('Unity texture export checked %d image filename(s).' % len(by_name))


def _embedded_textures(fbx):
    """Read native FBX Video records so sidecars match the exact references Unity sees."""
    from io_scene_fbx import parse_fbx

    root, _ = parse_fbx.parse(str(fbx))
    objects = next(element for element in root.elems if element.id == b'Objects')
    media_folder = fbx.stem + '.fbm'
    names = {}
    payloads = {}
    seen = 0
    for video in (element for element in objects.elems if element.id == b'Video'):
        seen += 1
        fields = {item.id: item.props[0] for item in video.elems if item.props}
        relative = PureWindowsPath(fields[b'RelativeFilename'].decode('utf-8'))
        if (relative.drive or relative.root or len(relative.parts) != 2
                or relative.parts[0] != media_folder or relative.name in ('', '.', '..')
                or ':' in relative.name):
            raise ValueError('Unexpected FBX texture path: %s' % relative)
        key = relative.name.casefold()
        previous = names.setdefault(key, relative.name)
        if previous != relative.name:
            raise ValueError('FBX texture paths differ only in letter case: %s, %s' % (previous, relative.name))
        payload = fields.get(b'Content')
        if payload:
            if key in payloads and payloads[key] != payload:
                raise ValueError('Conflicting embedded textures share the filename %s' % relative.name)
            payloads[key] = payload
    missing = sorted(names[key] for key in names.keys() - payloads.keys())
    if missing:
        raise ValueError('Textures have no embedded data: %s' % ', '.join(missing))
    print('Unity texture export read %d FBX image record(s), %d unique texture(s).' % (seen, len(payloads)))
    return {names[key]: data for key, data in payloads.items()}


@contextmanager
def staged_fbx(filepath, enabled):
    """Use the final basename so the FBX retains a portable relative .fbm reference."""
    if not enabled:
        yield filepath
        return
    target = Path(filepath).absolute()
    with TemporaryDirectory(prefix='.cats-fbx-', dir=target.parent) as folder:
        yield str(Path(folder) / target.name)


def publish(staged_filepath, filepath):
    """Check every sidecar before publishing and keep existing images and Unity metadata intact."""
    staged, target = Path(staged_filepath), Path(filepath).absolute()
    textures = _embedded_textures(staged)
    folder = target.with_suffix('.fbm')
    staged_mapping = staged.with_suffix('.cats-humanoid.json')
    mapping = target.with_suffix('.cats-humanoid.json')
    if target.is_dir() or mapping.is_dir():
        raise ValueError('The FBX or its Humanoid mapping already exists as a directory.')
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise ValueError('Invalid Unity texture folder: %s' % folder)
    existing = {entry.name.casefold(): entry for entry in folder.iterdir()} if folder.exists() else {}
    pending = {}
    for name, payload in textures.items():
        current = existing.get(name.casefold())
        if current is None:
            pending[folder / name] = payload
        elif not current.is_file() or current.is_symlink() or current.read_bytes() != payload:
            raise ValueError('Existing Unity texture differs: %s. Use a new FBX name or folder.' % current)

    created = []
    mapping_backup = staged.parent / 'original-chest-mapping'
    mapping_committed = False
    try:
        if pending:
            folder.mkdir(exist_ok=True)
        for path, payload in pending.items():
            with path.open('xb') as out:
                created.append(path)
                out.write(payload)
        if staged_mapping.is_file():
            if mapping.is_file():
                mapping_backup.write_bytes(mapping.read_bytes())
            staged_mapping.replace(mapping)
            mapping_committed = True
        staged.replace(target)
    except OSError:
        if mapping_committed:
            if mapping_backup.is_file():
                mapping_backup.replace(mapping)
            else:
                mapping.unlink()
        for path in created:
            path.unlink(missing_ok=True)
        raise
    print('Unity texture export wrote %d image file(s), reused %d.' %
          (len(created), len(textures) - len(created)))
    return len(textures)
