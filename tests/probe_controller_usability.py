"""Verify active handles, real accessory skin motion and eye aiming beyond primary-joint counts."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import bpy
from mathutils import Matrix, Vector

source, helpers, model, output = sys.argv[sys.argv.index('--') + 1:]
sys.path[:0] = [source, helpers]
assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
from verify_repair import activate, armature_for_scene, open_fixture
from cats.tools import common


def snapshot(rig):
    """Observe evaluated deform motion because a controller shape alone proves no useful binding."""
    bpy.context.view_layer.update()
    evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return {p.name: p.matrix.copy() for p in evaluated.pose.bones}


def skin(rig):
    """Hash untouched source weights and measure skin points to detect hidden destructive regeneration."""
    points, digest, used = [], hashlib.sha256(), set()
    graph = bpy.context.evaluated_depsgraph_get()
    for obj in common.get_meshes_objects(armature_name=rig.name, check=False):
        groups = {g.index: g.name for g in obj.vertex_groups}
        digest.update(json.dumps(groups, sort_keys=True).encode())
        for v in obj.data.vertices:
            for g in v.groups:
                digest.update(struct.pack('<IIf', v.index, g.group, g.weight))
                if g.weight > 1e-8:
                    used.add(groups[g.group])
        evaluated = obj.evaluated_get(graph)
        mesh = evaluated.to_mesh()
        points.extend(evaluated.matrix_world @ v.co for v in mesh.vertices)
        evaluated.to_mesh_clear()
    return points, digest.hexdigest(), used


open_fixture(Path(model))
rig = armature_for_scene()
activate(rig)
bpy.context.scene.repair_model_type = 'AUTO'
bpy.context.scene.repair_model_scope = 'ANIMATION'
assert bpy.ops.cats_armature.fix() == {'FINISHED'}
manifest = json.loads(rig['cats_animation_controls'])
source_names = set(rig.data.bones.keys()) - set(manifest['created'])
neutral = snapshot(rig)
bases = {n: rig.pose.bones[n].matrix_basis.copy() for n in manifest['created']}
angles = {k: rig.pose.bones[v['mechanism'][1]].constraints['CATS IK solver'].pole_angle
          for k, v in manifest['limbs'].items()}
vertices, weights, used = skin(rig)
failures = []
missing = sorted(n for n in used.intersection(source_names) if n not in manifest['fk'])
if missing:
    failures.append(('WEIGHTED_BONES_WITHOUT_CONTROLS', len(missing), missing[:12]))
limb_results = {}
for key, limb in manifest['limbs'].items():
    root = rig.pose.bones[manifest['root']]
    if root[limb['property']] != 1:
        failures.append(('VISIBLE_IK_HANDLE_IS_INACTIVE', key))
    else:
        assert not rig.pose.bones[limb['target']].hide
        assert all(rig.pose.bones[n].hide for n in limb['fk'])
        target = rig.pose.bones[limb['target']]
        goal = target.matrix.copy()
        goal.translation = goal.translation.lerp(neutral[limb['source'][0]].translation, .08)
        target.matrix = goal
        actual = snapshot(rig)
        helpers = [n for n in manifest['fk'] if n not in manifest['primary'] and n not in (manifest.get('gaze') or {}).get('driven', [])]
        follow_errors = []
        for name in helpers:
            parent = rig.data.bones[name].parent
            if parent is None:
                continue
            expected = actual[parent.name] @ neutral[parent.name].inverted() @ neutral[name].translation
            follow_errors.append((rig.matrix_world @ actual[name].translation - rig.matrix_world @ expected).length)
        follow_error = max(follow_errors, default=0)
        assert follow_error < 1e-4, ('HELPER_DID_NOT_FOLLOW_FINAL_SOURCE_PARENT', key, follow_error)
        error = (rig.matrix_world @ actual[limb['source'][2]].translation - rig.matrix_world @ goal.translation).length
        assert error < 1e-4, (key, 'DEFAULT_IK_UNRESPONSIVE', error)
        rig.data.bones.active = rig.data.bones[limb['target']]
        assert bpy.ops.cats_armature.switch_limb(limb=key, mode='FK') == {'FINISHED'}
        assert rig.data.bones.active.name == limb['fk'][2], 'Switch left the hidden IK handle active'
        snapped = snapshot(rig)
        jump = max((actual[n].translation - snapped[n].translation).length for n in source_names)
        assert jump < 1e-4, ('AUXILIARY_IK_FK_JUMP', key, jump)
        assert rig.pose.bones[limb['target']].hide
        assert not any(rig.pose.bones[n].hide for n in limb['fk'])
        assert bpy.ops.cats_armature.switch_limb(limb=key, mode='IK') == {'FINISHED'}
        assert rig.data.bones.active.name == limb['target'], 'Switch left the hidden FK handle active'
        # Snapping also changes the pole and bind-offset outputs. Reset every
        # generated channel so independent exercises start from the same pose.
        for n, basis in bases.items():
            rig.pose.bones[n].matrix_basis = basis
        rig.pose.bones[limb['mechanism'][1]].constraints['CATS IK solver'].pole_angle = angles[key]
        snapshot(rig)
        limb_results[key] = {'target_error': error, 'switch_jump': jump, 'helper_follow_error': follow_error}
aux = [n for n in manifest['fk'] if any(k in n.lower() for k in ('hair', 'skirt', 'fadai', 'ribbon', 'tail'))]
assert aux or missing, 'fixture has no accessory control coverage'
aux_results = {}
for name in aux:
    control = rig.pose.bones[manifest['fk'][name]]
    before = snapshot(rig)
    skin_before = skin(rig)[0] if len(aux_results) < 3 else None
    prior = control.matrix_basis.copy()
    control.matrix_basis = prior @ Matrix.Rotation(.18, 4, 'X')
    after = snapshot(rig)
    rotation = before[name].to_quaternion().rotation_difference(after[name].to_quaternion()).angle
    assert rotation > .15, ('ACCESSORY_HANDLE_UNRESPONSIVE', name, rotation)
    assert (before[name].translation - after[name].translation).length < 1e-5
    if skin_before:
        assert max((a-b).length for a,b in zip(skin_before, skin(rig)[0])) > 1e-5, ('ACCESSORY_SKIN_UNRESPONSIVE', name)
    control.matrix_basis = prior
    snapshot(rig)
    aux_results[name] = rotation
gaze = manifest.get('gaze')
eye_results = {}
if not gaze:
    failures.append(('MISSING_GAZE_CONTROLS',))
else:
    for target_key, name in [('BOTH', gaze['master']), ('L', gaze['eyes']['L']['target']),
                             ('R', gaze['eyes']['R']['target'])]:
        assert bpy.ops.cats_armature.select_gaze(target=target_key) == {'FINISHED'}
        assert rig.data.bones.active.name == name and [p.name for p in rig.pose.bones if p.select] == [name]
    before = snapshot(rig)
    eye_skin_before = skin(rig)[0]
    target = rig.pose.bones[gaze['master']]
    original = target.matrix.copy()
    shifted = original.copy()
    shifted.translation += Vector(gaze['side']) * gaze['distance'] * .25
    target.matrix = shifted
    after = snapshot(rig)
    assert max((a-b).length for a,b in zip(eye_skin_before, skin(rig)[0])) > 1e-5, 'Gaze target does not move the visible eye mesh'
    for side, entry in gaze['eyes'].items():
        name = entry['source']
        rotation = before[name].to_quaternion().rotation_difference(after[name].to_quaternion()).angle
        assert rotation > .05, ('EYE_TARGET_UNRESPONSIVE', side, rotation)
        assert (before[name].translation - after[name].translation).length < 1e-5, 'Eye targeting translates eyeballs'
        eye_results[side] = rotation
    unrelated = set(source_names) - set(gaze['driven'])
    drift = max(max(abs(a-b) for ra, rb in zip(before[n], after[n]) for a, b in zip(ra, rb)) for n in unrelated)
    assert drift < 1e-5, ('GAZE_MOVED_BODY_OR_ACCESSORIES', drift)
    target.matrix = original
    snapshot(rig)
    entry = gaze['eyes']['L']
    target = rig.pose.bones[entry['target']]
    before = snapshot(rig)
    prior = target.matrix.copy()
    shifted = prior.copy()
    shifted.translation += Vector(gaze['side']) * gaze['distance'] * .2
    target.matrix = shifted
    after = snapshot(rig)
    assert before[entry['source']].to_quaternion().rotation_difference(after[entry['source']].to_quaternion()).angle > .05
    right = gaze['eyes']['R']['source']
    assert before[right].to_quaternion().rotation_difference(after[right].to_quaternion()).angle < 1e-4
    target.matrix = prior
    snapshot(rig)
    before = snapshot(rig)
    head = rig.pose.bones[manifest['fk'][gaze['head']]]
    prior = head.matrix_basis.copy()
    head.matrix_basis = prior @ Matrix.Rotation(.2, 4, 'X')
    after = snapshot(rig)
    for entry in gaze['eyes'].values():
        for name in (entry['source'], entry['target'], gaze['master']):
            first = before[gaze['head']].inverted() @ before[name]
            second = after[gaze['head']].inverted() @ after[name]
            assert max(abs(a-b) for ra,rb in zip(first,second) for a,b in zip(ra,rb)) < 1e-5, ('EYES_DID_NOT_FOLLOW_HEAD', name)
    head.matrix_basis = prior
    snapshot(rig)
after_vertices, after_weights, _ = skin(rig)
assert weights == after_weights, 'controller operations changed source skin weights'
assert len(vertices) == len(after_vertices)
rest_drift = max((a-b).length for a,b in zip(vertices, after_vertices))
assert rest_drift < 1e-5, ('RESET_CONTROLS_CHANGED_SKIN', rest_drift)
result = {'missing_controls': missing, 'limbs': limb_results, 'accessory_controls_tested': len(aux_results),
          'gaze_rotation_radians': eye_results, 'rest_vertex_drift': rest_drift, 'failures': failures}
Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
assert not failures, failures
saved = str(Path(output).with_suffix('.blend'))
assert bpy.ops.wm.save_as_mainfile(filepath=saved, compress=True) == {'FINISHED'}
assert bpy.ops.wm.open_mainfile(filepath=saved, load_ui=False, use_scripts=False) == {'FINISHED'}
rig = armature_for_scene()
activate(rig)
snapshot(rig)
assert all(c.is_valid for p in rig.pose.bones for c in p.constraints)
assert bpy.ops.cats_armature.remove_controls() == {'FINISHED'}
assert set(rig.data.bones.keys()) == source_names
assert not rig.animation_data.drivers
after_vertices, after_weights, _ = skin(rig)
assert weights == after_weights and max((a-b).length for a,b in zip(vertices, after_vertices)) < 1e-5
print('CONTROLLER_USABILITY_OK', result, flush=True)
