"""Exercise the dedicated VRChat export entry point and preserve existing scene/material data."""
import hashlib
from pathlib import Path
import sys
from unittest.mock import patch
import bpy

source, samples, output, model = sys.argv[sys.argv.index('--') + 1:]
sys.path.insert(0, source)
import cats
cats.register()
from cats.tools.unity_texture_package import _embedded_textures, publish, staged_fbx

def fingerprint():
    """Confirm export leaves the repaired meshes, bones and image paths unchanged."""
    return (
        sorted((o.name,len(o.data.vertices),len(o.data.polygons)) for o in bpy.context.scene.objects if o.type=='MESH'),
        sorted((o.name,b.name,tuple(b.head_local),tuple(b.tail_local)) for o in bpy.context.scene.objects if o.type=='ARMATURE' for b in o.data.bones),
        sorted((i.name,i.filepath,bool(i.packed_file)) for i in bpy.data.images),
    )

def export(target, package=True):
    """Run the same operator and defaults reached by the Blender panel."""
    return bpy.ops.cats_importer.export_model('EXEC_DEFAULT', filepath=str(target), action='NO_CHECK',
                                             vrchat_armature=rig.name, unity_texture_files=package,
                                             embed_textures=not package)

def sha(path):
    """Use exact contents to detect any accidental FBX or texture replacement."""
    return hashlib.sha256(path.read_bytes()).hexdigest()

path = Path(output) / model
path.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=str(Path(samples)/model/'Blender-Display.blend'),use_scripts=False)
rig=max((o for o in bpy.context.scene.objects if o.type=='ARMATURE'),key=lambda o:len(o.data.bones))
base=fingerprint()
fbx=path/(model+'.fbx')
assert export(fbx)=={'FINISHED'}
expected={'Sigrid':5,'CampusLead':3}[model]
tex=fbx.with_suffix('.fbm')
payloads=_embedded_textures(fbx)
assert len(payloads)==expected
assert set(p.name for p in tex.iterdir())==payloads.keys()
for filename,payload in payloads.items():
    assert (tex/filename).read_bytes()==payload
assert fbx.with_suffix('.cats-humanoid.json').exists()
hashes={p.name:sha(p) for p in tex.iterdir()}
assert export(fbx)=={'FINISHED'}
assert {p.name:sha(p) for p in tex.iterdir()}==hashes
assert fingerprint()==base

# An export in another folder must not replace a conflicting image or existing FBX.
conflict=path/'conflict'
conflict.mkdir()
old=conflict/fbx.name
old.write_bytes(b'previous fbx')
bad_dir=old.with_suffix('.fbm')
bad_dir.mkdir()
bad_name=next(iter(payloads))
old_image=bad_dir/bad_name
old_image.write_bytes(b'edited in Unity')
try:
    result=export(old)
except RuntimeError as error:
    assert 'Existing Unity texture differs' in str(error), str(error)
else:
    assert result=={'CANCELLED'}
assert old.read_bytes()==b'previous fbx'
assert old_image.read_bytes()==b'edited in Unity'
assert not old.with_suffix('.cats-humanoid.json').exists()
assert list(bad_dir.iterdir())==[old_image]
assert not list(path.rglob('.cats-fbx-*'))

# A locked FBX can fail after the mapping has been written. Roll back the mapping
# and only the files created by this attempt.
locked = path / 'locked'
locked.mkdir()
target = locked / fbx.name
target.write_bytes(b'previous fbx')
mapping = target.with_suffix('.cats-humanoid.json')
mapping.write_bytes(b'previous mapping')
replace = Path.replace


def deny_fbx_replace(source, destination):
    """Inject the final filesystem failure without preventing the mapping rollback."""
    if source.suffix == '.fbx':
        raise PermissionError('locked FBX')
    return replace(source, destination)


with staged_fbx(str(target), True) as output:
    staged = Path(output)
    staged.write_bytes(fbx.read_bytes())
    staged.with_suffix('.cats-humanoid.json').write_bytes(b'new mapping')
    try:
        with patch.object(Path, 'replace', deny_fbx_replace):
            publish(output, str(target))
    except PermissionError as error:
        assert str(error) == 'locked FBX'
    else:
        raise AssertionError('The locked export should fail.')
assert target.read_bytes() == b'previous fbx'
assert mapping.read_bytes() == b'previous mapping'
assert not any(target.with_suffix('.fbm').iterdir())

embedded_only=path/(model+'-embedded-only.fbx')
assert export(embedded_only,package=False)=={'FINISHED'}
assert not embedded_only.with_suffix('.fbm').exists()
assert fingerprint()==base
print('UNITY_TEXTURE_PACKAGE_OK',bpy.app.version_string,model,expected,hashes)
