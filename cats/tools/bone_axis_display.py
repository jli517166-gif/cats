"""Draw Blender-friendly bones without changing the rest frames used by exported avatars."""

from operator import attrgetter

import bpy
from mathutils import Vector

from . import bone_axis_repair


_SHAPE_TAG = 'cats_visual_bone_axis'
_THRESHOLD = 0.8660254


def _display_targets(bones):
    """Favor named joints and sequential accessories so nearby branches cannot choose an axis."""
    head = attrgetter('head_local')
    named = bone_axis_repair._named_bones(bones)
    targets = {bone.name: point - head(bone)
               for bone, point, _ in bone_axis_repair._joint_targets(named, head)}
    for bone, direction, _ in bone_axis_repair._numbered_directions(bones, bones.keys(), head):
        targets.setdefault(bone.name, direction)
    for bone in bones:
        if len(bone.children) == 1 and not bone.children[0].name.endswith(('_end', '+')):
            targets.setdefault(bone.name, head(bone.children[0]) - head(bone))
        elif not bone.children and bone.parent and len(bone.parent.children) == 1:
            direction = head(bone) - head(bone.parent)
            if direction.length:
                targets.setdefault(bone.name, direction.normalized() * bone.length)
    return targets


def _octahedron():
    """Share one unlinked wire shape so exports and the scene hierarchy gain no model geometry."""
    existing = next((obj for obj in bpy.data.objects if obj.get(_SHAPE_TAG)), None)
    if existing is not None:
        return existing
    mesh = bpy.data.meshes.new('CATS Viewport Bone Shape')
    mesh.from_pydata(
        [(0, 0, 0), (0, 1, 0), (.09, .2, 0), (0, .2, .09), (-.09, .2, 0), (0, .2, -.09)],
        [(tip, point) for tip in (0, 1) for point in range(2, 6)]
        + [(2, 3), (3, 4), (4, 5), (5, 2)], [],
    )
    obj = bpy.data.objects.new('CATS Viewport Bone Shape', mesh)
    obj[_SHAPE_TAG] = True
    return obj


def update(armature, clear=False):
    """Keep authored custom shapes and revert only shapes owned by this display mode."""
    targets = {} if clear else _display_targets(armature.data.bones)
    changed = checked = protected = 0
    shape = None
    for pose in armature.pose.bones:
        previous = pose.custom_shape
        ours = previous is not None and previous.get(_SHAPE_TAG)
        if clear:
            if ours:
                pose.custom_shape = None
                changed += 1
            continue
        direction = targets.get(pose.name)
        if direction is None or direction.length < 1e-5:
            continue
        checked += 1
        if previous is not None and not ours:
            protected += 1
            continue
        bone = pose.bone
        rest = bone.tail_local - bone.head_local
        if rest.normalized().dot(direction.normalized()) >= _THRESHOLD:
            continue
        local = bone.matrix_local.to_quaternion().inverted() @ direction.normalized()
        if shape is None:
            shape = _octahedron()
        pose.custom_shape = shape
        pose.custom_shape_transform = None
        pose.use_custom_shape_bone_size = False
        pose.custom_shape_scale_xyz = (direction.length,) * 3
        pose.custom_shape_rotation_euler = Vector((0, 1, 0)).rotation_difference(local).to_euler()
        pose.custom_shape_translation = (0, 0, 0)
        changed += 1
    if changed and not clear:
        armature.data.show_bone_custom_shapes = True
    print('Blender bone display: %d %s, %d checked, %d authored shape(s) kept.'
          % (changed, 'cleared' if clear else 'aligned', checked, protected))
    return changed, checked
