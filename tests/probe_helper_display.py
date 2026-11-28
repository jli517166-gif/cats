"""Catch accessory reparenting and oversized display without changing original skinning data."""
import hashlib
import json
from pathlib import Path
import struct
import sys

import bpy
from mathutils import Vector

source, raw, output, case = sys.argv[sys.argv.index('--') + 1:]
sys.path.insert(0, source)
assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
from cats.tools import bone_axis_display, common
from cats.tools.axis_joint_names import canonical_axis_joint


def load_raw():
    """Use an independent original for each check so one repaired variant cannot conceal damage."""
    assert bpy.ops.wm.open_mainfile(filepath=raw, load_ui=False, use_scripts=False) == {'FINISHED'}
    rig = max((obj for obj in bpy.context.scene.objects if obj.type == 'ARMATURE'),
              key=lambda obj: len(obj.data.bones))
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.context.scene.armature = rig.name
    return rig


def heads(rig):
    """Check evaluated world positions because correct stored parents alone cannot prove movement."""
    bpy.context.view_layer.update()
    evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return {bone.name: rig.matrix_world @ bone.head for bone in evaluated.pose.bones}


def signature(rig):
    """A visual repair must leave binding, mesh geometry and actual stored vertex weights exact."""
    digest = hashlib.sha256()
    for mesh in common.get_meshes_objects(armature_name=rig.name, check=False):
        digest.update(json.dumps([group.name for group in mesh.vertex_groups]).encode())
        for vertex in mesh.data.vertices:
            digest.update(struct.pack('<3f', *vertex.co))
            for entry in vertex.groups:
                digest.update(struct.pack('<If', entry.group, entry.weight))
    return ([(b.name, b.parent.name if b.parent else None, tuple(b.head_local), tuple(b.tail_local),
              [list(row) for row in b.matrix_local]) for b in rig.data.bones], digest.hexdigest())


def shown_axis(rig, name):
    """Measure the visible custom shape axis rather than mistaking the protected bind axis for display."""
    bone, pose = rig.data.bones[name], rig.pose.bones[name]
    if pose.custom_shape and pose.custom_shape.get('cats_visual_bone_axis'):
        return (bone.matrix_local.to_quaternion() @
                (pose.custom_shape_rotation_euler.to_quaternion() @ Vector((0, 1, 0)))), pose.custom_shape_scale_xyz.y
    return bone.tail_local - bone.head_local, bone.length


def hierarchy_case():
    """A detached weapon's rest position near a foot must not change its authored hand attachment."""
    rig = load_raw()
    scene = bpy.context.scene
    scene.repair_model_type, scene.repair_model_scope = 'AUTO', 'FULL'
    scene.repair_preserve_ik = scene.repair_preserve_fk = scene.repair_preserve_constraints = False
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}
    tape = ['Skn_Wpn_Tape_%02d' % i for i in range(1, 9)]
    parents = {name: rig.data.bones[name].parent.name for name in tape}
    assert all(canonical_axis_joint(parent) == 'Right wrist' for parent in parents.values()), ('WRONG_WEAPON_PARENT', parents)
    wrist = next(b for b in rig.pose.bones if canonical_axis_joint(b.name) == 'Right wrist')
    before = heads(rig)
    wrist.location += Vector((.02, .01, -.01))
    after = heads(rig)
    moved = after[wrist.name] - before[wrist.name]
    error = max(((after[name] - before[name]) - moved).length for name in tape)
    assert moved.length > .01 and error < 1e-5, ('WEAPON_FOLLOW_ERROR', error)
    return {'parents': parents, 'world_displacement_error': error}


def sibling_case():
    """Numbered peer joints supported by elongated skin must display along the actual ribbon."""
    rig = load_raw()
    before = signature(rig)
    bone_axis_display.update(rig)
    tape = ['Skn_Wpn_Tape_%02d' % i for i in range(1, 9)]
    errors = []
    for index, name in enumerate(tape):
        b = rig.data.bones[name]
        next_bone = rig.data.bones[tape[min(index + 1, 7)]]
        expected = next_bone.head_local - b.head_local if index < 7 else b.head_local - rig.data.bones[tape[6]].head_local
        axis, length = shown_axis(rig, name)
        if axis.normalized().dot(expected.normalized()) < .999 or abs(length - expected.length) > 1e-5:
            errors.append((name, axis.normalized().dot(expected.normalized()), length, expected.length))
    assert not errors, ('RIBBON_DISPLAY_NOT_ALIGNED', errors)
    assert signature(rig) == before
    destination = Path(output).with_suffix('.blend')
    rig_name = rig.name
    assert bpy.ops.wm.save_as_mainfile(filepath=str(destination), compress=True) == {'FINISHED'}
    assert bpy.ops.wm.open_mainfile(filepath=str(destination), load_ui=False, use_scripts=False) == {'FINISHED'}
    rig = bpy.data.objects[rig_name]
    assert signature(rig) == before
    bone_axis_display.update(rig, clear=True)
    assert all(rig.pose.bones[name].custom_shape is None for name in tape)
    return {'ribbon_bones': len(tape), 'binding_and_weights_unchanged': True, 'saved_reopened_cleared': True}


def length_case():
    """Catch direction-only early returns, while rejecting siblings whose skin runs across their numbered row."""
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    data = bpy.data.armatures.new('DisplayBoundary')
    rig = bpy.data.objects.new(data.name, data)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.context.scene.armature = rig.name
    bpy.ops.object.mode_set(mode='EDIT')
    specs = [('Root', (0, 0, 0), (0, 1, 0), None)]
    for i in range(3):
        specs.append(('Skn_Long_%02d' % (i + 1), (i, 0, 0), (i + 10, 0, 0),
                      'Skn_Long_%02d' % i if i else 'Root'))
        for family, z in (('Ribbon', 2), ('HairRow', 4), ('Empty', 6), ('Authored', 8)):
            specs.append(('Skn_%s_%02d' % (family, i + 1), (i, 0, z), (i, 3, z), 'Root'))
    specs.extend([('Correct', (0, 0, 10), (1, 0, 10), 'Root'),
                  ('CorrectChild', (1, 0, 10), (2, 0, 10), 'Correct')])
    for name, head, tail, parent in specs:
        bone = data.edit_bones.new(name)
        bone.head, bone.tail = head, tail
        bone.parent = data.edit_bones.get(parent) if parent else None
    bpy.ops.object.mode_set(mode='OBJECT')
    vertices, groups = [], {}
    for family, z in (('Ribbon', 2), ('HairRow', 4), ('Authored', 8)):
        for i in range(3):
            indexes = []
            for offset in (-.3, -.1, .1, .3):
                indexes.append(len(vertices))
                vertices.append((i + offset, 0, z) if family != 'HairRow' else (i, 0, z + offset))
            groups['Skn_%s_%02d' % (family, i + 1)] = indexes
    mesh_data = bpy.data.meshes.new('SkinSupport')
    mesh_data.from_pydata(vertices, [], [])
    mesh = bpy.data.objects.new(mesh_data.name, mesh_data)
    bpy.context.collection.objects.link(mesh)
    mesh.parent = rig
    mesh.modifiers.new('Armature', 'ARMATURE').object = rig
    for name, indexes in groups.items():
        mesh.vertex_groups.new(name=name).add(indexes, 1, 'REPLACE')
    authored = rig.pose.bones['Skn_Authored_02']
    authored.custom_shape = mesh
    authored.custom_shape_scale_xyz = (2, 3, 4)
    bpy.context.view_layer.update()
    before = signature(rig)
    bone_axis_display.update(rig)
    for i in range(1, 4):
        axis, length = shown_axis(rig, 'Skn_Long_%02d' % i)
        assert abs(length - 1) < 1e-5, ('OVERSIZED_CHAIN_DISPLAY', i, length)
        axis, length = shown_axis(rig, 'Skn_Ribbon_%02d' % i)
        assert axis.normalized().dot(Vector((1, 0, 0))) > .999 and abs(length - 1) < 1e-5
        assert rig.pose.bones['Skn_HairRow_%02d' % i].custom_shape is None
        assert rig.pose.bones['Skn_Empty_%02d' % i].custom_shape is None
    assert rig.pose.bones['Correct'].custom_shape is None
    assert authored.custom_shape == mesh and tuple(authored.custom_shape_scale_xyz) == (2, 3, 4)
    assert signature(rig) == before
    bone_axis_display.update(rig, clear=True)
    assert signature(rig) == before and rig.pose.bones['Skn_Long_01'].custom_shape is None
    return {'long_chain': 3, 'supported_siblings': 3, 'ambiguous_or_unweighted_kept': 6,
            'authored_shape_kept': True, 'correct_display_kept': True, 'binding_and_weights_unchanged': True}


result = {'hierarchy': hierarchy_case, 'sibling': sibling_case, 'length': length_case}[case]()
Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print('HELPER_BOUNDARY_OK', case, result)
