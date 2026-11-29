"""Configure VRM Humanoid mappings without editing the source rig."""

import bpy

from .axis_joint_names import canonical_axis_joint
from .model_profile import vrm_humanoid_assignments, vrm_humanoid_nodes


def configure_humanoid(armature):
    """Use the native mapper for a blank rig and keep valid authored mappings."""
    extension = armature.data.vrm_addon_extension
    nodes = vrm_humanoid_nodes(armature.data)
    if not any(node.bone_name for node in nodes.values()):
        assign = (bpy.ops.vrm.assign_vrm1_humanoid_human_bones_automatically
                  if extension.spec_version == '1.0' else
                  bpy.ops.vrm.assign_vrm0_humanoid_human_bones_automatically)
        result = assign(armature_object_name=armature.name)
        if result != {'FINISHED'}:
            return result, (0, 0, 0)
    mandatory = fill_missing_required_joints(armature)
    fingers = fill_missing_finger_roots(armature)
    assigned = len(vrm_humanoid_assignments(armature.data))
    return {'FINISHED'}, (assigned, mandatory, fingers)


def humanoid_errors(armature):
    """Use the active VRM specification's validator to report unresolved mappings."""
    refresh_humanoid_candidates(armature)
    extension = armature.data.vrm_addon_extension
    if extension.spec_version == '1.0':
        return extension.vrm1.humanoid.human_bones.error_messages()
    return extension.vrm0.humanoid.error_messages()


def refresh_humanoid_candidates(armature):
    """Refresh native hierarchy candidates after renaming/reparenting; stale names otherwise create false required-bone errors."""
    extension = armature.data.vrm_addon_extension
    humanoid = extension.vrm1.humanoid.human_bones if extension.spec_version == '1.0' else extension.vrm0.humanoid
    type(humanoid).update_all_bone_name_candidates(bpy.context,armature.data.name,force=True)
    count = len(vrm_humanoid_assignments(armature.data))
    print('Refreshed native VRM hierarchy candidates for %d assigned bone(s); changed 0 mapping(s).' % count)
    return count


def fill_missing_required_joints(armature):
    """Recover a removed VRM assignment only when one surviving bone has the exact role."""
    bones = armature.data.bones
    nodes = vrm_humanoid_nodes(armature.data)
    required = {'hips': 'Hips', 'spine': 'Spine', 'head': 'Head'}
    required.update((side.lower() + slot, f'{side} {alias}')
                    for side in ('Left', 'Right')
                    for slot, alias in (('UpperArm', 'arm'), ('LowerArm', 'elbow'), ('Hand', 'wrist'),
                                        ('UpperLeg', 'leg'), ('LowerLeg', 'knee'), ('Foot', 'ankle')))
    missing = {alias: nodes[slot] for slot, alias in required.items()
               if slot in nodes and nodes[slot].bone_name not in bones}
    candidates = {alias: [] for alias in missing}
    reserved = {node.bone_name for node in nodes.values() if node.bone_name in bones}
    for bone in bones:
        alias = canonical_axis_joint(bone.name)
        if alias in candidates and bone.name not in reserved:
            candidates[alias].append(bone)
    filled = 0
    for alias, node in missing.items():
        choices = candidates[alias]
        if len(choices) == 1:
            node.bone_name = choices[0].name
            filled += node.bone_name == choices[0].name
    return filled


def fill_missing_finger_roots(armature):
    """Recover only a named proximal joint confirmed between the mapped hand and intermediate."""
    bones = armature.data.bones
    nodes = vrm_humanoid_nodes(armature.data)
    assigned = {role: bones.get(node.bone_name) for role, node in nodes.items()}
    reserved = {bone for bone in assigned.values() if bone is not None}
    filled = 0
    for side in ('left', 'right'):
        hand = assigned.get(side + 'Hand')
        if hand is None:
            continue
        for finger in ('Index', 'Middle', 'Ring', 'Little'):
            prefix = side + finger
            root = nodes.get(prefix + 'Proximal')
            middle = assigned.get(prefix + 'Intermediate')
            if root is None or root.bone_name or middle is None:
                continue
            candidate = middle.parent
            expected = f'{finger}Finger1_{side[0].upper()}'
            if (candidate is None or candidate.parent != hand or candidate in reserved
                    or canonical_axis_joint(candidate.name) != expected):
                continue
            root.bone_name = candidate.name
            if root.bone_name == candidate.name:
                reserved.add(candidate)
                filled += 1
    return filled
