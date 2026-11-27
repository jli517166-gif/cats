"""Run the real repair operator against a healthy authored rig with noncanonical names."""

import importlib
import json
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def open_source(source, module):
    """Give each case the same input, pose and skin data regardless of previous repairs."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    assert bpy.ops.preferences.addon_enable(module=module) == {'FINISHED'}
    assert importlib.import_module(module).bl_info['version'] == (5, 0, 17)
    assert bpy.ops.cats_importer.import_any_model(filepath=str(source)) == {'FINISHED'}
    rig, = (obj for obj in bpy.context.view_layer.objects if obj.type == 'ARMATURE')
    bpy.context.view_layer.objects.active = rig
    bpy.context.scene.armature = rig.name
    rig.select_set(True)
    return rig


def by_name(rig, role='pelvis'):
    """Find meshes actually using the input hip group rather than assuming object names."""
    return next(obj for obj in rig.children if obj.type == 'MESH' and role in obj.vertex_groups)


def snapshot(rig):
    """Compare role-independent coordinates, parenting, weights and visual data rather than counts alone."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    actual = rig.evaluated_get(depsgraph)
    bones = tuple(rig.data.bones)
    index = {bone.name: number for number, bone in enumerate(bones)}
    meshes = tuple(obj for obj in rig.children if obj.type == 'MESH')
    return {
        'object_matrix': tuple(tuple(row) for row in rig.matrix_world),
        'hierarchy': tuple((index.get(bone.parent.name) if bone.parent else None, bone.use_connect)
                           for bone in bones),
        'rest_matrices': tuple(tuple(tuple(row) for row in bone.matrix_local) for bone in bones),
        'pose_matrices': tuple(tuple(tuple(row) for row in pose.matrix) for pose in actual.pose.bones),
        'collections': tuple((col.name, col.is_visible, col.is_solo) for col in rig.data.collections_all),
        'weights': tuple(tuple(tuple((group.group, group.weight) for group in vertex.groups)
                               for vertex in mesh.data.vertices) for mesh in meshes),
        'geometry': tuple((len(mesh.data.vertices), len(mesh.data.polygons),
                           tuple(tuple(poly.vertices) for poly in mesh.data.polygons)) for mesh in meshes),
        'deformed_geometry': tuple(tuple(tuple(obj.matrix_world @ vert.co)
                                         for vert in obj.evaluated_get(depsgraph).data.vertices) for obj in meshes),
        'materials': tuple(tuple(slot.material.name if slot.material else '' for slot in mesh.material_slots)
                           for mesh in meshes),
        'shape_keys': tuple(tuple((key.name, key.value) for key in mesh.data.shape_keys.key_blocks)
                            if mesh.data.shape_keys else () for mesh in meshes),
    }


def apply(mode):
    """Exercise the same UI entry point, including a saved custom rename-only configuration."""
    scene = bpy.context.scene
    if mode == 'DEFAULT':
        assert scene.repair_model_scope == 'TARGETED', scene.repair_model_scope
    else:
        scene.repair_model_scope = 'CUSTOM' if mode == 'CUSTOM_NAMES' else mode
    if mode == 'CUSTOM_NAMES':
        for key in ('repair_weights', 'repair_hierarchy', 'repair_shapekeys', 'repair_transforms',
                    'repair_clean_objects', 'repair_model_specific', 'repair_uvs', 'fix_materials',
                    'join_meshes', 'connect_bones', 'remove_zero_weight'):
            setattr(scene, key, False)
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}


def add_control_examples(rig):
    """Add a live native reference and animation which would fail if repair rebuilt the skeleton."""
    head_leaf = rig.pose.bones['head_leaf']
    control = head_leaf.constraints.new('COPY_LOCATION')
    control.target = rig
    control.subtarget = 'neck_01'
    control.influence = 0.25
    hand = rig.pose.bones['hand_l']
    hand.rotation_mode = 'XYZ'
    hand.rotation_euler[0] = 0.13
    hand.keyframe_insert('rotation_euler', frame=1)
    hand.rotation_euler[0] = 0.32
    hand.keyframe_insert('rotation_euler', frame=5)
    bpy.context.scene.frame_set(3)
    return control, rig.animation_data.action


def sampled_motion(rig):
    """Check multiple frames because retaining an action object does not guarantee valid F-curves."""
    scene = bpy.context.scene
    restore = scene.frame_current
    samples = []
    for frame in (1, 3, 5):
        scene.frame_set(frame)
        evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        samples.append(tuple(tuple(tuple(row) for row in bone.matrix) for bone in evaluated.pose.bones))
    scene.frame_set(restore)
    return samples


def verify_names(source, module):
    """Prove that all three naming entry points preserve evaluated skin and live references."""
    results = {}
    for mode in ('DEFAULT', 'NAMES', 'CUSTOM_NAMES'):
        rig = open_source(source, module)
        control, action = add_control_examples(rig)
        before = snapshot(rig)
        motion = sampled_motion(rig)
        assert motion[0] != motion[-1]
        original = {bone.name for bone in rig.data.bones}
        apply(mode)
        assert snapshot(rig) == before, mode
        assert len(rig.data.bones) == len(original)
        assert 'Hips' in rig.data.bones and 'Neck' in rig.data.bones
        assert control.subtarget == 'Neck'
        assert rig.animation_data.action == action
        assert sampled_motion(rig) == motion
        assert 'Hips' in by_name(rig, 'Hips').vertex_groups
        renamed = len(original - set(rig.data.bones.keys()))
        assert renamed > 0 and 'head_leaf' in rig.data.bones
        names_after = tuple(rig.data.bones.keys())
        apply(mode)
        assert snapshot(rig) == before and tuple(rig.data.bones.keys()) == names_after
        results[mode] = {'renamed': renamed, 'bones': len(original), 'rest_pose_and_evaluated_mesh': 'unchanged'}
    return results


def verify_defects(source, module):
    """Repair a missing modifier and invalid UV without changing a conflicting weight mask."""
    rig = open_source(source, module)
    mesh = by_name(rig)
    mesh.vertex_groups.new(name='Hips')
    mesh.vertex_groups['Hips'].add([0], 0.25, 'REPLACE')
    target = next(mod for mod in mesh.modifiers if mod.type == 'ARMATURE')
    mesh.modifiers.remove(target)
    uv = mesh.data.uv_layers[0].data[0].uv
    finite = uv[1]
    uv[0] = float('nan')
    apply('DEFAULT')
    assert 'pelvis' in rig.data.bones and 'Hips' not in rig.data.bones
    assert mesh.vertex_groups['Hips'].weight(0) == 0.25
    assert len([mod for mod in mesh.modifiers if mod.type == 'ARMATURE' and mod.object == rig]) == 1
    assert mesh.data.uv_layers[0].data[0].uv == Vector((0.0, finite))
    return {'conflicting_mask': 'unchanged', 'restored_bindings': 1, 'corrected_uv_components': 1}


def main():
    """Print results and export directly comparable fresh FBXs for the Unity SDK audit."""
    addons, model, output, *module_arg = sys.argv[sys.argv.index('--') + 1:]
    module = module_arg[0] if module_arg else 'cats'
    sys.path.insert(0, addons)
    path = Path(model)
    out = Path(output)
    out.mkdir(parents=True, exist_ok=False)
    report = verify_names(path, module)
    report['verified_defects'] = verify_defects(path, module)
    for mode in ('RAW', 'DEFAULT', 'NAMES', 'CUSTOM_NAMES'):
        rig = open_source(path, module)
        if mode != 'RAW':
            apply(mode)
        rig.select_set(True)
        for mesh in rig.children:
            if mesh.type == 'MESH':
                mesh.select_set(True)
        assert bpy.ops.cats_importer.export_model(filepath=str(out / f'Public-Selective-{mode}.fbx'),
                                                 use_selection=True, use_visible=True, bake_anim=False,
                                                 unity_humanoid=True, action='NO_CHECK') == {'FINISHED'}
    print('SELECTIVE_TEST', report, flush=True)
    (out / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
