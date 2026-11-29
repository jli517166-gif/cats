"""Keep existing v1 poses when adding missing controls and reject animated/user-edited layers before mutation."""
import json
from pathlib import Path
import sys
import bpy

source, filename, output = sys.argv[sys.argv.index('--') + 1:]
sys.path.insert(0, source)
assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
from cats.tools import animation_controls, common


def load():
    """Reopen the untouched v1 file so safe and unsafe upgrade cases have independent baselines."""
    assert bpy.ops.wm.open_mainfile(filepath=filename, use_scripts=False, load_ui=False) == {'FINISHED'}
    rig = max((o for o in bpy.data.objects if o.type == 'ARMATURE'), key=lambda o: len(o.data.bones))
    common.set_active(rig)
    bpy.context.scene.armature = rig.name
    return rig


rig = load()
old = json.loads(rig['cats_animation_controls'])
assert old['version'] == 1
fk = rig.pose.bones[old['limbs']['arm.L']['fk'][0]]
fk.rotation_mode = 'XYZ'
fk.rotation_euler.z += .15
before = animation_controls._snapshot(rig)
original = set(rig.data.bones.keys()) - set(old['created'])
new = animation_controls.generate(rig)
after = animation_controls._snapshot(rig)
error = max(max(abs(a-b) for ra, rb in zip(before[n], after[n]) for a,b in zip(ra,rb)) for n in original)
assert new['version'] == 3 and new['gaze'] and error < 1e-5, ('V1_UPGRADE_CHANGED_CURRENT_POSE', error)
assert new['legacy_reduced_source'], 'A pre-merged old file was incorrectly reported as a complete original source'
assert set(rig.data.bones.keys()) - set(new['created']) == original
assert not rig.data.collections_all[new['deform_collection']].is_visible
assert animation_controls.generate(rig)['created'] == new['created']
rig = load()
root = rig.pose.bones[old['root']]
root.keyframe_insert(data_path='location', frame=1)
names = tuple(rig.data.bones.keys())
tag = rig['cats_animation_controls']
try:
    animation_controls.generate(rig)
except ValueError as error_message:
    assert '动画' in str(error_message)
else:
    raise AssertionError('ANIMATED_V1_RIG_WAS_DELETED')
assert tuple(rig.data.bones.keys()) == names and tag == rig['cats_animation_controls']
rig = load()
rig.pose.bones[old['root']]['user_note'] = 1
try:
    animation_controls.generate(rig)
except ValueError as error_message:
    assert '自定义属性' in str(error_message)
else:
    raise AssertionError('USER_CUSTOM_PROPERTIES_WERE_DELETED')
assert rig['cats_animation_controls'] == tag
rig = load()
rig.pose.bones[old['root']].constraints.new('COPY_ROTATION')
try:
    animation_controls.generate(rig)
except ValueError as error_message:
    assert '自定义约束' in str(error_message)
else:
    raise AssertionError('USER_CONSTRAINTS_WERE_DELETED')
assert rig['cats_animation_controls'] == tag and len(rig.pose.bones[old['root']].constraints) == 1
result = {'upgraded_v1': True, 'pose_matrix_error': error, 'animated_v1_untouched': True,
          'custom_properties_untouched': True, 'custom_constraints_untouched': True, 'idempotent': True}
Path(output).write_text(json.dumps(result, indent=2), encoding='utf-8')
print('CONTROLLER_UPGRADE_OK', result, flush=True)
