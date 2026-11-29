"""Exercise a real limb with an intermediary helper and reject ambiguous eye-role candidates."""
import json
from pathlib import Path
import sys
import bpy

source, filename, output = sys.argv[sys.argv.index('--') + 1:]
sys.path.insert(0, source)
assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
from cats.tools import animation_controls, animation_gaze, bone_axis_repair, common
assert bpy.ops.wm.open_mainfile(filepath=filename, use_scripts=False, load_ui=False) == {'FINISHED'}
rig = max((o for o in bpy.data.objects if o.type == 'ARMATURE'), key=lambda o: len(o.data.bones))
common.set_active(rig)
bpy.context.scene.armature = rig.name
named = bone_axis_repair._named_bones(rig.data.bones)
upper, elbow = named['Left arm'].name, named['Left elbow'].name
common.switch('EDIT')
bones = rig.data.edit_bones
bridge = bones.new('Fixture intermediate helper')
bridge.head = bones[upper].head.lerp(bones[elbow].head, .5)
bridge.tail = bones[elbow].head
bridge.parent = bones[upper]
bridge.use_deform = False
bones[elbow].parent = bridge
common.switch('OBJECT')
manifest = animation_controls.generate(rig)
assert len(manifest['limbs']) == 4, 'Intermediary helper removed the arm IK chain'
assert rig.data.bones[elbow].parent.name == 'Fixture intermediate helper'
limb = manifest['limbs']['arm.L']
target = rig.pose.bones[limb['target']]
goal = target.matrix.copy()
goal.translation = goal.translation.lerp(rig.pose.bones[upper].head, .08)
target.matrix = goal
bpy.context.view_layer.update()
evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
error = (evaluated.pose.bones[limb['source'][2]].head - goal.translation).length
assert error < 1e-4 and all(c.is_valid for p in rig.pose.bones for c in p.constraints)
animation_controls.remove(rig)
named = bone_axis_repair._named_bones(rig.data.bones)
weighted = {n for obj in common.get_meshes_objects(armature_name=rig.name, check=False)
            for n in common.get_used_vertex_group_names(obj)}
assert animation_gaze.eye_pair(rig, named, weighted)
common.switch('EDIT')
ambiguous = rig.data.edit_bones.new('eye.l')
ambiguous.matrix = rig.data.edit_bones['Skn_L_Eye'].matrix.copy()
ambiguous.length = .02
ambiguous.parent = rig.data.edit_bones[named['Head'].name]
common.switch('OBJECT')
assert animation_gaze.eye_pair(rig, bone_axis_repair._named_bones(rig.data.bones), weighted | {'eye.l'}) == {}, 'Ambiguous eye role was guessed'
result = {'intermediary_limb_ik_error': error, 'source_parent_preserved': True, 'ambiguous_eyes_rejected': True}
Path(output).write_text(json.dumps(result, indent=2), encoding='utf-8')
print('CONTROLLER_GRAPH_EDGES_OK', result, flush=True)
