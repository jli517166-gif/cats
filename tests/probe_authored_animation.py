"""Protect user-designated finished rigs when automatic controller generation is enabled."""
import hashlib
import json
from pathlib import Path
import sys
import bpy

source, helpers, model, output = sys.argv[sys.argv.index('--') + 1:]
sys.path[:0] = [source, helpers]
for module in ('bl_ext.user_default.mmd_tools', 'cats'):
    assert bpy.ops.preferences.addon_enable(module=module) == {'FINISHED'}
from verify_repair import activate, armature_for_scene, open_fixture
from cats.tools import common, mmd_physics

def signature(rig):
    """Compare existing binding and controller data exactly, excluding physics helpers explicitly removed by repair."""
    meshes = [mesh for mesh in common.get_meshes_objects(armature_name=rig.name, check=False)
              if not mmd_physics.is_physics_object(mesh)]
    return {
        'bones': [(bone.name, bone.parent.name if bone.parent else None,
                   [list(row) for row in bone.matrix_local]) for bone in rig.data.bones],
        'constraints': [(bone.name, c.name, c.type, c.influence, c.mute,
                         getattr(c, 'subtarget', ''), getattr(c, 'pole_subtarget', ''))
                        for bone in rig.pose.bones for c in bone.constraints],
        'shapes': [(bone.name, bone.custom_shape.name if bone.custom_shape else None) for bone in rig.pose.bones],
        'collections': [(c.name, c.is_visible, c.is_solo, sorted(b.name for b in c.bones)) for c in rig.data.collections_all],
        'meshes': [(mesh.name, len(mesh.data.vertices), len(mesh.data.polygons),
                    [(group.name, group.index) for group in mesh.vertex_groups],
                    [[(entry.group, entry.weight) for entry in v.groups] for v in mesh.data.vertices]) for mesh in meshes],
    }

original = Path(model)
digest = hashlib.sha256(original.read_bytes()).hexdigest()
open_fixture(original)
rig = armature_for_scene()
activate(rig)
before = signature(rig)
assert before['constraints'], 'Reference must contain an authored control rig'
bpy.context.scene.repair_model_scope = 'ANIMATION'
assert bpy.ops.cats_armature.fix() == {'FINISHED'}
assert 'cats_animation_controls' not in rig, 'A second controller layer was added to an authored rig'
after = signature(rig)
assert after == before, ('Authored control or binding data changed', [key for key in before if before[key] != after[key]])
assert bpy.ops.cats_armature.generate_controls() == {'FINISHED'}
assert signature(rig) == before
assert hashlib.sha256(original.read_bytes()).hexdigest() == digest
result = {'model': str(original), 'bones_kept': len(before['bones']), 'constraints_kept': len(before['constraints']),
          'shape_settings_kept': True, 'binding_and_collections_unchanged': True, 'source_sha256': digest}
Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print('AUTHORED_ANIMATION_OK', result)
