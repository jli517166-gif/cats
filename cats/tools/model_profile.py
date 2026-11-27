"""Resolve one repair profile per rig while preserving explicit user overrides."""

from pathlib import Path

from . import common as Common
from .axis_joint_names import canonical_axis_joint


IMPORT_PROFILE = 'cats_import_profile'
_FORMATS = {
    '.pmx': 'MMD', '.pmd': 'MMD', '.vrm': 'VRM',
    '.fbx': 'FBX_XPS', '.xps': 'FBX_XPS', '.mesh': 'FBX_XPS', '.ascii': 'FBX_XPS',
    '.qc': 'SOURCE', '.qci': 'SOURCE', '.smd': 'SOURCE',
    '.vta': 'SOURCE', '.dmx': 'SOURCE',
}


def imported_profile(file_name):
    """Use the actual importer format so normalized bone names cannot erase provenance."""
    return _FORMATS.get(Path(file_name).suffix.lower())


def vrm_humanoid_nodes(data):
    """Use the add-on's node references for both VRM versions instead of renaming bones."""
    extension = getattr(data, 'vrm_addon_extension', None)
    if extension is None:
        return {}
    if extension.spec_version == '1.0':
        slots = extension.vrm1.humanoid.human_bones
        return {role.value: slot.node for role, slot in slots.human_bone_name_to_human_bone().items()}
    return {slot.bone: slot.node for slot in extension.vrm0.humanoid.human_bones}


def vrm_humanoid_assignments(data):
    """Read existing authored Humanoid roles because native names may be arbitrary."""
    assigned = {role: node.bone_name for role, node in vrm_humanoid_nodes(data).items()
                if role and node.bone_name in data.bones}
    return assigned if 'hips' in assigned and 'head' in assigned and assigned['hips'] != assigned['head'] else {}


def _has_game_rig_names(names):
    """Recognize saved game rigs whose import record or original Biped prefix was removed."""
    main = {'Hips', 'Neck', 'Head', 'Left arm', 'Right arm', 'Left leg', 'Right leg'}
    if not main.issubset({canonical_axis_joint(name) for name in names}):
        return False
    if sum(name.startswith(('Ctr_', 'Skn_')) for name in names) >= 4:
        return True
    return {'LeftUpLeg', 'RightUpLeg', 'LeftHandThumb1', 'RightHandThumb1'}.issubset(names)


def authored_game_naming(names, include_helpers=True):
    """Recognize established FBX naming conventions because external humanoid mapping can rely on them."""
    if sum(Common.biped_bone_name(name) is not None for name in names) >= 8:
        return 'Biped skeleton'
    if include_helpers and _has_game_rig_names(names):
        return 'game humanoid and helper names'
    return None


def resolve_profile(requested, armature, meshes):
    """Match only this rig so a second model cannot activate another format's repair."""
    if requested != 'AUTO':
        return requested, 'explicit selection'
    recorded = armature.get(IMPORT_PROFILE)
    if recorded in _FORMATS.values():
        return recorded, 'imported file format'
    if vrm_humanoid_assignments(armature.data):
        return 'VRM', 'assigned VRM hips and head'
    ancestor = armature.parent
    while ancestor is not None:
        if getattr(ancestor, 'mmd_type', None) == 'ROOT':
            return 'MMD', 'MMD root'
        ancestor = ancestor.parent
    if any(Common.is_mmd_material(slot.material) for mesh in meshes for slot in mesh.material_slots):
        return 'MMD', 'bound MMD materials'
    names = [bone.name for bone in armature.data.bones]
    if any(name.startswith('ValveBiped') for name in names):
        return 'SOURCE', 'ValveBiped bones'
    game_naming = authored_game_naming(names, include_helpers=bool(meshes))
    if game_naming:
        return 'FBX_XPS', game_naming
    return 'GENERIC', 'no format-specific rig metadata'
