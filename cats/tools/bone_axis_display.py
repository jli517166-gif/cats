"""Draw Blender-friendly bones without changing the rest frames used by exported avatars."""

import json
from operator import attrgetter

import bpy
from mathutils import Vector

from . import bone_axis_repair, common as Common


_SHAPE_TAG = 'cats_visual_bone_axis'
_SETTINGS_TAG = 'cats_visual_bone_settings'
_VISIBILITY_TAG = 'cats_visual_shape_visibility'
_THRESHOLD = 0.999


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


def _numbered_peer_series(bones):
    """Require consecutive leaf peers on one parent so separate branches cannot masquerade as a ribbon."""
    parents = {bone.parent.name for bone in bones if bone.parent}
    groups = {}
    for bone in bones:
        match = bone_axis_repair._NUMBERED_HELPER.fullmatch(bone.name)
        if match and bone.use_deform and bone.parent and bone.name not in parents:
            key = bone.parent.name, match[1].casefold()
            groups.setdefault(key, []).append((int(match[2]), bone))
    for members in groups.values():
        members.sort(key=lambda item: item[0])
        if len(members) < 3 or any(b[0] != a[0] + 1 for a, b in zip(members, members[1:])):
            continue
        series = [bone for _, bone in members]
        steps = [b.head_local - a.head_local for a, b in zip(series, series[1:])]
        if min(step.length for step in steps) < 1e-5:
            continue
        if max(step.length for step in steps) > min(step.length for step in steps) * 4:
            continue
        if any(step.normalized().dot(steps[0].normalized()) < .95 for step in steps[1:]):
            continue
        yield series, [*steps, steps[-1].copy()]


def _skin_axis_support(armature, directions):
    """Use skin variance to distinguish a longitudinal ribbon from parallel hair roots numbered across its width."""
    # One pass through each mesh avoids scanning every vertex once per helper.
    samples = {name: [] for name in directions}
    inverse = armature.matrix_world.inverted()
    visited = 0
    for mesh in Common.get_meshes_objects(armature_name=armature.name, check=False):
        groups = {group.index: group.name for group in mesh.vertex_groups if group.name in directions}
        if not groups:
            continue
        transform = inverse @ mesh.matrix_world
        for vertex in mesh.data.vertices:
            entries = [(entry, groups[entry.group]) for entry in vertex.groups
                       if entry.group in groups and entry.weight > 1e-5]
            if not entries:
                continue
            point = transform @ vertex.co
            visited += 1
            for entry, name in entries:
                samples[name].append((point, entry.weight))
    supported = {}
    for name, points in samples.items():
        if len(points) < 3:
            continue
        weight = sum(value for _, value in points)
        centre = sum((point * value for point, value in points), Vector()) / weight
        axis = directions[name].normalized()
        total = sum(value * (point - centre).length_squared for point, value in points)
        along = sum(value * (point - centre).dot(axis) ** 2 for point, value in points)
        # A broad or nearly point-like region supplies no reliable display axis.
        if total > weight * directions[name].length_squared * 1e-4 and along >= total * .9:
            supported[name] = centre
    print('Bone display skin support: checked %d weighted vertex sample(s), supported %d/%d peer axis(es).'
          % (visited, len(supported), len(directions)))
    return supported


def _peer_display_targets(armature):
    """Draw a corroborated peer ribbon as a chain without reparenting its independently bound joints."""
    series = list(_numbered_peer_series(armature.data.bones))
    if not series:
        return {}
    directions = {bone.name: step for members, steps in series for bone, step in zip(members, steps)}
    support = _skin_axis_support(armature, directions)
    targets, accepted = {}, 0
    for members, steps in series:
        if any(bone.name not in support for bone in members):
            continue
        centres = [support[bone.name] for bone in members]
        valid = True
        for first, second, step in zip(centres, centres[1:], steps):
            delta = second - first
            if (delta.length < step.length * .25 or delta.length > step.length * 4
                    or delta.normalized().dot(step.normalized()) < .9):
                valid = False
                break
        if valid:
            targets.update((bone.name, step) for bone, step in zip(members, steps))
            accepted += 1
    print('Bone display peer series: accepted %d/%d family(s), %d bone(s); changed 0 parent links.'
          % (accepted, len(series), len(targets)))
    return targets


def _terminal_display_targets(named):
    """Use verified torso and bilateral foot landmarks because head/toe branches lack a single child axis."""
    targets = {}
    hips, spine, neck, head = (named.get(role) for role in ('Hips', 'Spine', 'Neck', 'Head'))
    if hips is not None and spine is not None and spine.parent == hips:
        targets[hips.name] = spine.head_local - hips.head_local
    if head is not None and neck is not None and neck in head.parent_recursive:
        targets[head.name] = head.head_local - neck.head_local
    if hips is None or neck is None:
        return targets
    up = neck.head_local - hips.head_local
    if up.length < 1e-5:
        return targets
    up.normalize()
    feet = []
    for side in ('Left', 'Right'):
        ankle, toe = (named.get('%s %s' % (side, part)) for part in ('ankle', 'toe'))
        if ankle is None or toe is None or ankle not in toe.parent_recursive:
            continue
        step = toe.head_local - ankle.head_local
        forward = step - up * step.dot(up)
        if forward.length >= max(1e-5, step.length * .2):
            feet.append((toe.name, forward))
    if len(feet) == 2 and feet[0][1].normalized().dot(feet[1][1].normalized()) > .8660254:
        targets.update(feet)
    print('Bone display terminal landmarks: verified %d torso/head/toe axis(es).' % len(targets))
    return targets


def _display_targets(bones):
    """Favor named joints and sequential accessories so nearby branches cannot choose an axis."""
    head = attrgetter('head_local')
    named = bone_axis_repair._named_bones(bones)
    targets = {bone.name: point - head(bone)
               for bone, point, _ in bone_axis_repair._joint_targets(named, head)}
    for bone, direction, _ in bone_axis_repair._numbered_directions(bones, bones.keys(), head):
        targets.setdefault(bone.name, direction)
    targets.update(_finger_ends(named))
    targets.update(_terminal_display_targets(named))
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
    if not clear:
        for name, direction in _peer_display_targets(armature).items():
            targets.setdefault(name, direction)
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
        # Importers also assign arbitrary display lengths. An aligned ten-unit
        # bone spanning a one-unit joint must not bypass visual normalization.
        regular_length = direction.length * .5 <= rest.length <= direction.length * 2
        if not ours and rest.normalized().dot(direction.normalized()) >= _THRESHOLD and regular_length:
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
