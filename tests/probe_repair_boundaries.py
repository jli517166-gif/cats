"""Reproduce data loss at manual weight merging, display restore and VRM cleanup boundaries."""

import json
from pathlib import Path
import sys

import bpy


def fixture():
    """Use weighted helpers and a perpendicular bone axis so the real operators have work to do."""
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    data = bpy.data.armatures.new('BoundaryRig')
    rig = bpy.data.objects.new('BoundaryRig', data)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.context.scene.armature = rig.name
    bpy.ops.object.mode_set(mode='EDIT')
    for name, head, tail, parent in (
        ('Main', (0, 0, 0), (1, 0, 0), None),
        ('Helper', (0, 0, 1), (0, 0, 2), 'Main'),
        ('Other', (1, 0, 0), (1, 0, 1), None),
    ):
        bone = data.edit_bones.new(name)
        bone.head, bone.tail = head, tail
        if parent:
            bone.parent = data.edit_bones[parent]
    bpy.ops.object.mode_set(mode='OBJECT')
    mesh_data = bpy.data.meshes.new('BoundaryMesh')
    mesh_data.from_pydata([(0, 0, 0), (0, 0, 1), (1, 0, 0)], [], [(0, 1, 2)])
    mesh = bpy.data.objects.new('BoundaryMesh', mesh_data)
    bpy.context.collection.objects.link(mesh)
    mesh.parent = rig
    mesh.modifiers.new('Armature', 'ARMATURE').object = rig
    for name, weight in (('Main', .8), ('Helper', .8), ('Other', .4), ('Mask', .65)):
        mesh.vertex_groups.new(name=name).add([0, 1, 2], weight, 'REPLACE')
    return rig, mesh


def display_restore(output):
    """A display-only action must restore dormant shape settings as well as the shape pointer."""
    rig, mesh = fixture()
    pose = rig.pose.bones['Main']
    pose.custom_shape_transform = rig.pose.bones['Other']
    pose.use_custom_shape_bone_size = True
    pose.custom_shape_scale_xyz = (2, 3, 4)
    pose.custom_shape_rotation_euler = (.1, .2, .3)
    pose.custom_shape_translation = (.2, .3, .4)
    rig.data.show_bone_custom_shapes = False

    def capture():
        """Capture settings that matter when the user later assigns their own controller shape."""
        return (pose.custom_shape_transform.name if pose.custom_shape_transform else None,
                pose.use_custom_shape_bone_size, tuple(pose.custom_shape_scale_xyz),
                tuple(pose.custom_shape_rotation_euler), tuple(pose.custom_shape_translation),
                rig.data.show_bone_custom_shapes)

    expected = capture()
    bpy.context.scene.repair_model_scope = 'DISPLAY_AXES'
    bpy.context.scene.repair_clear_axis_display = False
    assert bpy.ops.cats_armature.fix('EXEC_DEFAULT') == {'FINISHED'}
    assert pose.custom_shape is not None
    # A second invocation must retain the first snapshot across a save/reopen.
    assert bpy.ops.cats_armature.fix('EXEC_DEFAULT') == {'FINISHED'}
    bpy.ops.wm.save_as_mainfile(filepath=str(output / 'display-roundtrip.blend'))
    bpy.ops.wm.open_mainfile(filepath=str(output / 'display-roundtrip.blend'), use_scripts=False)
    rig = bpy.data.objects['BoundaryRig']
    pose = rig.pose.bones['Main']
    bpy.context.scene.repair_clear_axis_display = True
    assert bpy.ops.cats_armature.fix('EXEC_DEFAULT') == {'FINISHED'}
    actual = capture()
    print('DISPLAY_RESTORE', json.dumps({'before': expected, 'after': actual}), flush=True)
    assert actual == expected, (actual, expected)
    assert pose.custom_shape is None


def manual_merge(output):
    """The public merge-to-parent operator must preserve other deform weights and modifier masks."""
    rig, mesh = fixture()
    for name, weight in (('Main', .5), ('Helper', .2), ('Other', .3)):
        mesh.vertex_groups[name].add([1], weight, 'REPLACE')
    for bone in rig.data.bones:
        bone.select = bone.name == 'Helper'
    rig.data.bones.active = rig.data.bones['Helper']
    bpy.ops.object.mode_set(mode='POSE')
    bpy.context.scene.keep_merged_bones = False
    assert bpy.ops.cats_manual.merge_weights('EXEC_DEFAULT') == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    main, other, mask = (mesh.vertex_groups[name].weight(0) for name in ('Main', 'Other', 'Mask'))
    ratio = main / (main + other)
    print('MANUAL_MERGE', json.dumps({'main': main, 'other': other, 'mask': mask, 'ratio': ratio}), flush=True)
    assert abs(ratio - .8) < 1e-6, ratio
    assert abs(mask - .65) < 1e-6, mask
    assert abs(mesh.vertex_groups['Main'].weight(1) - .7) < 1e-6
    assert abs(mesh.vertex_groups['Other'].weight(1) - .3) < 1e-6
    assert 'Helper' not in rig.data.bones and 'Helper' not in mesh.vertex_groups


def vrm_references(output):
    """A collider used as an external constraint target remains useful after its physics is cleared."""
    rig, mesh = fixture()
    assert bpy.ops.preferences.addon_enable(module='bl_ext.blender_org.vrm') == {'FINISHED'}
    from cats.tools import vrm_physics
    collider = rig.data.vrm_addon_extension.spring_bone1.colliders.add()
    collider.node.bone_name = 'Helper'
    obj = bpy.data.objects.new('BoundCollider', None)
    bpy.context.collection.objects.link(obj)
    obj.parent = rig
    collider.bpy_object = obj
    observer = bpy.data.objects.new('ExternalFollow', None)
    bpy.context.collection.objects.link(observer)
    follow = observer.constraints.new('COPY_LOCATION')
    follow.target = obj
    target_name = obj.name
    vrm_physics.remove(rig, [mesh])
    print('VRM_REFERENCE', target_name, follow.target.name if follow.target else None, flush=True)
    assert follow.target is not None and follow.target.name == target_name
    assert not rig.data.vrm_addon_extension.spring_bone1.colliders


def vrm_reference_types(output):
    """Exercise real dependency kinds and an unused collider in the same cleanup pass."""
    rig, mesh = fixture()
    assert bpy.ops.preferences.addon_enable(module='bl_ext.blender_org.vrm') == {'FINISHED'}
    from cats.tools import vrm_physics
    spring = rig.data.vrm_addon_extension.spring_bone1

    def collider(name, capsule=False):
        """Build capsule endpoints using the VRM add-on's own shape conversion."""
        obj = bpy.data.objects.new(name, None)
        bpy.context.collection.objects.link(obj)
        obj.parent = rig
        entry = spring.colliders.add()
        entry.node.bone_name = 'Helper'
        entry.bpy_object = obj
        if capsule:
            entry.shape_type = 'Capsule'
        return obj

    driven = collider('DriverCollider')
    mirror = collider('MirrorCollider')
    shared = collider('SharedCollider')
    capsule = collider('CapsuleCollider', capsule=True)
    unused = collider('UnusedCollider')
    unused_name = unused.name
    free_capsule = collider('UnusedCapsule', capsule=True)
    free_names = {free_capsule.name, *(child.name for child in free_capsule.children)}
    endpoint = capsule.children[0]
    endpoint_name = endpoint.name
    observer = bpy.data.objects.new('DriverObserver', None)
    bpy.context.collection.objects.link(observer)
    observer['amount'] = 0.0
    driver = observer.driver_add('["amount"]').driver
    variable = driver.variables.new()
    variable.type = 'TRANSFORMS'
    variable.targets[0].id = driven
    mesh.modifiers.new('Mirror', 'MIRROR').mirror_object = mirror
    second_data = bpy.data.armatures.new('OtherRig')
    second_data.vrm_addon_extension.spring_bone1.colliders.add().bpy_object = shared
    follow = observer.constraints.new('COPY_LOCATION')
    follow.target = endpoint
    kept = {driven.name, mirror.name, shared.name, capsule.name, endpoint_name}
    vrm_physics.remove(rig, [mesh])
    assert kept.issubset(bpy.data.objects.keys())
    assert unused_name not in bpy.data.objects
    assert not free_names.intersection(bpy.data.objects.keys())
    assert follow.target and follow.target.name == endpoint_name
    assert not spring.colliders
    print('VRM_REFERENCE_TYPES', len(kept), 'kept', 1 + len(free_names), 'removed', flush=True)


def main():
    """Run each boundary independently so the first failure cannot hide the other regressions."""
    addon, output, case = sys.argv[sys.argv.index('--') + 1:]
    sys.path.insert(0, addon)
    assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
    output = Path(output)
    output.mkdir(exist_ok=True, parents=True)
    {'display': display_restore, 'weights': manual_merge, 'vrm': vrm_references,
     'vrm_types': vrm_reference_types}[case](output)
    print('REPAIR_BOUNDARY_OK', case, bpy.app.version_string, flush=True)


if __name__ == '__main__':
    main()
