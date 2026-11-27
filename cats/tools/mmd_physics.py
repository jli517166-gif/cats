"""Remove PMX physics from the selected model before CATS repairs its rig."""

import bpy


_HELPERS = {'TRACK_TARGET', 'NON_COLLISION_CONSTRAINT', 'SPRING_CONSTRAINT', 'SPRING_GOAL'}
_PARTS = {'RIGID_BODY', 'JOINT'} | _HELPERS
_CONTAINERS = {'RIGID_GRP_OBJ', 'JOINT_GRP_OBJ', 'TEMPORARY_GRP_OBJ'}


def _model_root(obj):
    """Use the nearest tagged root because MMD models can have the same collection names."""
    while obj is not None and getattr(obj, 'mmd_type', None) != 'ROOT':
        obj = obj.parent
    return obj


def is_physics_object(obj):
    """Leave generated meshes out of the avatar mesh list even when built physics parents them to the rig."""
    return getattr(obj, 'mmd_type', None) in _PARTS


def _physics_objects(root):
    """Exclude nested models and identify generated parts by MMD Tools metadata."""
    return tuple(obj for obj in root.children_recursive if is_physics_object(obj) and _model_root(obj) == root)


def model_physics(armature):
    """Read the two persistent physics types separately for auditing and standalone bone tools."""
    root = _model_root(armature)
    if root is None:
        return (), ()
    objects = _physics_objects(root)
    bodies = tuple(obj for obj in objects if obj.mmd_type == 'RIGID_BODY')
    joints = tuple(obj for obj in objects if obj.mmd_type == 'JOINT')
    return bodies, joints


def bound_bones(armature, bodies):
    """Retain even unweighted bones when a physical body uses them as its attachment."""
    names = {obj.mmd_rigid.bone for obj in bodies}
    return names.intersection(armature.data.bones.keys())


def _unbuild_physics(context, armature):
    """Let MMD Tools restore its rig state and IK before deleting the objects used by its simulation."""
    active = context.view_layer.objects.active
    mode = armature.mode
    try:
        with context.temp_override(object=armature, active_object=armature):
            if mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
            try:
                if bpy.ops.mmd_tools.clean_rig() != {'FINISHED'}:
                    raise RuntimeError('MMD Tools could not clean built physics for %s' % armature.name)
            finally:
                if mode != 'OBJECT':
                    bpy.ops.object.mode_set(mode=mode)
    finally:
        context.view_layer.objects.active = active


def remove_model_physics(context, armature):
    """Apply the PMX repair policy once while preserving other models and unrelated scene objects."""
    root = _model_root(armature)
    if root is None:
        return False
    parts = set(_physics_objects(root))
    bodies = sum(obj.mmd_type == 'RIGID_BODY' for obj in parts)
    joints = sum(obj.mmd_type == 'JOINT' for obj in parts)
    helpers = sum(obj.mmd_type in _HELPERS for obj in parts)
    built = root.mmd_root.is_built
    if built:
        _unbuild_physics(context, armature)
        parts = set(_physics_objects(root))
    removed_tracks = 0
    for bone in armature.pose.bones:
        track = bone.constraints.get('mmd_tools_rigid_track')
        if track is not None and getattr(track, 'target', None) in parts:
            bone.constraints.remove(track)
            removed_tracks += 1
    if parts:
        containers = {obj.parent for obj in parts if obj.parent is not None
                      and obj.parent.mmd_type in _CONTAINERS and set(obj.parent.children).issubset(parts)}
        bpy.data.batch_remove(ids=tuple(parts | containers))
    print('Removed %d MMD rigid body object(s), %d joint(s), %d helper object(s) and %d leftover track(s).'
          % (bodies, joints, helpers, removed_tracks))
    return bool(bodies or joints or helpers or built)
