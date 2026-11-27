"""Recover anatomical and numbered accessory axes using corroborated rig structure."""

import re
from operator import attrgetter

import bpy
from mathutils import Matrix

from . import common as Common
from .compat import iter_drivers
from .axis_joint_names import canonical_axis_joint

_FINGERS = (('Thumb', 0), ('IndexFinger', 1), ('MiddleFinger', 1),
            ('RingFinger', 1), ('LittleFinger', 1))
_MIN_AXIS = 1e-5
_COS_30 = 0.8660254
_NUMBERED_HELPER = re.compile(r'((?:skn|ctr|adv|aux|ext)[_. -].*?)(\d+)', re.IGNORECASE)
_LIMB_HELPER = re.compile(
    r'(?:skn|ctr|adv|aux)_(?:[a-z\d]+_)*([lr])_(upperarm|forearm|thigh|calf)_(?:twist|adv|shake)\d*',
    re.IGNORECASE)
_LIMB_SEGMENTS = {'upperarm': ('arm', 'elbow'), 'forearm': ('elbow', 'wrist'),
                  'thigh': ('leg', 'knee'), 'calf': ('knee', 'ankle')}


def _named_bones(edit_bones, import_aliases=True):
    """Use authored or Biped names so helpers at the same pivot cannot win by distance."""
    named = {}
    duplicates = set()
    for bone in edit_bones:
        if import_aliases:
            name = canonical_axis_joint(bone.name)
        else:
            name = Common.biped_bone_name(bone.name) or {
                '頭': 'Head', '首': 'Neck', 'UpperChest': 'Upper Chest'}.get(bone.name, bone.name)
        if name in named:
            duplicates.add(name)
        named[name] = bone
    return {name: bone for name, bone in named.items() if name not in duplicates}


def _joint_targets(named, head_of=attrgetter('head')):
    """Use only corroborated parent links and named joints to identify the intended direction."""
    pairs = [('Spine', 'Chest'), ('Chest', 'Upper Chest'),
             ('Chest', 'Neck'), ('Upper Chest', 'Neck'), ('Neck', 'Head')]
    for side in ('Left', 'Right'):
        short = side[0]
        for chain in (('shoulder', 'arm', 'elbow', 'wrist'), ('leg', 'knee', 'ankle', 'toe')):
            pairs.extend((f'{side} {parent}', f'{side} {child}')
                         for parent, child in zip(chain, chain[1:]))
        for finger, first in _FINGERS:
            pairs.extend((f'{finger}{n}_{short}', f'{finger}{n + 1}_{short}') for n in range(first, first + 2))
        wrist = named.get(f'{side} wrist')
        if wrist is not None:
            roots = [named.get(f'{finger}1_{short}') for finger in
                     ('IndexFinger', 'MiddleFinger', 'RingFinger', 'LittleFinger')]
            attached = [head_of(finger).copy() for finger in roots
                        if finger is not None and finger.parent == wrist]
            if len(attached) >= 2:
                palm = sum(attached, head_of(wrist) * 0) / len(attached)
                yield wrist, palm, True
    for parent_name, child_name in pairs:
        parent, child = named.get(parent_name), named.get(child_name)
        if parent is not None and child is not None and child.parent == parent:
            yield parent, head_of(child).copy(), False


def _aim_tail(bone, tail, export_marker=None):
    """Keep the local roll reference and avoid moving any connected descendant head."""
    blocked = [child for child in bone.children if child.use_connect and (child.head - tail).length > 1e-5]
    if any(child != export_marker for child in blocked):
        return False
    if blocked:
        export_marker.use_connect = False
    axis = (tail - bone.head).normalized()
    up = bone.z_axis.copy()
    if abs(up.dot(axis)) > 0.999:
        up = bone.x_axis.cross(axis)
    bone.tail = tail
    bone.align_roll(up)
    return True


def _head_alignment(named):
    """Use the neck-to-head direction to recover a collapsed or sideways terminal head bone."""
    head, neck = named.get('Head'), named.get('Neck')
    if head is None or neck is None or head.parent != neck:
        return None
    axis = head.head - neck.head
    if axis.length < 1e-5:
        return None
    direction = head.tail - head.head
    collapsed = direction.length < axis.length * 0.2
    axis_unit = axis.normalized()
    if not collapsed and direction.normalized().dot(axis_unit) >= 0.5:
        return None
    return head, head.head + (axis if collapsed else axis_unit * direction.length)


def _finger_tip_alignments(named, export_markers):
    """Continue a confirmed finger chain when an imported terminal axis is nearly perpendicular."""
    for side in ('L', 'R'):
        for finger, first in _FINGERS:
            middle = named.get(f'{finger}{first + 1}_{side}')
            tip = named.get(f'{finger}{first + 2}_{side}')
            if middle is None or tip is None or tip.parent != middle:
                continue
            end = next((child for child in tip.children if child.name == tip.name + '_end'), None)
            if tip.children and end is None:
                continue
            reference, direction = tip.head - middle.head, tip.tail - tip.head
            end_direction = end.head - tip.head if end is not None else None
            use_end = end_direction is not None and end_direction.length >= 1e-5
            marker = None
            if use_end and end.name in export_markers and reference.length >= 1e-5 \
                    and reference.normalized().dot(end_direction.normalized()) < 0.5:
                # Some exporters fabricate the end joint along the old local X/Y axis.
                # It supplies no anatomical direction when it disagrees with the finger and
                # has neither skin weights nor attachments.
                use_end = False
                marker = end
            if use_end:
                reference = end_direction
            if min(reference.length, direction.length) < 1e-5:
                continue
            axis = reference.normalized()
            if direction.normalized().dot(axis) < 0.5:
                yield tip, end.head.copy() if use_end else tip.head + axis * direction.length, marker


def _fbx_end_directions(named):
    """Use the torso and foot plane because a generic root or toe tail can point vertically."""
    hips, spine, neck = (named.get(role) for role in ('Hips', 'Spine', 'Neck'))
    if hips is None or neck is None:
        return
    up = neck.head - hips.head
    if up.length < _MIN_AXIS:
        return
    up.normalize()
    if spine is not None and spine.parent == hips:
        yield hips, spine.head - hips.head
    feet = []
    for side in ('Left', 'Right'):
        ankle, toe = (named.get(f'{side} {part}') for part in ('ankle', 'toe'))
        if ankle is None or toe is None or toe.parent != ankle:
            continue
        step = toe.head - ankle.head
        forward = step - up * step.dot(up)
        if forward.length >= max(_MIN_AXIS, step.length * 0.2):
            feet.append((toe, forward))
    if len(feet) == 2 and feet[0][1].normalized().dot(feet[1][1].normalized()) >= _COS_30:
        yield from feet


def _numbered_directions(edit_bones, weighted, head_of=attrgetter('head')):
    """Prefer the same numbered series over unrelated branches at a hair or cloth joint."""
    series = {}
    for bone in edit_bones:
        match = _NUMBERED_HELPER.fullmatch(bone.name)
        if match is not None and bone.use_deform and bone.name in weighted:
            series[bone.name] = (match[1].casefold(), int(match[2]))

    for name, (family, index) in series.items():
        bone = edit_bones[name]
        next_members = [(series[child.name][1], child) for child in bone.children
                        if child.name in series and series[child.name][0] == family
                        and series[child.name][1] > index]
        if next_members:
            next_members.sort(key=lambda item: item[0])
            first = next_members[0][0]
            if len(next_members) == 1 or (first == index + 1 and next_members[1][0] != first):
                yield bone, head_of(next_members[0][1]) - head_of(bone), False
        elif bone.parent is not None and bone.parent.name in series:
            parent_family, parent_index = series[bone.parent.name]
            if parent_family == family and parent_index < index:
                # The last joint keeps the tangent of its own branch even if a pin or
                # ribbon from a different series is parented here.
                yield bone, head_of(bone) - head_of(bone.parent), True


def _limb_helper_directions(edit_bones, named, weighted):
    """Use an explicitly named limb segment, since twist branches are not its continuation."""
    for bone in edit_bones:
        match = _LIMB_HELPER.fullmatch(bone.name)
        if match is None or not bone.use_deform or bone.name not in weighted:
            continue
        side = 'Left' if match[1].lower() == 'l' else 'Right'
        root, end = (named.get(f'{side} {part}') for part in _LIMB_SEGMENTS[match[2].lower()])
        if root is None or end is None or end.parent != root:
            continue
        # Some exporters parent the helper beside the segment because both share a pivot.
        segment = end.head - root.head
        on_joint = (bone.head - root.head).length < segment.length * 0.05
        if bone.parent == root or root in bone.parent_recursive or on_joint:
            yield bone, segment


def _align_imported_axes(edit_bones, named, weighted, protected):
    """Keep new axis rules separate from the humanoid pass and audit each evidence class."""
    numbered = {bone.name: (bone, direction, 0.5 if terminal else _COS_30)
                for bone, direction, terminal in _numbered_directions(edit_bones, weighted)}
    tracks = (
        ('pelvis/toe', [(bone, direction, _COS_30) for bone, direction in _fbx_end_directions(named)]),
        ('numbered accessory', numbered.values()),
        ('limb helper', [(bone, direction, _COS_30)
                        for bone, direction in _limb_helper_directions(edit_bones, named, weighted)
                        if bone.name not in numbered]),
    )
    changed_total = 0
    checked_total = 0
    for label, targets in tracks:
        changed = checked = blocked = 0
        for bone, direction, min_dot in targets:
            old_axis = bone.tail - bone.head
            if min(old_axis.length, direction.length) < _MIN_AXIS:
                continue
            checked += 1
            axis = direction.normalized()
            if old_axis.normalized().dot(axis) >= min_dot:
                continue
            if bone.name not in protected and _aim_tail(bone, bone.head + axis * old_axis.length):
                changed += 1
            else:
                blocked += 1
        print('FBX %s axes: aligned %d/%d, protected or connected %d.' % (label, changed, checked, blocked))
        changed_total += changed
        checked_total += checked
    return changed_total, checked_total


def external_axis_references(armature):
    """Protect Blender attachments and externally referenced bone spaces from rest-axis edits."""
    names = set()
    driver_owners = set()
    for obj in bpy.data.objects:
        driver_owners.update((obj, obj.data, getattr(obj.data, 'shape_keys', None)))
        if obj.parent == armature and obj.parent_type == 'BONE':
            names.add(obj.parent_bone)
        owners = (obj, *obj.pose.bones) if obj.pose is not None else (obj,)
        for owner in owners:
            for constraint in owner.constraints:
                if getattr(constraint, 'target', None) == armature:
                    names.add(getattr(constraint, 'subtarget', ''))
                if getattr(constraint, 'pole_target', None) == armature:
                    names.add(getattr(constraint, 'pole_subtarget', ''))
                if constraint.type == 'ARMATURE':
                    names.update(item.subtarget for item in constraint.targets if item.target == armature)
    for owner in driver_owners:
        for fcurve in iter_drivers(owner):
            names.update(target.bone_target for variable in fcurve.driver.variables
                         for target in variable.targets if target.id == armature and target.bone_target)
    protected = {name for name in names if name in armature.data.bones}
    for name in tuple(protected):
        protected.update(parent.name for parent in armature.data.bones[name].parent_recursive)
    return protected


def humanoid_retarget_rest_bones(armature):
    """Keep coherent imported Humanoid frames because rest vertices alone cannot validate retargeting."""
    named = _named_bones(armature.data.bones)
    hips = named.get('Hips')
    spine = named.get('Spine')
    head = named.get('Head')
    if not hips or not spine or not head or hips not in spine.parent_recursive or spine not in head.parent_recursive:
        return set()

    matrix = armature.matrix_world
    if (matrix @ head.head_local).z <= (matrix @ hips.head_local).z:
        return set()
    for side in ('Left', 'Right'):
        leg, knee, ankle = (named.get(f'{side} {joint}') for joint in ('leg', 'knee', 'ankle'))
        if not leg or not knee or not ankle or hips not in leg.parent_recursive or knee.parent != leg or ankle.parent != knee:
            return set()
        leg_z, knee_z, ankle_z = ((matrix @ bone.head_local).z for bone in (leg, knee, ankle))
        if not leg_z > knee_z > ankle_z:
            return set()

    roles = {'Hips', 'Spine', 'Chest', 'Upper Chest', 'Neck', 'Head'}
    roles.update(f'{side} {joint}' for side in ('Left', 'Right') for joint in
                 ('shoulder', 'arm', 'elbow', 'wrist', 'leg', 'knee', 'ankle', 'toe'))
    roles.update(f'{finger}{index}_{side}' for finger, first in _FINGERS
                 for index in range(first, first + 3) for side in ('L', 'R'))
    return {named[role].name for role in roles if role in named}


def unused_finger_end_markers(armature, weighted, protected):
    """Exclude any end node with skin weights or object references before relaxing its tail connection."""
    candidates = {bone.name for bone in armature.data.bones if not bone.children and bone.parent
                  and bone.name == bone.parent.name + '_end'}
    return candidates - weighted - protected


def align_named_joints(edit_bones, imported_fbx=False, export_markers=(), weighted=(), protected=()):
    """Repair supported rest axes and leave referenced frames and joint heads intact."""
    named = _named_bones(edit_bones, import_aliases=imported_fbx)
    changed = []
    tested = 0
    for bone, point, keep_length in _joint_targets(named):
        old_axis, direction = bone.tail - bone.head, point - bone.head
        if min(old_axis.length, direction.length) < 1e-5:
            continue
        tested += 1
        axis = direction.normalized()
        if bone.name in protected or old_axis.normalized().dot(axis) >= _COS_30:
            continue
        tail = bone.head + axis * old_axis.length if keep_length else point
        if _aim_tail(bone, tail):
            changed.append(bone.name)
    targets = list(_finger_tip_alignments(named, export_markers)) if imported_fbx else []
    head = _head_alignment(named)
    if head is not None:
        targets.append((*head, None))
    detached = 0
    for bone, tail, marker in targets:
        tested += 1
        connected = marker is not None and marker.use_connect
        if bone.name not in protected and _aim_tail(bone, tail, marker):
            changed.append(bone.name)
            detached += int(connected and not marker.use_connect)
    if detached:
        print('Released %d unweighted finger end marker connection(s); parents and pivots retained.' % detached)
    print('Aligned %d of %d verified joint axis(es): %s.' %
          (len(changed), tested, ', '.join(changed) or 'none'))
    extra_changed, extra_tested = _align_imported_axes(edit_bones, named, weighted, protected) if imported_fbx else (0, 0)
    return len(changed) + extra_changed, tested + extra_tested


def has_authored_pose(armature):
    """Changing rest axes invalidates existing local animation and constraint offsets."""
    for datablock in (armature, armature.data):
        animation = datablock.animation_data
        if animation and (animation.action or animation.nla_tracks or animation.drivers):
            return True
    identity = Matrix.Identity(4)
    return any(bone.constraints or any(
        abs(bone.matrix_basis[row][col] - identity[row][col]) > 1e-5
        for row in range(4) for col in range(4)) for bone in armature.pose.bones)
