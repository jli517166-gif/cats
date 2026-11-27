"""Verify that repair bakes transforms without editing other users of the same mesh."""
import sys

import bpy
from mathutils import Matrix


def world_vertices(obj, coordinates):
    """Use world coordinates because baking moves the same points between data and object transforms."""
    return tuple(obj.matrix_world @ point.co for point in coordinates)


def main():
    """Exercise the same transform helper used by ARMATURE, FULL and the manual operators."""
    source, = sys.argv[sys.argv.index('--') + 1:]
    sys.path.insert(0, source)
    assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
    from cats.tools import common

    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    rig_data = bpy.data.armatures.new('Shared data test rig')
    rig = bpy.data.objects.new('Shared data test rig', rig_data)
    scene = bpy.context.scene
    scene.collection.objects.link(rig)
    bpy.context.view_layer.update()
    scene.armature = rig.name
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bone = rig_data.edit_bones.new('Hips')
    bone.head, bone.tail = (0, 0, 0), (0, 0, 1)
    bpy.ops.object.mode_set(mode='OBJECT')

    mesh = bpy.data.meshes.new('Shared body geometry')
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    body = bpy.data.objects.new('Character body', mesh)
    other = bpy.data.objects.new('Independent object', mesh)
    for obj in (body, other):
        scene.collection.objects.link(obj)
    body.parent = rig
    body.scale = (2, 3, 4)
    body.location = (1, 2, 3)
    other.location = (-4, -3, -2)
    body.shape_key_add(name='Basis')
    key = body.shape_key_add(name='Smile')
    key.data[0].co.z += 0.2
    bpy.context.view_layer.update()

    primary = world_vertices(body, body.data.vertices)
    sibling = world_vertices(other, other.data.vertices)
    morph = world_vertices(body, body.data.shape_keys.key_blocks['Smile'].data)
    common.apply_transforms()
    bpy.context.view_layer.update()
    assert body.data != mesh and other.data == mesh
    assert body.matrix_basis == Matrix.Identity(4)
    assert len(body.data.vertices) == len(other.data.vertices) == 3
    assert world_vertices(body, body.data.vertices) == primary
    assert world_vertices(other, other.data.vertices) == sibling
    transformed_morph = world_vertices(body, body.data.shape_keys.key_blocks['Smile'].data)
    assert max((a - b).length for a, b in zip(morph, transformed_morph, strict=True)) < 1e-6
    print('PASS shared transform: 2 objects, 3 vertices each, unchanged world-space shape key.')

    container = bpy.data.objects.new('FBX coordinate frame', None)
    scene.collection.objects.link(container)
    container.rotation_euler[0] = 1.57079632679
    container.location = (2, 4, 6)
    rig.parent = container
    bpy.context.view_layer.update()
    original_world = rig.matrix_world.copy()
    mesh_world = world_vertices(body, body.data.vertices)
    common.remove_empty()
    bpy.context.view_layer.update()
    assert rig.parent is None and 'FBX coordinate frame' not in bpy.data.objects
    assert max(abs(a - b) for row_a, row_b in zip(original_world, rig.matrix_world)
               for a, b in zip(row_a, row_b)) < 1e-6
    assert max((a - b).length for a, b in zip(mesh_world, world_vertices(body, body.data.vertices))) < 1e-6
    print('PASS container cleanup: 1 rig and 1 mesh kept their world transforms.')


if __name__ == '__main__':
    main()
