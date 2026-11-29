"""Catch animation modes that retain redundant imported bones or leave terminal displays sideways."""
import json
from pathlib import Path
import sys

import bpy
from mathutils import Vector

source, helpers, model, output, case = sys.argv[sys.argv.index('--') + 1:]
sys.path[:0] = [source, helpers]
assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
from verify_repair import activate, armature_for_scene, open_fixture
from cats.tools import common
from cats.tools.axis_joint_names import canonical_axis_joint


def load():
    """Reload untouched input because the result of one mode must not become another mode's baseline."""
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        common.switch('OBJECT')
    open_fixture(Path(model))
    rig = armature_for_scene()
    activate(rig)
    bpy.context.scene.repair_model_type = 'AUTO'
    return rig


def points(rig):
    """Measure evaluated skin, since a correct controller count can still conceal damaged deformation."""
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    result = []
    dead = 0
    for obj in common.get_meshes_objects(armature_name=rig.name, check=False):
        live = {g.index for g in obj.vertex_groups if g.name in rig.data.bones and rig.data.bones[g.name].use_deform}
        dead += sum(not any(g.group in live and g.weight > 1e-8 for g in v.groups) for v in obj.data.vertices)
        evaluated = obj.evaluated_get(graph)
        data = evaluated.to_mesh()
        result.extend(evaluated.matrix_world @ v.co for v in data.vertices)
        evaluated.to_mesh_clear()
    return result, dead


def shown_axis(rig, bone):
    """Check the visible custom shape in armature space rather than treating unchanged bind axes as a failure."""
    pose = rig.pose.bones[bone.name]
    if pose.custom_shape and pose.custom_shape.get('cats_visual_bone_axis'):
        return bone.matrix_local.to_quaternion() @ (pose.custom_shape_rotation_euler.to_quaternion() @ Vector((0, 1, 0)))
    return bone.tail_local - bone.head_local


def terminal_display():
    """Use neck, spine and the corroborated foot plane to independently check overlooked main-joint endpoints."""
    rows = []
    for mode in ('DISPLAY_AXES', 'VRCHAT', 'SIMPLE', 'FULL', 'SAFE', 'ARMATURE', 'WEIGHTS', 'ANIMATION'):
        rig = load()
        before = {b.name: tuple(tuple(row) for row in b.matrix_local) for b in rig.data.bones}
        bpy.context.scene.repair_model_scope = mode
        assert bpy.ops.cats_armature.fix() == {'FINISHED'}
        named = {canonical_axis_joint(b.name): b for b in rig.data.bones}
        up = (named['Neck'].head_local - named['Hips'].head_local).normalized()
        directions = {'Hips': named['Spine'].head_local - named['Hips'].head_local,
                      'Head': named['Head'].head_local - named['Neck'].head_local}
        for side in ('Left', 'Right'):
            step = named[side + ' toe'].head_local - named[side + ' ankle'].head_local
            directions[side + ' toe'] = step - up * step.dot(up)
        measured = {role: shown_axis(rig, named[role]).normalized().dot(direction.normalized())
                    for role, direction in directions.items()}
        unchanged = before == {b.name: tuple(tuple(row) for row in b.matrix_local) for b in rig.data.bones}
        rows.append({'mode': mode, 'alignment': measured, 'bind_frames_unchanged': unchanged})
    Path(output).write_text(json.dumps(rows, indent=2), encoding='utf-8')
    assert all(row['bind_frames_unchanged'] for row in rows if row['mode'] in {'DISPLAY_AXES', 'VRCHAT'}), ('DISPLAY_CHANGED_BIND_MATRICES', rows)
    assert all(dot > .999 for row in rows for dot in row['alignment'].values()), ('TERMINAL_DISPLAY_MISALIGNED', rows)
    return rows


def animation_simple():
    """Keep a simple control backbone plus full animation branches while independent SIMPLE still fuses helpers."""
    rig = load()
    baseline, dead_before = points(rig)
    original = len(rig.data.bones)
    original_names = set(rig.data.bones.keys())
    bpy.context.scene.repair_model_scope = 'ANIMATION'
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}
    manifest = json.loads(rig['cats_animation_controls'])
    source_bones = set(rig.data.bones.keys()) - set(manifest['created'])
    expected = {'Pheony': 180, 'CampusLead': 108, 'Sigrid': 80}[Path(output).stem.split('-')[0]]
    assert source_bones == original_names, ('ANIMATION_DISCARDED_SOURCE_BRANCHES', original_names-source_bones)
    assert manifest['workflow']=='BASE_EXTENSIONS' and len(manifest['primary'])==52
    deform_view = rig.data.collections_all.get(manifest.get('deform_collection', ''))
    assert deform_view is not None and not deform_view.is_visible, 'Animation viewport still mixes deform bones with handles'
    assert {bone.name for bone in deform_view.bones} == source_bones
    assert [pose.name for pose in rig.pose.bones if pose.select] == [manifest['root']]
    assert len(manifest['limbs']) == 4
    after, dead_after = points(rig)
    drift = max((a - b).length for a, b in zip(baseline, after))
    assert len(after) == len(baseline) and dead_after == dead_before == 0 and drift < 1e-5
    assert not any(rig.data.bones[name].use_deform for name in manifest['created'])
    root = rig.pose.bones[manifest['root']]
    fk = rig.pose.bones[next(iter(manifest['fk'].values()))]
    pole = rig.pose.bones[manifest['limbs']['arm.L']['pole']]
    ik = rig.pose.bones[manifest['limbs']['arm.L']['target']]
    named = {canonical_axis_joint(b.name): b for b in rig.data.bones if b.name in source_bones}
    up = (named['Neck'].head_local - named['Hips'].head_local).normalized()
    root_normal = root.bone.matrix_local.to_quaternion() @ (root.custom_shape_rotation_euler.to_quaternion() @ Vector((0, 0, 1)))
    assert root_normal.normalized().dot(up) > .999, 'Ground master widget is vertical in the imported coordinate system'
    assert root.custom_shape != fk.custom_shape and pole.custom_shape != ik.custom_shape, 'Controller roles have indistinguishable widgets'
    assert all(rig.pose.bones[name].color.palette != 'DEFAULT' for name in (root.name, fk.name, pole.name, ik.name))
    total = len(rig.data.bones)
    assert bpy.ops.cats_armature.fix() == {'FINISHED'} and len(rig.data.bones) == total, 'Repeated animation repair duplicates or reduces the generated rig'
    saved = str(Path(output).with_suffix('.blend'))
    assert bpy.ops.wm.save_as_mainfile(filepath=saved, compress=True) == {'FINISHED'}
    assert bpy.ops.wm.open_mainfile(filepath=saved, load_ui=False, use_scripts=False) == {'FINISHED'}
    rig = armature_for_scene()
    activate(rig)
    limb_results = {}
    for key, limb in manifest['limbs'].items():
        assert bpy.ops.wm.open_mainfile(filepath=saved, load_ui=False, use_scripts=False) == {'FINISHED'}
        rig = armature_for_scene()
        activate(rig)
        bpy.context.view_layer.update()
        evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        neutral = {name: evaluated.pose.bones[name].head.copy() for name in source_bones}
        assert bpy.ops.cats_armature.switch_limb(limb=key, mode='IK') == {'FINISHED'}
        control = rig.pose.bones[limb['target']]
        goal = control.matrix.copy()
        goal.translation = goal.translation.lerp(rig.pose.bones[limb['source'][0]].matrix.translation, .08)
        control.matrix = goal
        bpy.context.view_layer.update()
        evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        moved = {name: evaluated.pose.bones[name].head.copy() for name in source_bones}
        end = limb['source'][2]
        error = (moved[end] - goal.translation).length
        assert error < 1e-4, (key, 'Simplified IK did not reach target', error)
        assert (moved[end] - neutral[end]).length > .005
        assert bpy.ops.cats_armature.switch_limb(limb=key, mode='FK') == {'FINISHED'}
        evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        jump = max((moved[name] - evaluated.pose.bones[name].head).length for name in source_bones)
        assert jump < 1e-4, (key, 'Simplified FK switch jumped', jump)
        limb_results[key] = {'ik_target_error': error, 'fk_switch_jump': jump}
    rig = load()
    bpy.context.scene.repair_model_scope = 'SIMPLE'
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}
    assert 'cats_animation_controls' not in rig and len(rig.data.bones) == expected
    assert not any(b.constraints for b in rig.pose.bones), 'Independent SIMPLE retained controllers'
    rig = load()
    bpy.context.scene.repair_model_scope = 'ANIMATION'
    bpy.context.scene.repair_generate_animation_controls = False
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}
    assert len(rig.data.bones) == original and 'cats_animation_controls' not in rig
    assert bpy.ops.wm.open_mainfile(filepath=saved, load_ui=False, use_scripts=False) == {'FINISHED'}
    rig = armature_for_scene()
    activate(rig)
    saved_manifest = json.loads(rig['cats_animation_controls'])
    original_collections = saved_manifest['source_collections']
    assert bpy.ops.cats_armature.remove_controls() == {'FINISHED'}
    assert len(rig.data.bones) == original
    assert all(sorted(c.name for c in rig.data.bones[name].collections) == sorted(names)
               for name, names in original_collections.items())
    result = {'before': original, 'simple_deform_bones': expected, 'animation_source_bones': original,
              'generated': len(manifest['created']),
              'vertex_drift': drift, 'dead_before': dead_before, 'dead_after': dead_after,
              'separate_simple_without_controls': True, 'repeated_and_reopened': True,
              'four_limb_motion': limb_results, 'generation_toggle_respected': True}
    Path(output).write_text(json.dumps(result, indent=2), encoding='utf-8')
    return result


result = terminal_display() if case == 'display' else animation_simple()
print('WORKFLOW525_OK', case, result, flush=True)
