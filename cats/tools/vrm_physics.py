"""Remove VRM spring metadata and its generated viewport helpers together."""

import re

import bpy
from mathutils import Matrix

from . import bone_axis_repair, common as Common
from .model_profile import vrm_humanoid_assignments


def _physics(extension):
    """Read both schemas because converted VRM files can still carry inactive physics data."""
    spring = extension.spring_bone1
    secondary = extension.vrm0.secondary_animation
    entries = [(collider, True) for collider in spring.colliders]
    entries.extend((collider, False) for group in secondary.collider_groups
                   for collider in group.colliders)
    return spring, secondary, entries


def _collider_objects(armature, entries):
    """Only remove objects owned by this model, including the generated capsule endpoints."""
    objects = set()
    for collider, capsule_supported in entries:
        obj = collider.bpy_object
        if obj is None or obj.type != 'EMPTY' or obj.parent not in {None, armature}:
            continue
        objects.add(obj)
        if capsule_supported and collider.shape_type == 'Capsule':
            objects.update(child for child in obj.children if child.type == 'EMPTY'
                           and not child.children and re.search(r' End(?:\.\d+)?$', child.name))
    return objects


def _prune_leaves(armature, meshes, candidates):
    """Drop physics-only endpoints with no skin, children, controls or humanoid assignment."""
    animated = any(data.animation_data and (data.animation_data.action or data.animation_data.nla_tracks
                                            or data.animation_data.drivers)
                   for data in (armature, armature.data))
    if not candidates or animated:
        return 0
    used = {name for mesh in meshes for name in Common.get_used_vertex_group_names(mesh)}
    protected = bone_axis_repair.external_axis_references(armature)
    protected.update(vrm_humanoid_assignments(armature.data).values())
    identity = Matrix.Identity(4)
    names = {bone.name for bone in armature.data.bones
             if bone.parent is not None and not bone.children
             and bone.name in candidates and bone.name not in used | protected}
    names = {name for name in names if not armature.pose.bones[name].constraints
             and all(abs(a - b) <= 1e-5 for row, rest in
                     zip(armature.pose.bones[name].matrix_basis, identity) for a, b in zip(row, rest))}
    if names:
        Common.set_active(armature)
        Common.switch('EDIT')
        for name in sorted(names):
            armature.data.edit_bones.remove(armature.data.edit_bones[name])
        Common.switch('OBJECT')
    return len(names)


def _removable_objects(armature, candidates):
    """Keep referenced collider families because constraints, drivers and modifiers can still use them."""
    if not candidates:
        return set()
    users = bpy.data.user_map(subset=candidates)
    protected = {
        obj for obj in candidates
        if any(owner not in candidates and owner != armature.data
               and not isinstance(owner, (bpy.types.Collection, bpy.types.Scene))
               for owner in users[obj])
        or any(child not in candidates for child in obj.children)
    }
    # Retaining a capsule or one of its endpoints must also retain their parent
    # and child links. Dependencies between candidates can span several objects.
    pending = protected.copy()
    while pending:
        attached = {
            obj for obj in candidates - protected
            if obj.parent in pending or bool(users[obj] & pending)
        }
        protected.update(attached)
        pending = attached
    return candidates - protected


def remove(armature, meshes):
    """Clear definitions and helpers together so the next save/export cannot revive stale physics."""
    extension = getattr(armature.data, 'vrm_addon_extension', None)
    if extension is None:
        return
    if armature.mode != 'OBJECT' or armature.data.users != 1:
        print('VRM physics: 0 removed (requires Object Mode and an unshared armature datablock).')
        return
    spring, secondary, entries = _physics(extension)
    object_candidates = _collider_objects(armature, entries)
    objects = _removable_objects(armature, object_candidates)
    candidates = {joint.node.bone_name for item in spring.springs for joint in item.joints}
    candidates.update(node.bone_name for group in secondary.bone_groups for node in group.bones)
    candidates.update(collider.node.bone_name for collider in spring.colliders)
    candidates.update(group.node.bone_name for group in secondary.collider_groups)
    spring_count = len(spring.springs) + len(secondary.bone_groups)
    group_count = len(spring.collider_groups) + len(secondary.collider_groups)
    spring.springs.clear()
    spring.collider_groups.clear()
    spring.colliders.clear()
    spring.active_spring_index = spring.active_collider_group_index = spring.active_collider_index = 0
    secondary.bone_groups.clear()
    secondary.collider_groups.clear()
    secondary.active_bone_group_index = secondary.active_collider_group_index = 0
    if objects:
        bpy.data.batch_remove(ids=tuple(objects))
    removed_bones = _prune_leaves(armature, meshes, candidates)
    print('VRM physics: removed %d spring(s), %d collider(s), %d group(s), %d object(s), '
          '%d unbound endpoint bone(s); kept %d referenced or attached object(s).'
          % (spring_count, len(entries), group_count, len(objects), removed_bones,
             len(object_candidates - objects)))
