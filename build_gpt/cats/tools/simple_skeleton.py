"""Conservative, weight preserving reduction for the Simple Skeleton repair preset.

This is separate from full avatar conversion: it removes IK/FK control bones and
constraints while retaining the main deform rig and selected accessory joints.
"""

import re
from collections import defaultdict
from time import perf_counter

import bpy
from mathutils import Matrix

from . import common as Common
from . import armature_bones as Bones


_ACCESSORY = re.compile(r'hair|skirt|cloth|cape|tail|ribbon|dress|coat|sleeve|shoe|lace|band|'
                        r'髪|スカート|裙|袖|发|服', re.IGNORECASE)
_FACE = re.compile(r'eye|brow|mouth|jaw|tongue|teeth|lip|face|目|口|舌|歯|眉|顔',
                   re.IGNORECASE)
_MMD_MAIN = re.compile(
    r'^(?:全ての親|操作中心|センター\d*|グルーブ\d*|腰|下半身|上半身\d*|首|頭|'
    r'(?:足|ひざ|足首|つま先|肩|腕|ひじ|手首|親指\d*|人指\d*|中指\d*|薬指\d*|小指\d*)\.[LR])$')
_EN_MAIN = re.compile(
    r'^(?:root|hips?|pelvis|spine\d*|chest|upper.?chest|neck|head|'
    r'(?:left|right|[lr][._ ])(?:shoulder|clavicle|arm|upper.?arm|forearm|elbow|'
    r'hand|wrist|leg|thigh|knee|calf|shin|ankle|foot|toe|finger\d*|thumb\d*))$',
    re.IGNORECASE)
_CONTROL = re.compile(
    r'(?<![A-Za-z])(?:[Ii][Kk]|[Ff][Kk])(?![A-Za-z])|(?:IK|FK)(?=[A-Z_])|ＩＫ|ＦＫ')
_IDENTITY = Matrix.Identity(4)


def _is_main(name):
    return (not _CONTROL.search(name)
            and (name in Bones.dont_delete_these_bones or bool(_MMD_MAIN.match(name))
            or bool(_EN_MAIN.match(name)) or name.startswith('Bip001 ')
            or bool(_FACE.search(name))))


def _referenced_bones(armature):
    """Protect posed/animated deform bones, without retaining IK/FK controls."""
    keep = set()
    for pose_bone in armature.pose.bones:
        if _CONTROL.search(pose_bone.name):
            continue
        # A manually posed bone may have no action or constraint. Removing it
        # would change the model immediately in the current scene.
        if any(abs(pose_bone.matrix_basis[row][col] - _IDENTITY[row][col]) > 1e-6
               for row in range(4) for col in range(4)):
            keep.add(pose_bone.name)
    for obj in bpy.data.objects:
        if obj.parent == armature and obj.parent_type == 'BONE' and obj.parent_bone:
            if not _CONTROL.search(obj.parent_bone):
                keep.add(obj.parent_bone)
        for constraint in obj.constraints:
            if getattr(constraint, 'target', None) == armature:
                name = getattr(constraint, 'subtarget', '')
                if name and not _CONTROL.search(name):
                    keep.add(name)
    for action in bpy.data.actions:
        for fcurve in getattr(action, 'fcurves', ()):
            match = re.search(r'pose\.bones\["([^\"]+)"\]', fcurve.data_path)
            if match and not _CONTROL.search(match.group(1)):
                keep.add(match.group(1))
    for data in (armature, armature.data):
        animation = data.animation_data
        if animation:
            for driver in animation.drivers:
                for variable in driver.driver.variables:
                    for target in variable.targets:
                        if target.bone_target and not _CONTROL.search(target.bone_target):
                            keep.add(target.bone_target)
    return keep


def _accessory_sequence_index(name):
    # Use the imported name rather than hierarchy depth. Reparenting changes the
    # latter, which would make a second Fix Model run remove another half.
    numbers = re.findall(r'\d+', name)
    if not numbers:
        return None
    if 'スカート' in name or 'skirt' in name.casefold():
        return int(numbers[0])
    return int(numbers[-1])


def _merge_target(bone, keep, armature):
    # The structural parent is correct for clothing and hair chains.
    parent = bone.parent
    while parent and parent.name not in keep:
        parent = parent.parent
    if parent is None:
        parent = next((candidate for candidate in armature.data.bones
                       if candidate.name in keep and candidate.parent is None), None)
        if parent is None:
            parent = next((candidate for candidate in armature.data.bones
                           if candidate.name in keep), None)
        if parent is None:
            return None
    if _ACCESSORY.search(bone.name):
        return parent.name

    # MMD D/twist twins often run parallel to the primary limb and are parented
    # to the pelvis. Prefer their same-joint counterpart over that distant parent.
    stem = bone.name
    for _ in range(3):
        shortened = re.sub(r'(?:D\d*|補助\d*|\d+|\+)(\.[LR])$', r'\1', stem,
                           flags=re.IGNORECASE)
        if shortened == stem:
            break
        stem = shortened
        if stem in keep:
            return stem
    toe = re.sub(r'足先EX(\.[LR])$', r'つま先\1', bone.name)
    if toe != bone.name and toe in keep:
        return toe
    return parent.name


def _merge_mesh_weights(mesh, targets):
    """Scan vertices once, irrespective of how many helper groups are removed."""
    groups = {group.name: group for group in mesh.vertex_groups}
    source_to_target = {}
    source_names = []
    destination_groups = {}
    for source_name, target_name in targets.items():
        source = groups.get(source_name)
        if source is None:
            continue
        destination = groups.get(target_name)
        if destination is None:
            destination = mesh.vertex_groups.new(name=target_name)
            groups[target_name] = destination
        source_to_target[source.index] = destination.index
        destination_groups[destination.index] = destination
        source_names.append(source_name)
    if not source_names:
        return 0

    destination_indices = set(destination_groups)
    updates = defaultdict(list)
    for vertex in mesh.data.vertices:
        additions = defaultdict(float)
        existing = {}
        for assignment in vertex.groups:
            target_index = source_to_target.get(assignment.group)
            if target_index is not None:
                additions[target_index] += assignment.weight
            elif assignment.group in destination_indices:
                existing[assignment.group] = assignment.weight
        for target_index, amount in additions.items():
            updates[target_index].append(
                (vertex.index, min(1.0, existing.get(target_index, 0.0) + amount)))

    for target_index, assignments in updates.items():
        group = destination_groups[target_index]
        full_weight = [index for index, weight in assignments if weight == 1.0]
        if full_weight:
            group.add(full_weight, 1.0, 'REPLACE')
        for index, weight in assignments:
            if 0.0 < weight < 1.0:
                group.add([index], weight, 'REPLACE')
    for name in source_names:
        mesh.vertex_groups.remove(mesh.vertex_groups[name])
    mesh.data.update()
    return len(source_names)


def simplify_skeleton(armature):
    """Merge dispensable helpers, return (removed bone count, merged group count).

    Names and hierarchy are planned before editing. All source weights are moved
    to a surviving bone before any bone is deleted; surviving child rest positions
    are unchanged by Blender's edit-bone reparenting.
    """
    if armature is None or armature.type != 'ARMATURE':
        return 0, 0
    started = perf_counter()
    if armature.mode != 'OBJECT':
        Common.set_active(armature)
        Common.switch('OBJECT')
    # Simple Skeleton is an export/deformation rig, not an IK/FK control rig.
    # Remove every pose constraint before its target or owner bone is deleted.
    removed_constraints = 0
    for pose_bone in armature.pose.bones:
        for constraint in tuple(pose_bone.constraints):
            pose_bone.constraints.remove(constraint)
            removed_constraints += 1
    bones = tuple(armature.data.bones)
    keep = _referenced_bones(armature)
    keep.update(bone.name for bone in bones
                if not _CONTROL.search(bone.name)
                and (bone.parent is None or _is_main(bone.name)))
    # A garment/hair root, branch and alternating joints remain adjustable. Leaf
    # helpers and intermediate joints are fused into the closest kept ancestor.
    for bone in bones:
        if (_CONTROL.search(bone.name) or not _ACCESSORY.search(bone.name)
                or bone.name.endswith('+')):
            continue
        index = _accessory_sequence_index(bone.name)
        if (not bone.parent or not _ACCESSORY.search(bone.parent.name)
                or len([child for child in bone.children
                        if _ACCESSORY.search(child.name) and not child.name.endswith('+')]) > 1
                or index is None or index % 2 == 0):
            keep.add(bone.name)
    targets = {bone.name: _merge_target(bone, keep, armature)
               for bone in bones if bone.name not in keep}
    targets = {name: target for name, target in targets.items() if target}
    if not targets:
        return 0, 0

    meshes = Common.get_meshes_objects(armature_name=armature.name, check=False)
    manager = bpy.context.window_manager
    manager.progress_begin(0, len(meshes) + 1)
    merged = 0
    try:
        for index, mesh in enumerate(meshes):
            merged += _merge_mesh_weights(mesh, targets)
            manager.progress_update(index + 1)
    finally:
        manager.progress_end()

    # Bone-parented accessories and object constraints must point at the
    # replacement bone before Blender removes their original parent.
    for obj in bpy.data.objects:
        if obj.parent == armature and obj.parent_type == 'BONE' and obj.parent_bone in targets:
            transform = obj.matrix_world.copy()
            obj.parent_bone = targets[obj.parent_bone]
            obj.matrix_world = transform
        for constraint in obj.constraints:
            if getattr(constraint, 'target', None) == armature:
                subtarget = getattr(constraint, 'subtarget', '')
                if subtarget in targets:
                    constraint.subtarget = targets[subtarget]

    Common.unselect_all()
    Common.set_active(armature)
    Common.switch('EDIT')
    edit_bones = armature.data.edit_bones
    # Work from leaves upwards so every child is attached to a surviving bone.
    for name, target in targets.items():
        bone = edit_bones.get(name)
        destination = edit_bones.get(target)
        if bone is None or destination is None:
            continue
        ancestor = destination
        while ancestor:
            if ancestor == bone:
                destination.use_connect = False
                destination.parent = None
                break
            ancestor = ancestor.parent
        for child in tuple(bone.children):
            if child == destination:
                continue
            child.use_connect = False
            child.parent = destination
        edit_bones.remove(bone)
    Common.switch('OBJECT')
    for name in set(targets.values()):
        bone = armature.data.bones.get(name)
        if bone:
            bone.use_deform = True
    print('Simple skeleton: %d bones, %d groups, %d constraints, %.3fs' %
          (len(targets), merged, removed_constraints, perf_counter() - started))
    return len(targets), merged
