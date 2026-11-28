"""Draw Blender-friendly bones without changing the rest frames used by exported avatars."""

import json
from operator import attrgetter

import bpy
from mathutils import Vector

from . import bone_axis_repair


_SHAPE_TAG = 'cats_visual_bone_axis'
_SETTINGS_TAG = 'cats_visual_bone_settings'
_VISIBILITY_TAG = 'cats_visual_shape_visibility'
_THRESHOLD = 0.8660254


def _finger_ends(named):
    """Continue anatomical finger joints because imported leaf axes and synthetic end markers can point sideways."""
    for side in ('L', 'R'):
        for finger, first in bone_axis_repair._FINGERS:
            middle = named.get('%s%d_%s' % (finger, first + 1, side))
            tip = named.get('%s%d_%s' % (finger, first + 2, side))
            if middle is None or tip is None or tip.parent != middle:
                continue
            incoming = tip.head_local - middle.head_local
            if incoming.length < 1e-5:
                continue
            end = next((child for child in tip.children if child.name == tip.name + '_end'), None)
            direction = end.head_local - tip.head_local if end else incoming * .75
            if direction.length < 1e-5 or direction.normalized().dot(incoming.normalized()) < .5:
                direction = incoming * .75
            yield tip.name, direction


def _display_targets(bones):
    """Favor named joints and sequential accessories so nearby branches cannot choose an axis."""
    head = attrgetter('head_local')
    named = bone_axis_repair._named_bones(bones)
    targets = {bone.name: point - head(bone)
               for bone, point, _ in bone_axis_repair._joint_targets(named, head)}
    for bone, direction, _ in bone_axis_repair._numbered_directions(bones, bones.keys(), head):
        targets.setdefault(bone.name, direction)
    targets.update(_finger_ends(named))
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


def _save_settings(pose):
    """Persist the first settings snapshot so repeated runs and .blend reloads remain reversible."""
    pose[_SETTINGS_TAG] = json.dumps({
        'transform': pose.custom_shape_transform.name if pose.custom_shape_transform else '',
        'bone_size': pose.use_custom_shape_bone_size,
        'scale': tuple(pose.custom_shape_scale_xyz),
        'rotation': tuple(pose.custom_shape_rotation_euler),
        'translation': tuple(pose.custom_shape_translation),
    })


def _restore_settings(pose, armature):
    """Restore dormant controller settings because assigning another shape later reuses them."""
    saved = json.loads(pose[_SETTINGS_TAG])
    target = armature.pose.bones.get(saved['transform'])
    pose.custom_shape_transform = target
    pose.use_custom_shape_bone_size = saved['bone_size']
    pose.custom_shape_scale_xyz = saved['scale']
    pose.custom_shape_rotation_euler = saved['rotation']
    pose.custom_shape_translation = saved['translation']
    del pose[_SETTINGS_TAG]
    if saved['transform'] and target is None:
        print('Bone display restore: missing original transform bone %s for %s.'
              % (saved['transform'], pose.name))


def update(armature, clear=False):
    """Keep authored custom shapes and revert only shapes owned by this display mode."""
    targets = {} if clear else _display_targets(armature.data.bones)
    changed = checked = protected = restored = legacy = 0
    shape = None
    for pose in armature.pose.bones:
        previous = pose.custom_shape
        ours = previous is not None and previous.get(_SHAPE_TAG)
        if clear:
            if ours:
                pose.custom_shape = None
                if _SETTINGS_TAG in pose:
                    _restore_settings(pose, armature)
                    restored += 1
                else:
                    legacy += 1
                changed += 1
            elif _SETTINGS_TAG in pose:
                # A user-assigned replacement shape owns its current settings.
                del pose[_SETTINGS_TAG]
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
        if not ours:
            _save_settings(pose)
        pose.custom_shape = shape
        pose.custom_shape_transform = None
        pose.use_custom_shape_bone_size = False
        pose.custom_shape_scale_xyz = (direction.length,) * 3
        pose.custom_shape_rotation_euler = Vector((0, 1, 0)).rotation_difference(local).to_euler()
        pose.custom_shape_translation = (0, 0, 0)
        changed += 1
    if changed and not clear:
        if _VISIBILITY_TAG not in armature.data:
            armature.data[_VISIBILITY_TAG] = armature.data.show_bone_custom_shapes
        armature.data.show_bone_custom_shapes = True
    if clear:
        if _VISIBILITY_TAG in armature.data:
            armature.data.show_bone_custom_shapes = armature.data[_VISIBILITY_TAG]
            del armature.data[_VISIBILITY_TAG]
        print('Restored %d bone display setting(s); %d legacy shape(s) had no settings snapshot.'
              % (restored, legacy))
    print('Blender bone display: %d %s, %d checked, %d authored shape(s) kept.'
          % (changed, 'cleared' if clear else 'aligned', checked, protected))
    return changed, checked
