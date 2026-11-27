"""Repair isolated model defects without invoking the export conversion pipeline."""

from array import array
import math
import re
from unicodedata import normalize

import bpy

from . import common as Common
from .axis_joint_names import canonical_axis_joint


_SIDES = ('Left', 'Right')
_ARM = ('arm', 'elbow', 'wrist')
_LEG = ('leg', 'knee', 'ankle')
_DIGITS = {
    'thumb': ('Thumb', 0), 'index': ('IndexFinger', 1), 'middle': ('MiddleFinger', 1),
    'ring': ('RingFinger', 1), 'pinky': ('LittleFinger', 1),
}
_CHAINS = (('Hips', 'Spine', 'Head'),) + tuple(
    (root, *(f'{side} {joint}' for joint in joints))
    for side in _SIDES for root, joints in (('Spine', _ARM), ('Hips', _LEG))
)
_UE_TORSO = {
    'pelvis': 'Hips', 'spine_01': 'Spine', 'spine_02': 'Chest',
    'spine_03': 'Upper Chest', 'neck_01': 'Neck',
}
_UE_LIMB = {
    'clavicle': 'shoulder', 'upperarm': 'arm', 'lowerarm': 'elbow', 'hand': 'wrist',
    'thigh': 'leg', 'calf': 'knee', 'foot': 'ankle', 'ball': 'toe',
}
_UE_DIGIT = re.compile(r'(thumb|index|middle|ring|pinky)_0([123])_([lr])')
_STANDARD_ROLES = {
    *(_UE_TORSO.values()), 'Head',
    *(f'{side} {role}' for side in _SIDES for role in _UE_LIMB.values()),
    *(f'{stem}{number}_{side}' for stem, start in _DIGITS.values()
      for number in range(start, start + 3) for side in ('L', 'R')),
}
_CASEFOLD_ROLES = {role.casefold(): role for role in _STANDARD_ROLES}


def _named_role(name):
    """Recognize only exact aliases because helper bones can have similar names and positions."""
    base = normalize('NFKC', name).rsplit(':', 1)[-1]
    canonical = _CASEFOLD_ROLES.get(base.casefold())
    if canonical:
        return canonical
    label = base.casefold()
    if label in _UE_TORSO:
        return _UE_TORSO[label]
    joint, _, side = label.rpartition('_')
    if joint in _UE_LIMB and side in ('l', 'r'):
        return f'{"Left" if side == "l" else "Right"} {_UE_LIMB[joint]}'
    finger = _UE_DIGIT.fullmatch(label)
    if finger:
        stem, start = _DIGITS[finger[1]]
        return f'{stem}{start + int(finger[2]) - 1}_{finger[3].upper()}'
    return canonical_axis_joint(name)


def _verified_ancestry(roles, chain):
    """Require an existing ordered chain and non-coincident joints instead of constructing one."""
    joints = tuple(roles.get(role) for role in chain)
    return all(parent and child and parent in child.parent_recursive
               and (child.head_local - parent.head_local).length > 1e-7
               for parent, child in zip(joints, joints[1:]))


def _verified_joint_names(armature):
    """Identify an intact humanoid before proposing edits to any of its existing names."""
    matches = {}
    for bone in armature.data.bones:
        role = _named_role(bone.name)
        if role in _STANDARD_ROLES and bone.use_deform:
            matches.setdefault(role, []).append(bone)
    roles = {}
    for role, bones in matches.items():
        exact = next((bone for bone in bones if bone.name == role), None)
        if exact or len(bones) == 1:
            roles[role] = exact or bones[0]
    if not all(_verified_ancestry(roles, chain) for chain in _CHAINS):
        return {}

    accepted = {role for chain in _CHAINS for role in chain}
    torso = ('Spine', 'Chest', 'Upper Chest', 'Neck', 'Head')
    torso = tuple(role for role in torso if role in roles)
    if _verified_ancestry(roles, torso):
        accepted.update(torso)
    for side in _SIDES:
        shoulder, toe = f'{side} shoulder', f'{side} toe'
        if _verified_ancestry(roles, ('Spine', shoulder, f'{side} arm')):
            accepted.add(shoulder)
        if _verified_ancestry(roles, (f'{side} ankle', toe)):
            accepted.add(toe)
        for stem, first in _DIGITS.values():
            chain = tuple(f'{stem}{segment}_{side[0]}' for segment in range(first, first + 3))
            if _verified_ancestry(roles, (f'{side} wrist', *chain)):
                accepted.update(chain)
    return {role: roles[role] for role in sorted(accepted)}


def repair_verified_names(armature, meshes, keep_authored_vrm=False):
    """Rename existing joints and their groups only when no other owner or weight would be affected."""
    from .model_profile import authored_game_naming, vrm_humanoid_assignments, vrm_humanoid_nodes

    if armature.data.library or armature.data.users > 1:
        print('Bone name audit: 0 changed; armature data is shared or linked.')
        return 0
    if keep_authored_vrm and vrm_humanoid_assignments(armature.data):
        print('Bone name audit: 0 changed; native VRM Humanoid names are already mapped.')
        return 0
    game_naming = authored_game_naming(armature.data.bones.keys())
    if game_naming:
        print('Bone name audit: 0 changed; preserved authored %s for Humanoid mapping.' % game_naming)
        return 0
    roles = _verified_joint_names(armature)
    if not roles:
        print('Bone name audit: 0 changed; the source humanoid chain could not be verified.')
        return 0

    unsafe_meshes = tuple(mesh for mesh in meshes if mesh.data.library or mesh.data.users > 1
                          or any(mod.type == 'ARMATURE' and mod.object and mod.object != armature
                                 for mod in mesh.modifiers))
    existing_names = set(armature.data.bones.keys())
    nodes = vrm_humanoid_nodes(armature.data)
    changed = blocked = 0
    for role, bone in roles.items():
        original = bone.name
        if original == role:
            continue
        if (role in existing_names or any(role in mesh.vertex_groups for mesh in meshes)
                or any(original in mesh.vertex_groups for mesh in unsafe_meshes)):
            blocked += 1
            continue
        assigned = [node for node in nodes.values() if node.bone_name == original]
        Common.rename_bone_preserve_weights(bone, role, armature=armature)
        for node in assigned:
            if node.bone_name != bone.name:
                node.bone_name = bone.name
        changed += 1
    print('Bone name audit: %d of %d verified joint(s) renamed; %d blocked by existing names or shared data.'
          % (changed, len(roles), blocked))
    return changed


def repair_invalid_uvs(meshes):
    """Replace only non-finite coordinates and leave all finite values and shared mesh data intact."""
    corrected = 0
    for mesh in meshes:
        if mesh.data.library or mesh.data.users > 1:
            continue
        for layer in mesh.data.uv_layers:
            coordinates = layer.uv
            values = array('f', [0.0]) * (len(coordinates) * 2)
            coordinates.foreach_get('vector', values)
            for index, value in enumerate(values):
                if not math.isfinite(value):
                    coordinates[index // 2].vector[index % 2] = 0.0
                    corrected += 1
    print('UV audit: corrected %d non-finite UV component(s).' % corrected)
    return corrected


def repair_verified_materials(meshes):
    """Use evidenced import repairs without changing shared shaders used by other models."""
    all_materials = {slot.material for mesh in meshes for slot in mesh.material_slots if slot.material}
    seen = {slot.material for obj in bpy.data.objects if obj.type == 'MESH' and obj not in meshes
            for slot in obj.material_slots if slot.material}
    pending = {material for material in all_materials - seen if not material.library}
    corrected = 0
    for mesh in meshes:
        materials = {slot.material for slot in mesh.material_slots if slot.material in pending}
        if materials:
            counts = Common.repair_materials(mesh, materials=materials)
            corrected += sum(value for kind, value in counts.items() if kind != 'mmd_kept')
            pending.difference_update(materials)
    shadows = Common.mark_duplicate_shadow_surfaces(meshes)
    return corrected + Common.suppress_duplicate_shadow_materials(shadows)
