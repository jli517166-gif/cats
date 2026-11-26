"""Keep PMX physics cleanup scoped to the avatar and its selected repair mode."""

import bpy


def model_physics(armature):
    """Use the MMD object hierarchy because collection names are shared across avatars."""
    root = armature.parent
    while root is not None and getattr(root, 'mmd_type', None) != 'ROOT':
        root = root.parent
    if root is None:
        return (), ()
    objects = tuple(root.children_recursive)
    bodies = tuple(obj for obj in objects if getattr(obj, 'mmd_type', None) == 'RIGID_BODY')
    joints = tuple(obj for obj in objects if getattr(obj, 'mmd_type', None) == 'JOINT')
    return bodies, joints


def bound_bones(armature, bodies):
    """Retain even unweighted bones when a physical body uses them as its attachment."""
    names = {obj.mmd_rigid.bone for obj in bodies}
    return names.intersection(armature.data.bones.keys())


def remove_physics(bodies, joints):
    """Remove only typed bodies and joints once, without deleting their shared collections."""
    if bodies or joints:
        labels = ('RIGID_GRP_OBJ', 'JOINT_GRP_OBJ')
        parts = set(bodies + joints)
        parents = {obj.parent for obj in parts if obj.parent is not None}
        containers = {obj for obj in parents if getattr(obj, 'mmd_type', None) in labels
                      and set(obj.children).issubset(parts)}
        bpy.data.batch_remove(ids=tuple(parts | containers))
    print('Removed %d MMD rigid body object(s) and %d joint object(s). ' % (len(bodies), len(joints)))
