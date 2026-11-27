"""Normalize well-known native humanoid bones on an isolated FBX export copy."""

from contextlib import contextmanager
import json
from math import cos, radians
from pathlib import Path
from unicodedata import normalize

import bpy
from mathutils import Matrix, Vector

from . import common as Common
from .axis_joint_names import canonical_axis_joint
from .bone_axis_repair import external_axis_references, has_authored_pose
from .model_profile import resolve_profile, vrm_humanoid_assignments


def _use_weighted_legs(mapped, by_name, meshes):
    """Map MMD's actual deform legs when the overlapping native IK limbs have no skin weights."""
    used = set()
    for mesh in meshes:
        used.update(Common.get_used_vertex_group_names(mesh))
    for side in ('Left', 'Right'):
        slots = [side + part for part in ('UpperLeg', 'LowerLeg', 'Foot')]
        reference = [mapped[slot] for slot in slots]
        deform = [by_name.get(f'{part}D.{side[0]}') for part in ('足', 'ひざ', '足首')]
        if any(bone is None or bone.name not in used for bone in deform):
            continue
        if any(bone.name in used for bone in reference):
            continue
        thigh, knee, foot = deform
        if knee.parent != thigh or foot.parent != knee or mapped['Hips'] not in thigh.parent_recursive:
            continue
        mapped.update(zip(slots, deform))


def _mapped_mmd_names(rig, meshes):
    """Resolve anatomical names and reject duplicates instead of choosing a nearby helper."""
    by_name = {}
    for bone in rig.data.bones:
        key = normalize('NFKC', bone.name)
        by_name[key] = None if key in by_name else bone
    choices = {
        'Hips': ('Hips', '腰', '下半身'),
        'Spine': ('Spine', '上半身'),
        'Chest': ('Chest', '上半身2'),
        'Neck': ('Neck', '首'), 'Head': ('Head', '頭'),
    }
    limbs = (
        ('Shoulder', 'shoulder', '肩'), ('UpperArm', 'arm', '腕'),
        ('LowerArm', 'elbow', 'ひじ'), ('Hand', 'wrist', '手首'),
        ('UpperLeg', 'leg', '足'), ('LowerLeg', 'knee', 'ひざ'), ('Foot', 'ankle', '足首'),
    )
    for side in ('Left', 'Right'):
        choices.update({side + target: (side + target, f'{side} {standard}', f'{native}.{side[0]}')
                        for target, standard, native in limbs})
    mapped = {target: next((by_name[name] for name in sources if by_name.get(name) is not None), None)
              for target, sources in choices.items()}
    if any(bone is None for bone in mapped.values()) or len(set(mapped.values())) != len(mapped):
        return {}
    _use_weighted_legs(mapped, by_name, meshes)
    hips = mapped['Hips']
    if any(hips not in bone.parent_recursive for bone in mapped.values() if bone != hips):
        return {}

    for side in ('Left', 'Right'):
        short = side[0]
        for finger, aliases in (('Thumb', ('親指',)), ('Index', ('人指', '人差指')),
                                ('Middle', ('中指',)), ('Ring', ('薬指',)), ('Little', ('小指',))):
            anchor = mapped[side + 'Hand']
            first = 0 if finger == 'Thumb' else 1
            stem = finger if finger == 'Thumb' else finger + 'Finger'
            for segment in range(first, first + 3):
                target = f'{stem}{segment}_{short}'
                aliases_for_segment = (target, *(f'{alias}{segment}.{short}' for alias in aliases))
                bone = next((by_name[name] for name in aliases_for_segment if by_name.get(name) is not None), None)
                if bone is None or anchor not in bone.parent_recursive:
                    break
                mapped[target] = bone
                anchor = bone
    return {bone.name: target for target, bone in mapped.items()}


def _remap_export_objects(scene, objects, plans):
    """Keep hierarchy and skin bindings on the copies so original controls never get renamed."""
    clones = {}
    isolated = set(plans)
    for _, meshes, _, _, _ in plans.values():
        isolated.update(meshes)
    for obj in objects:
        clone = obj.copy()
        clones[obj] = clone
        if obj in isolated:
            clone.data = obj.data.copy()
        scene.collection.objects.link(clone)
    for obj, clone in clones.items():
        clone.parent = clones.get(obj.parent)
        if obj.parent is not None and clone.parent is None:
            clone.matrix_world = obj.matrix_world
        for modifier in clone.modifiers:
            if modifier.type == 'ARMATURE' and modifier.object in clones:
                modifier.object = clones[modifier.object]
        for constraint in clone.constraints:
            if getattr(constraint, 'target', None) in clones:
                constraint.target = clones[constraint.target]
        if clone.type == 'ARMATURE':
            for bone in clone.pose.bones:
                for constraint in bone.constraints:
                    if getattr(constraint, 'target', None) in clones:
                        constraint.target = clones[constraint.target]
    return clones


def _rename_export_bones(rig, meshes, names):
    """Rename only the matching skin groups and rig bones on copies."""
    names = {old: new for old, new in names.items() if old != new}
    for old, new in names.items():
        if new in rig.data.bones or any(mesh.vertex_groups.get(new) for mesh in meshes
                                        if mesh.vertex_groups.get(old)):
            raise ValueError('Humanoid export name collision: %s' % new)
    for old, new in names.items():
        for mesh in meshes:
            group = mesh.vertex_groups.get(old)
            if group is not None:
                group.name = new
        rig.data.bones[old].name = new
        if rig.data.bones.get(new) is None:
            raise ValueError('Humanoid export could not name %s' % new)
    print('Named %d Humanoid bone(s) in the FBX export copy.' % len(names))


def _connect_humanoid_chains(rig, view_layer):
    """Give Unity direct humanoid chains without translating any rest pivot or deleting helpers."""
    pairs = [('Spine', 'Hips'), ('Chest', 'Spine'), ('Neck', 'Chest'), ('Head', 'Neck')]
    for side in ('Left', 'Right'):
        pairs.extend((side + child, side + parent) for child, parent in
                     (('UpperArm', 'Shoulder'), ('LowerArm', 'UpperArm'), ('Hand', 'LowerArm'),
                      ('LowerLeg', 'UpperLeg'), ('Foot', 'LowerLeg')))
        pairs.extend(((side + 'Shoulder', 'Chest'), (side + 'UpperLeg', 'Hips')))
    changed = 0
    view_layer.objects.active = rig
    rig.select_set(True, view_layer=view_layer)
    with bpy.context.temp_override(object=rig, active_object=rig):
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            bones = rig.data.edit_bones
            for child_name, parent_name in pairs:
                child, parent = bones[child_name], bones[parent_name]
                if child.parent != parent:
                    child.use_connect = False
                    child.parent = parent
                    changed += 1
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')
    rig.data.pose_position = 'REST'
    print('Re-attached %d Humanoid joint(s) in the FBX export copy.' % changed)


def _humanoid_roles(rig, wanted):
    """Reject an ambiguous alias so a nearby helper cannot take over a Humanoid slot."""
    matches = {}
    duplicates = set()
    for bone in rig.data.bones:
        role = canonical_axis_joint(bone.name)
        if role not in wanted:
            continue
        if role in matches:
            duplicates.add(role)
        matches[role] = bone
    return {role: bone for role, bone in matches.items() if role not in duplicates}


def _pelvis_to_align(rig):
    """Match bilateral game rigs without changing a posed, animated or externally driven pelvis."""
    roles = _humanoid_roles(rig, {'Hips', 'Spine', 'Left leg', 'Right leg', 'Left knee', 'Right knee'})
    if len(roles) != 6:
        return None
    hips = roles['Hips']
    spine, left, right = (roles[role] for role in ('Spine', 'Left leg', 'Right leg'))
    if (any(bone.parent != hips for bone in (spine, left, right))
            or roles['Left knee'].parent != left or roles['Right knee'].parent != right):
        return None
    world = rig.matrix_world.to_3x3()
    if abs(world.determinant()) < 1e-12:
        return None
    up = Vector((0, 0, 1))
    directions = [world @ (bone.tail_local - bone.head_local) for bone in (hips, left, right)]
    if any(direction.length_squared < 1e-10 for direction in directions):
        return None
    hip_dot, left_dot, right_dot = (direction.normalized().dot(up) for direction in directions)
    if not cos(radians(30)) <= hip_dot < cos(radians(5)) or max(left_dot, right_dot) > -cos(radians(12)):
        return None
    if has_authored_pose(rig) or hips.name in external_axis_references(rig):
        return None
    return hips.name


def _align_export_pelvis(rig, view_layer, name):
    """Make an upright pelvis frame for SDK full-body IK without moving any joint pivot."""
    view_layer.objects.active = rig
    rig.select_set(True, view_layer=view_layer)
    with bpy.context.temp_override(object=rig, active_object=rig):
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            bone = rig.data.edit_bones[name]
            up = rig.matrix_world.to_3x3().inverted() @ Vector((0, 0, 1))
            tail = bone.head + up.normalized() * bone.length
            roll_axis = bone.z_axis.copy()
            for child in bone.children:
                if child.use_connect and (child.head - tail).length_squared > 1e-10:
                    child.use_connect = False
            bone.tail = tail
            bone.align_roll(roll_axis)
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')
    print('Aligned 1 pelvis frame in the Unity export copy.')


def _vrm_clavicle_plan(rig):
    """Recognize a single helper between the authored shoulder and the SDK chest."""
    assigned = vrm_humanoid_assignments(rig.data)
    spine = rig.data.bones.get(assigned.get('spine', ''))
    chest = rig.data.bones.get(assigned.get('chest', ''))
    upper = rig.data.bones.get(assigned.get('upperChest', '')) or chest
    neck = rig.data.bones.get(assigned.get('neck', ''))
    shoulders = [rig.data.bones.get(assigned.get(role, '')) for role in ('leftShoulder', 'rightShoulder')]
    if (not all((spine, chest, upper, neck, *shoulders)) or chest.parent != spine
            or (upper != chest and upper.parent != chest) or neck.parent != upper):
        return {}
    assigned_names = set(assigned.values())
    pairs = {}
    for shoulder in shoulders:
        parent = shoulder.parent
        if parent != upper:
            if not parent or parent.parent != upper or parent.name in assigned_names:
                return {}
            pairs[shoulder.name] = upper.name
    return pairs


def _vrm_limb_plan(rig):
    """Bridge a single unassigned helper so Unity evaluates the authored elbow and wrist."""
    assigned = vrm_humanoid_assignments(rig.data)
    bones = rig.data.bones
    reserved = set(assigned.values())
    pairs = {}
    for side in ('left', 'right'):
        for parent_role, child_role in (('UpperArm', 'LowerArm'), ('LowerArm', 'Hand')):
            parent = bones.get(assigned.get(side + parent_role, ''))
            child = bones.get(assigned.get(side + child_role, ''))
            if not (parent and child and child.parent):
                continue
            bridge = child.parent
            if (bridge.parent == parent and bridge.name not in reserved
                    and tuple(bone.name for bone in bridge.children) == (child.name,)):
                pairs[child.name] = parent.name
    return pairs


def _reparent_export_joints(rig, view_layer, pairs):
    """Satisfy Unity's direct-parent rule while keeping Blender's controller chain untouched."""
    view_layer.objects.active = rig
    rig.select_set(True, view_layer=view_layer)
    with bpy.context.temp_override(object=rig, active_object=rig):
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            bones = rig.data.edit_bones
            for child, parent in pairs.items():
                bones[child].use_connect = False
                bones[child].parent = bones[parent]
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')
    rig.data.pose_position = 'REST'
    print('Re-attached %d authored VRM joint(s) in the Unity export copy.' % len(pairs))


def _frame_with_y(bone, axis):
    """Keep the existing roll reference when computing a replacement longitudinal axis."""
    rest = bone.matrix_local.to_3x3()
    z_axis = rest.col[2].copy()
    if abs(axis.dot(z_axis)) > 0.999:
        z_axis = rest.col[0].cross(axis)
    x_axis = axis.cross(z_axis).normalized()
    return Matrix((x_axis, axis, x_axis.cross(axis))).transposed()


def _vrchat_leg_frames(rig, assigned, *, allow_anatomical_alignment=False):
    """Align static export frames to verified hips and knees within the source geometry."""
    roles = ('hips', 'spine', 'leftUpperLeg', 'rightUpperLeg', 'leftLowerLeg', 'rightLowerLeg')
    hips, spine, left, right, left_knee, right_knee = (rig.data.bones.get(assigned.get(role, '')) for role in roles)
    if not all((hips, spine, left, right, left_knee, right_knee)):
        return {}
    # Some VRM files assign the slot to a global control above an explicitly
    # named pelvis. Unity uses the latter when it directly holds the spine.
    pelvis = spine.parent
    if pelvis and canonical_axis_joint(pelvis.name) == 'Hips' and hips in pelvis.parent_recursive:
        hips = pelvis
    if (len({hips, spine, left, right, left_knee, right_knee}) != len(roles) or spine.parent != hips
            or hips not in left.parent_recursive or hips not in right.parent_recursive
            or left_knee.parent != left or right_knee.parent != right):
        return {}
    world = rig.matrix_world
    scale = world.to_scale()
    if min(scale) < 1e-6 or max(scale) > min(scale) * 1.001 or world.to_3x3().determinant() <= 0:
        return {}
    armature_up = world.to_quaternion().inverted() @ Vector((0, 0, 1))
    spine_rise = (spine.head_local - hips.head_local).dot(armature_up)
    if spine_rise <= 1e-5:
        # A pelvis pivot can sit slightly above the first spine pivot.
        # A directly connected chest corroborates the upward torso in that case.
        chest = rig.data.bones.get(assigned.get('chest', ''))
        if (not allow_anatomical_alignment or chest is None or chest.parent != spine
                or (chest.head_local - hips.head_local).dot(armature_up) <= max(1e-5, -spine_rise)):
            return {}
    shafts = [knee.head_local - thigh.head_local for thigh, knee in ((left, left_knee), (right, right_knee))]
    geometry_limit = -cos(radians(12))
    if any(axis.length_squared < 1e-10 or axis.normalized().dot(armature_up) > geometry_limit
           for axis in shafts):
        return {}

    legs = (left, right)
    frames = [bone.matrix_local.to_3x3().normalized() for bone in (hips, *legs)]
    target_cos = cos(radians(175))
    source_up = frames[0].transposed() @ armature_up
    source_alignment = [armature_up.dot(frame @ source_up) for frame in frames[1:]]
    if max(source_alignment) <= target_cos:
        return {}
    corrected = {hips.name: armature_up}
    pelvis_frame = _frame_with_y(hips, armature_up)
    corrected_up = pelvis_frame.transposed() @ armature_up
    for thigh, shaft, frame, original_alignment in zip(legs, shafts, frames[1:], source_alignment):
        axis = shaft.normalized()
        if frame.col[1].dot(axis) < cos(radians(30)):
            frame = _frame_with_y(thigh, axis)
            corrected[thigh.name] = axis
        corrected_alignment = armature_up.dot(frame @ corrected_up)
        # The dedicated VRChat path can fix a reversed source frame even
        # when the anatomical knee direction is just outside the SDK target.
        if corrected_alignment > target_cos and (
                not allow_anatomical_alignment or corrected_alignment > geometry_limit
                or corrected_alignment >= original_alignment):
            return {}
    animated_attachments = sum(obj.parent_type == 'BONE' and obj.parent_bone in corrected
                               and bool(obj.animation_data or obj.constraints) for obj in rig.children)
    if animated_attachments:
        print('Skipped SDK axis edits for %d animated or constrained attachment(s).' % animated_attachments)
        return {}
    return corrected


def _apply_export_leg_frames(rig, view_layer, directions):
    """Keep joint heads and rigid attachment transforms fixed while changing the bone frames."""
    rig.data.pose_position = 'REST'
    view_layer.update()
    attachments = {obj: obj.matrix_world.copy() for obj in rig.children
                   if obj.parent_type == 'BONE' and obj.parent_bone in directions}
    view_layer.objects.active = rig
    rig.select_set(True, view_layer=view_layer)
    with bpy.context.temp_override(object=rig, active_object=rig):
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            bones = rig.data.edit_bones
            for name, direction in directions.items():
                bone = bones[name]
                tail = bone.head + direction * bone.length
                roll_axis = bone.z_axis.copy()
                if abs(direction.dot(roll_axis)) > 0.999:
                    roll_axis = bone.x_axis.cross(direction)
                for child in bone.children:
                    if child.use_connect and (child.head - tail).length_squared > 1e-10:
                        child.use_connect = False
                bone.tail = tail
                bone.align_roll(roll_axis)
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')
    if attachments:
        view_layer.update()
        for obj, matrix_world in attachments.items():
            obj.matrix_world = matrix_world
        view_layer.update()
        for obj, matrix_world in attachments.items():
            error = max(abs(obj.matrix_world[row][col] - matrix_world[row][col])
                        for row in range(4) for col in range(4))
            if error > 1e-5:
                raise RuntimeError('Unity export could not preserve attachment transform: %s' % obj.name)
        print('Preserved the world transforms of %d rigid bone attachment(s).' % len(attachments))
    print('Aligned %d SDK hip or thigh frame(s) in the Unity export copy.' % len(directions))


def write_chest_mapping(filepath, objects):
    """Record a corroborated chest so Unity can fill its optional Humanoid slot if omitted."""
    rigs = [obj for obj in objects if obj.type == 'ARMATURE']
    mapping = {}
    if len(rigs) == 1:
        rig = rigs[0]
        roles = _humanoid_roles(rig, {'Spine', 'Chest', 'Upper Chest', 'Neck', 'Left shoulder', 'Right shoulder'})
        authored = vrm_humanoid_assignments(rig.data)
        for standard, slot in (('Spine', 'spine'), ('Chest', 'chest'), ('Upper Chest', 'upperChest'),
                               ('Neck', 'neck'), ('Left shoulder', 'leftShoulder'), ('Right shoulder', 'rightShoulder')):
            if standard not in roles and slot in authored:
                roles[standard] = rig.data.bones[authored[slot]]
        spine, chest = roles.get('Spine'), roles.get('Chest')
        upper = roles.get('Upper Chest', chest)
        attachments = [roles.get(role) for role in ('Neck', 'Left shoulder', 'Right shoulder')]
        if (spine and chest and chest.parent == spine and (upper == chest or upper.parent == chest)
                and all(bone and bone.parent == upper for bone in attachments)):
            mapping = {'version': 1, 'chest': chest.name}
    # Write an empty slot on an unsuccessful match to supersede metadata from an older export.
    path = Path(filepath).with_suffix('.cats-humanoid.json')
    path.write_text(json.dumps(mapping, ensure_ascii=True) + '\n', encoding='utf-8')
    print('Recorded %d corroborated Unity chest mapping(s).' % bool(mapping))


@contextmanager
def export_scene(context, objects, enabled, *, dedicated_vrchat=False):
    """Limit normalization to rest-skeleton exports and dispose of temporary Blender data."""
    objects = tuple(objects)
    plans = {}
    if enabled:
        for rig in (obj for obj in objects if obj.type == 'ARMATURE'):
            meshes = tuple(obj for obj in objects if obj.type == 'MESH' and
                           (obj.parent == rig or any(mod.type == 'ARMATURE' and mod.object == rig for mod in obj.modifiers)))
            profile = resolve_profile('AUTO', rig, meshes)[0]
            names = _mapped_mmd_names(rig, meshes) if profile == 'MMD' else {}
            pelvis = _pelvis_to_align(rig) if profile == 'FBX_XPS' and meshes else None
            joints = {}
            leg_frames = {}
            if profile == 'VRM':
                joints = _vrm_clavicle_plan(rig) | _vrm_limb_plan(rig)
                leg_frames = _vrchat_leg_frames(rig, vrm_humanoid_assignments(rig.data))
            if names or pelvis or joints or leg_frames:
                plans[rig] = (names, meshes, pelvis, joints, leg_frames)
    if not plans:
        if enabled:
            print('Prepared 0 Humanoid rig copies for Unity export.')
        yield objects, False
        return

    scene = bpy.data.scenes.new('CATS Humanoid Export')
    source = context.scene
    scene.unit_settings.system = source.unit_settings.system
    scene.unit_settings.scale_length = source.unit_settings.scale_length
    scene.render.fps, scene.render.fps_base = source.render.fps, source.render.fps_base
    try:
        clones = _remap_export_objects(scene, objects, plans)
        view_layer = scene.view_layers[0]
        view_layer.update()
        with context.temp_override(scene=scene, view_layer=view_layer):
            for rig, (names, meshes, pelvis, joints, leg_frames) in plans.items():
                clone = clones[rig]
                if names:
                    _rename_export_bones(clone, tuple(clones[mesh] for mesh in meshes), names)
                    _connect_humanoid_chains(clone, view_layer)
                    leg_frames = _vrchat_leg_frames(
                        clone, {name[0].lower() + name[1:]: name for name in names.values()},
                        allow_anatomical_alignment=dedicated_vrchat)
                if pelvis:
                    _align_export_pelvis(clone, view_layer, pelvis)
                if joints:
                    _reparent_export_joints(clone, view_layer, joints)
                if leg_frames:
                    _apply_export_leg_frames(clone, view_layer, leg_frames)
            scene.frame_set(source.frame_current)
            yield tuple(clones.values()), True
    finally:
        original_data = {obj.data for obj in objects}
        copied_data = {obj.data for obj in scene.objects if obj.data not in original_data}
        for obj in tuple(scene.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.scenes.remove(scene)
        for data in copied_data:
            if data.users == 0:
                bpy.data.batch_remove(ids=(data,))
