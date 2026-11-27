"""Exercise expression-safe mesh joining and SIMPLE non-deforming group preservation."""

import sys

import bpy


def add_mesh(armature, name, offset=0):
    """Make a bound triangle so the regular mesh join can be tested in background Blender."""
    data = bpy.data.meshes.new(name)
    data.from_pydata([(offset, 0, 0), (offset + 1, 0, 0), (offset, 1, 0)], [], [(0, 1, 2)])
    mesh = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(mesh)
    mesh.parent = armature
    modifier = mesh.modifiers.new('Armature', 'ARMATURE')
    modifier.object = armature
    return mesh


def fresh_rig():
    """Start each case with only its own objects so the operator cannot use a previous fixture."""
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for obj in bpy.context.view_layer.objects:
        obj.hide_set(False)
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    data = bpy.data.armatures.new('Preservation rig')
    rig = bpy.data.objects.new('Preservation rig', data)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.context.scene.armature = rig.name
    return rig


def simple_skin():
    """Prevent merges from activating weights that Blender previously ignored."""
    rig = fresh_rig()
    bpy.ops.object.mode_set(mode='EDIT')
    for name, parent, deform in (
        ('Hips', '', True), ('Spine', 'Hips', True), ('Left arm', 'Spine', True),
        ('Left wrist', 'Left arm', False), ('Inactive helper', 'Left arm', False),
        ('Weighted helper', 'Left wrist', True),
    ):
        bone = rig.data.edit_bones.new(name)
        bone.parent = rig.data.edit_bones.get(parent)
        bone.head = bone.parent.tail if bone.parent else (0, 0, 0)
        bone.tail = bone.head + type(bone.head)((0, 0, 0.2))
        bone.use_deform = deform
    bpy.ops.object.mode_set(mode='OBJECT')
    mesh = add_mesh(rig, 'SIMPLE weighted mesh')
    for name, vertices, weight in (
        ('Left arm', [0, 2], 0.25), ('Spine', [0, 1, 2], 0.25),
        ('Inactive helper', [0], 0.5), ('Left wrist', [1, 2], 0.75),
        ('Weighted helper', [2], 0.5),
    ):
        mesh.vertex_groups.new(name=name).add(vertices, weight, 'REPLACE')
    bpy.context.scene.repair_model_scope = 'SIMPLE'
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}
    assert 'Inactive helper' not in rig.data.bones and 'Weighted helper' not in rig.data.bones
    assert not rig.data.bones['Left wrist'].use_deform
    assert mesh.vertex_groups['Inactive helper'].weight(0) == 0.5
    assert mesh.vertex_groups['Left wrist'].weight(1) == 0.75
    assert mesh.vertex_groups['Left arm'].weight(0) == 0.25
    assert mesh.vertex_groups['Left arm'].weight(2) == 0.75
    assert mesh.vertex_groups['Spine'].weight(2) == 0.25
    print('PASS SIMPLE: one inactive group retained as a mask, one active group moved to a deform ancestor.')


def mesh_join(specification, shared_name):
    """Verify both VRM pointer types and prevent independent morphs from becoming one morph."""
    from cats.tools.armature import _join_repair_meshes
    from cats.tools.common import clean_shapekeys
    from cats.tools.vrm_expressions import morph_bindings, protected_shape_names

    rig = fresh_rig()
    bpy.ops.object.mode_set(mode='EDIT')
    bone = rig.data.edit_bones.new('Hips')
    bone.head = (0, 0, 0)
    bone.tail = (0, 0, 1)
    bpy.ops.object.mode_set(mode='OBJECT')
    first = add_mesh(rig, 'Expression source')
    second = add_mesh(rig, 'Other mesh', 2)
    for mesh, shape in ((first, 'mmd_authored_target'), (second, 'mmd_authored_target' if shared_name else 'other')):
        mesh.shape_key_add(name='Basis')
        mesh.shape_key_add(name=shape)
    extension = rig.data.vrm_addon_extension
    extension.spec_version = specification
    if specification == '1.0':
        bind = extension.vrm1.expressions.all_name_to_expression_dict()['happy'].morph_target_binds.add()
        node = bind.node
    else:
        group = extension.vrm0.blend_shape_master.blend_shape_groups.add()
        group.name = 'Test'
        bind = group.binds.add()
        node = bind.mesh
    node.mesh_object_name = first.name
    bind.index = 'mmd_authored_target'

    bpy.context.view_layer.update()
    meshes = _join_repair_meshes(rig, [first, second],
                                {'shapekeys': False, 'apply_geometry_modifiers': False}, ())
    (owner, key_name), = morph_bindings(rig)
    target = bpy.data.objects[owner.mesh_object_name]
    assert len(meshes) == (2 if shared_name else 1), len(meshes)
    assert target in meshes and target.data.shape_keys.key_blocks.get(key_name)
    if shared_name:
        assert target == first and second in meshes
    protected = protected_shape_names(rig, meshes)
    clean_shapekeys(target, protected_names=protected[target.name])
    assert target.data.shape_keys.key_blocks.get(key_name)
    print('PASS VRM', specification, 'collision' if shared_name else 'redirect', len(meshes), target.name)


def main():
    """Enable the same extensions as the native VRM export workflow."""
    source, = sys.argv[sys.argv.index('--') + 1:]
    sys.path.insert(0, source)
    for name in ('bl_ext.blender_org.vrm', 'cats'):
        assert bpy.ops.preferences.addon_enable(module=name) == {'FINISHED'}
    simple_skin()
    for version in ('0.0', '1.0'):
        mesh_join(version, shared_name=False)
        mesh_join(version, shared_name=True)


if __name__ == '__main__':
    main()
