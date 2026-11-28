"""Catch rig edits caused by local repair presets and effective custom routes."""
import json
from pathlib import Path
import sys

import bpy

source, raw, controlled, output, case = sys.argv[sys.argv.index('--') + 1:]
sys.path.insert(0, source)
assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
from cats.tools import common


def snapshot(rig):
    """Ignore names and materials while comparing the original rig, skin, controls and visible bone settings."""
    bpy.context.view_layer.update()
    actual = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    bones = tuple(rig.data.bones)
    indexes = {bone.name: index for index, bone in enumerate(bones)}
    return {
        'bones': len(bones),
        'rest': [[list(row) for row in bone.matrix_local] for bone in bones],
        'parent': [indexes.get(bone.parent.name) if bone.parent else None for bone in bones],
        'constraints': [(indexes[pose.name], c.name, c.type, c.influence, c.mute,
                         indexes.get(getattr(c, 'subtarget', '')), indexes.get(getattr(c, 'pole_subtarget', '')))
                        for pose in rig.pose.bones for c in pose.constraints],
        'drivers': [(driver.data_path, driver.array_index, driver.driver.type) for driver in rig.animation_data.drivers]
                   if rig.animation_data else [],
        'display': [(p.custom_shape.name if p.custom_shape else None, tuple(p.custom_shape_scale_xyz),
                     tuple(p.custom_shape_rotation_euler), tuple(p.custom_shape_translation),
                     p.use_custom_shape_bone_size,
                     indexes.get(p.custom_shape_transform.name) if p.custom_shape_transform else None)
                    for p in rig.pose.bones],
        'locks': [tuple(p.lock_location) + tuple(p.lock_rotation) + tuple(p.lock_scale) for p in rig.pose.bones],
        'object_locks': tuple(rig.lock_location) + tuple(rig.lock_rotation) + tuple(rig.lock_scale),
        'collections': [(c.name, c.is_visible, c.is_solo, tuple(indexes[b.name] for b in c.bones))
                        for c in rig.data.collections_all],
        'show_shapes': rig.data.show_bone_custom_shapes,
        'rig_display': (rig.data.display_type, rig.display_type, rig.show_in_front),
        'weights': [[[(entry.group, entry.weight) for entry in vertex.groups] for vertex in mesh.data.vertices]
                    for mesh in common.get_meshes_objects(armature_name=rig.name, check=False)],
        'pose_heads': [tuple(p.head) for p in actual.pose.bones],
    }


def run():
    """A local material, cleanup or rename request must not silently remove the animation layer or unlock its bones."""
    filename = controlled if case in {'MATERIALS_CONTROLS', 'CLEANUP_CONTROLS', 'CUSTOM_SURFACE', 'CUSTOM_NAMES_SURFACE'} else raw
    assert bpy.ops.wm.open_mainfile(filepath=filename, load_ui=False, use_scripts=False) == {'FINISHED'}
    rig = max((obj for obj in bpy.context.scene.objects if obj.type == 'ARMATURE'), key=lambda obj: len(obj.data.bones))
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    scene = bpy.context.scene
    scene.armature = rig.name
    scene.repair_model_type = 'AUTO'
    scene.repair_preserve_ik = scene.repair_preserve_fk = scene.repair_preserve_constraints = False
    scene.repair_blender_bone_display = True
    scene.repair_model_scope = ('CUSTOM' if case.startswith('CUSTOM_') else case.split('_')[0])
    if case.startswith('CUSTOM_'):
        for key in ('repair_weights', 'repair_hierarchy', 'repair_shapekeys', 'repair_transforms',
                    'repair_clean_objects', 'repair_model_specific', 'repair_uvs', 'fix_materials',
                    'join_meshes', 'connect_bones', 'remove_zero_weight', 'combine_mats',
                    'repair_separate_mmd_overlays', 'repair_remove_duplicate_shadows', 'repair_apply_geometry_modifiers'):
            setattr(scene, key, False)
        scene.repair_rename_bones = case in {'CUSTOM_NAMES', 'CUSTOM_NAMES_SURFACE'}
        if case in {'CUSTOM_SURFACE', 'CUSTOM_NAMES_SURFACE'}:
            scene.fix_materials = scene.repair_uvs = True
        if case == 'CUSTOM_UV':
            scene.repair_uvs = True
    names_before = tuple(rig.data.bones.keys())
    uv_mesh = next(mesh for mesh in common.get_meshes_objects(armature_name=rig.name, check=False)
                   if mesh.data.uv_layers and len(mesh.data.uv_layers[0].uv))
    if case == 'CUSTOM_UV':
        finite_uv = uv_mesh.data.uv_layers[0].uv[0].vector.y
        uv_mesh.data.uv_layers[0].uv[0].vector.x = float('nan')
    rig.lock_location = rig.lock_rotation = rig.lock_scale = (True, False, True)
    for index, pose in enumerate(rig.pose.bones):
        if index % 3 == 0:
            pose.lock_location = pose.lock_rotation = pose.lock_scale = (True, True, True)
    before = snapshot(rig)
    manifest = rig.get('cats_animation_controls')
    from cats.ui.repair_modes import repair_effects
    effects = repair_effects(scene)
    assert not {'possible_axes', 'convert_rig', 'drop_controls'}.intersection(effects), effects
    if case.startswith('CUSTOM_'):
        assert ('uvs' in effects) == scene.repair_uvs
        assert ('materials' in effects) == scene.fix_materials
        assert ('names' in effects) == scene.repair_rename_bones
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}
    after = snapshot(rig)
    changes = [key for key in before if before[key] != after[key]]
    assert manifest == rig.get('cats_animation_controls'), ('LOCAL_MODE_REMOVED_CONTROL_LAYER', case,
                                                           before['bones'], after['bones'])
    assert not changes, ('LOCAL_MODE_CHANGED_RIG', case, changes)
    if case in {'CUSTOM_NAMES', 'CUSTOM_NAMES_SURFACE'}:
        # Authored Biped naming is already valid for external Humanoid mapping.
        assert tuple(rig.data.bones.keys()) == names_before
    if case == 'CUSTOM_UV':
        assert tuple(uv_mesh.data.uv_layers[0].uv[0].vector) == (0.0, finite_uv)
    if manifest:
        # Keeping only the manifest string would still leave broken controls.
        assert bpy.ops.cats_armature.switch_limb(limb='arm.L', mode='IK') == {'FINISHED'}
        assert bpy.ops.cats_armature.switch_limb(limb='arm.L', mode='FK') == {'FINISHED'}
    result = {'case': case, 'bones_kept': len(rig.data.bones), 'constraints_kept': len(before['constraints']),
              'drivers_kept': len(before['drivers']), 'rig_and_weight_state_unchanged': True,
              'control_manifest_kept': manifest is not None}
    Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print('REPAIR_SCOPE_BOUNDARY_OK', result)


run()
