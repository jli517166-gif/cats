"""Catch missing hand display post-processing and verify generated IK/FK by moving the real rig."""
import json
import hashlib
import struct
from pathlib import Path
import sys
import bpy
from mathutils import Vector

source, raw, output, case = sys.argv[sys.argv.index('--') + 1:]
sys.path.insert(0, source)
assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
from cats.tools.axis_joint_names import canonical_axis_joint

def load_raw():
    """Start from an untouched import for every mode so one result cannot hide another failure."""
    if Path(raw).suffix.lower() == '.blend':
        assert bpy.ops.wm.open_mainfile(filepath=raw, load_ui=False, use_scripts=False) == {'FINISHED'}
    else:
        if bpy.context.object and bpy.context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete()
        assert bpy.ops.cats_importer.import_any_model(filepath=raw) == {'FINISHED'}
    rig = max((obj for obj in bpy.context.scene.objects if obj.type == 'ARMATURE'), key=lambda obj: len(obj.data.bones))
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.context.scene.armature = rig.name
    bpy.context.scene.repair_model_type = 'AUTO'
    return rig

def evaluated_heads(rig):
    """Read evaluated joint heads so constraints must actually affect Blender's dependency graph."""
    bpy.context.view_layer.update()
    evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return {bone.name: (rig.matrix_world @ bone.head).copy() for bone in evaluated.pose.bones}

def check_hands(rig):
    """Independently derive each finger axis from its next anatomical joint, including terminal joints."""
    named = {canonical_axis_joint(bone.name): bone for bone in rig.data.bones}
    bad, checked = [], 0
    for side in ('L', 'R'):
        for finger, first in (('Thumb', 0), ('IndexFinger', 1), ('MiddleFinger', 1), ('RingFinger', 1), ('LittleFinger', 1)):
            chain = [named[f'{finger}{n}_{side}'] for n in range(first, first + 3)]
            for index, bone in enumerate(chain):
                direction = (chain[index + 1].head_local - bone.head_local) if index < 2 else (bone.head_local - chain[index - 1].head_local)
                pose = rig.pose.bones[bone.name]
                shown = bone.tail_local - bone.head_local
                if pose.custom_shape and pose.custom_shape.get('cats_visual_bone_axis'):
                    shown = bone.matrix_local.to_quaternion() @ (pose.custom_shape_rotation_euler.to_quaternion() @ Vector((0, 1, 0)))
                dot = shown.normalized().dot(direction.normalized())
                checked += 1
                if dot < .999:
                    bad.append((bone.name, round(dot, 7)))
    assert not bad, ('MISALIGNED_HAND_DISPLAY', bad)
    return checked


def mesh_state(rig):
    """Measure actual evaluated vertices and original group weights so correct joint motion cannot hide lost skin."""
    from cats.tools import common
    graph = bpy.context.evaluated_depsgraph_get()
    points, weights = {}, hashlib.sha256()
    for mesh in common.get_meshes_objects(armature_name=rig.name, check=False):
        weights.update(json.dumps([group.name for group in mesh.vertex_groups]).encode())
        for vertex in mesh.data.vertices:
            for entry in vertex.groups:
                weights.update(struct.pack('<If', entry.group, entry.weight))
        evaluated = mesh.evaluated_get(graph)
        temporary = evaluated.to_mesh()
        points[mesh.name] = [evaluated.matrix_world @ vertex.co for vertex in temporary.vertices]
        evaluated.to_mesh_clear()
    return points, weights.hexdigest()

def display_cases():
    """FULL and SIMPLE must provide the same usable hand display as the explicit display mode."""
    results = {}
    for scope in ('FULL', 'SIMPLE'):
        rig = load_raw()
        bpy.context.scene.repair_model_scope = scope
        assert bpy.ops.cats_armature.fix() == {'FINISHED'}
        results[scope] = {'hand_axes': check_hands(rig), 'bones': len(rig.data.bones)}
    return results

def animation_case():
    """A controller generator must preserve rest binding, support real IK/FK movement and remain idempotent."""
    rig = load_raw()
    original = {bone.name: (bone.matrix_local.copy(), bone.parent.name if bone.parent else None) for bone in rig.data.bones}
    before = evaluated_heads(rig)
    before_points, before_weights = mesh_state(rig)
    # Test the standalone generator's original binding-preservation contract.
    # The animation repair's intentional reduction is covered separately.
    assert bpy.ops.cats_armature.generate_controls() == {'FINISHED'}
    manifest = json.loads(rig['cats_animation_controls'])
    assert len(manifest['limbs']) == 4
    named = {canonical_axis_joint(bone.name): bone for bone in rig.data.bones if bone.name in original}
    for side in ('L', 'R'):
        chain = [named['IndexFinger%d_%s' % (i, side)] for i in (1, 2, 3)]
        for index, bone in enumerate(chain):
            direction = chain[index + 1].head_local - bone.head_local if index < 2 else bone.head_local - chain[index - 1].head_local
            control = rig.pose.bones[manifest['fk'][bone.name]]
            shown = control.bone.matrix_local.to_quaternion() @ (control.custom_shape_rotation_euler.to_quaternion() @ Vector((0, 1, 0)))
            assert shown.normalized().dot(direction.normalized()) > .999, 'finger control display points sideways'
            assert control.custom_shape_scale_xyz.x < direction.length * .5, 'finger handles overlap adjacent joints'
    for name, (matrix, parent) in original.items():
        bone = rig.data.bones[name]
        assert max(abs(a - b) for ra, rb in zip(matrix, bone.matrix_local) for a, b in zip(ra, rb)) == 0, name
        assert (bone.parent.name if bone.parent else None) == parent, name
    after = evaluated_heads(rig)
    differences = sorted(((before[name] - after[name]).length, name) for name in before)
    assert differences[-1][0] < 1e-5, ('CONTROL_GENERATION_DRIFT', differences[-8:])
    after_points, after_weights = mesh_state(rig)
    assert before_weights == after_weights, 'generation changed source skin weights'
    vertex_drift = max((a-b).length for name in before_points for a,b in zip(before_points[name], after_points[name]))
    assert vertex_drift < 1e-5, ('generation changed the model', vertex_drift)
    master = rig.pose.bones[manifest['root']]
    master_rest = master.matrix.copy()
    root_shift = Vector((.03, .02, .01))
    translated = master_rest.copy()
    translated.translation += root_shift
    master.matrix = translated
    root_heads = evaluated_heads(rig)
    world_shift = rig.matrix_world.to_3x3() @ root_shift
    named = {canonical_axis_joint(bone.name): bone.name for bone in rig.data.bones if bone.name in original}
    root_error = max((root_heads[named[role]] - after[named[role]] - world_shift).length
                     for role in ('Hips', 'Head', 'Left wrist', 'Right wrist', 'Left ankle', 'Right ankle'))
    assert root_error < 1e-5, ('master control did not move the character', root_error)
    master.matrix = master_rest
    bpy.context.view_layer.update()
    saved = str(Path(output).with_suffix('.blend'))
    assert bpy.ops.wm.save_as_mainfile(filepath=saved, compress=True) == {'FINISHED'}
    total = len(rig.data.bones)
    assert bpy.ops.cats_armature.generate_controls() == {'FINISHED'}
    assert len(rig.data.bones) == total, 'repeated generation duplicated controls'
    limb = manifest['limbs']['arm.L']
    end = limb['source'][2]
    assert bpy.ops.cats_armature.switch_limb(limb='arm.L', mode='IK') == {'FINISHED'}
    switched = evaluated_heads(rig)
    differences = sorted(((after[name] - switched[name]).length, name) for name in before)
    assert differences[-1][0] < 1e-4, ('IK switch changed the pose', differences[-8:])
    control = rig.pose.bones[limb['target']]
    delta = Vector((-.025, .025, .025))
    target = control.matrix.copy()
    target.translation += delta
    control.matrix = target
    moved = evaluated_heads(rig)
    wanted = rig.matrix_world.to_3x3() @ delta
    assert (moved[end] - switched[end] - wanted).length < 1e-4, ('IK did not reach its moved target',
                                                             tuple(moved[end] - switched[end]), tuple(wanted))
    helper = next(bone.name for bone in rig.data.bones if bone.parent and bone.parent.name == end and bone.name not in manifest['created'])
    assert ((moved[helper] - switched[helper]) - (moved[end] - switched[end])).length < 1e-4, 'attached helper did not follow the wrist'
    assert bpy.ops.cats_armature.switch_limb(limb='arm.L', mode='FK') == {'FINISHED'}
    snapped = evaluated_heads(rig)
    assert max((moved[name] - snapped[name]).length for name in before) < 1e-4, 'FK switch changed the pose'
    fk = rig.pose.bones[limb['fk'][0]]
    fk.rotation_mode = 'XYZ'
    fk.rotation_euler.z += .15
    rotated = evaluated_heads(rig)
    assert (rotated[end] - snapped[end]).length > .005, 'FK control did not move its limb'
    limb_results = {}
    for key in manifest['limbs']:
        rig = load_raw()
        assert bpy.ops.cats_armature.generate_controls() == {'FINISHED'}
        definition = json.loads(rig['cats_animation_controls'])['limbs'][key]
        neutral = evaluated_heads(rig)
        assert bpy.ops.cats_armature.switch_limb(limb=key, mode='IK') == {'FINISHED'}
        switched_points = evaluated_heads(rig)
        jump = max((neutral[name] - switched_points[name]).length for name in before)
        assert jump < 1e-4, (key, 'IK switch jump', jump)
        target_bone = rig.pose.bones[definition['target']]
        goal = target_bone.matrix.copy()
        start = rig.pose.bones[definition['source'][0]].matrix.translation
        goal.translation = goal.translation.lerp(start, .08)
        wanted_local = goal.translation.copy()
        target_bone.matrix = goal
        actual = evaluated_heads(rig)
        error = (actual[definition['source'][2]] - rig.matrix_world @ wanted_local).length
        assert error < 1e-4, (key, 'target error', error)
        assert bpy.ops.cats_armature.switch_limb(limb=key, mode='FK') == {'FINISHED'}
        snapped_points = evaluated_heads(rig)
        snap_error = max((actual[name] - snapped_points[name]).length for name in before)
        assert snap_error < 1e-4, (key, 'FK switch jump', snap_error)
        limb_results[key] = {'ik_error': error, 'ik_switch_jump': jump, 'fk_switch_jump': snap_error}
    assert bpy.ops.wm.open_mainfile(filepath=saved, load_ui=False, use_scripts=False) == {'FINISHED'}
    rig = max((obj for obj in bpy.context.scene.objects if obj.type == 'ARMATURE'), key=lambda obj: len(obj.data.bones))
    bpy.context.scene.armature = rig.name
    reopened = evaluated_heads(rig)
    assert max((before[n] - reopened[n]).length for n in before) < 1e-5
    assert bpy.ops.cats_armature.remove_controls() == {'FINISHED'}
    assert len(rig.data.bones) == len(original)
    assert not rig.animation_data.drivers
    removed_heads = evaluated_heads(rig)
    assert max((before[n] - removed_heads[n]).length for n in before) < 1e-5
    assert bpy.ops.wm.open_mainfile(filepath=saved, load_ui=False, use_scripts=False) == {'FINISHED'}
    rig = max((obj for obj in bpy.context.scene.objects if obj.type == 'ARMATURE'), key=lambda obj: len(obj.data.bones))
    bpy.context.scene.armature = rig.name
    bpy.context.scene.repair_model_scope = 'SIMPLE'
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}
    assert 'cats_animation_controls' not in rig, 'SIMPLE left a stale controller manifest'
    assert not any(name in rig.data.bones for name in manifest['created']), 'SIMPLE retained generated IK/FK controls'
    assert not any(bone.constraints for bone in rig.pose.bones)
    return {'limbs': 4, 'created': len(manifest['created']), 'rest_head_drift': max((before[n] - after[n]).length for n in before),
            'ik_target_error': (moved[end] - switched[end] - wanted).length,
            'helper_displacement_error': ((moved[helper] - switched[helper]) - (moved[end] - switched[end])).length,
            'source_weight_hash_unchanged': True, 'generation_vertex_drift': vertex_drift,
            'master_control_error': root_error,
            'reopened_and_removed': True, 'simple_mode_removed_controls': True, 'all_limbs': limb_results}

result = display_cases() if case == 'display' else animation_case()
Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print('ANIMATION_CONTROL_PROBE_OK', case, result)
