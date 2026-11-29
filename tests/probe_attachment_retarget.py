"""An attachment to a deleted empty mount must follow its surviving joint, including after the mount is renamed."""
import json
from pathlib import Path
import sys
import bpy
from mathutils import Vector
source,helpers,output = sys.argv[sys.argv.index('--')+1:]
sys.path[:0] = [source,helpers]
from verify_repair import activate,armature_for_scene,open_fixture
assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
open_fixture(None)
rig = armature_for_scene()
activate(rig)
bpy.ops.object.mode_set(mode='EDIT')
mount = rig.data.edit_bones.new('empty accessory mount')
mount.parent = rig.data.edit_bones['Head']
mount.head, mount.tail = mount.parent.head, mount.parent.tail
bpy.ops.object.mode_set(mode='OBJECT')
mesh = bpy.data.meshes.new('RigidProp')
mesh.from_pydata([(.1,0,0),(.12,0,0),(.1,.03,0)],[],[(0,1,2)])
prop = bpy.data.objects.new('RigidProp',mesh)
bpy.context.collection.objects.link(prop)
prop.parent,prop.parent_type,prop.parent_bone = rig,'BONE','empty accessory mount'
bpy.context.view_layer.update()
before = prop.matrix_world.copy()
bpy.context.scene.repair_model_scope = 'ARMATURE'
assert bpy.ops.cats_armature.fix() == {'FINISHED'}
bpy.context.view_layer.update()
neutral_error = max(abs(before[i][j]-prop.matrix_world[i][j]) for i in range(4) for j in range(4))
position = prop.matrix_world@Vector((.1,0,0))
rig.pose.bones['Head'].rotation_mode = 'XYZ'
rig.pose.bones['Head'].rotation_euler.z = .3
bpy.context.view_layer.update()
movement = ((prop.matrix_world@Vector((.1,0,0)))-position).length
result = {'parent_type':prop.parent_type,'target':prop.parent_bone,'neutral_error':neutral_error,'movement':movement}
Path(output).write_text(json.dumps(result,indent=2),encoding='utf8')
assert prop.parent_type == 'BONE' and prop.parent_bone in rig.data.bones, 'Empty mount deletion detached the prop'
assert neutral_error < 1e-5 and movement > .02, result
assert not any(k.startswith('_cats_attachment_') for b in rig.data.bones for k in b.keys())
print('ATTACHMENT_RETARGET_OK',result,flush=True)
