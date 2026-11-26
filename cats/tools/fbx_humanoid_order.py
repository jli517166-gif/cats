"""Emit each main limb child before its auxiliary siblings for Unity's FBX importer."""

from collections import defaultdict
from contextlib import contextmanager

from .axis_joint_names import canonical_axis_joint
from .model_profile import vrm_humanoid_assignments


_MAIN_CHILD = {
    f'{side} {parent}': f'{side} {child}'
    for side in ('Left', 'Right')
    for parent, child in (('arm', 'elbow'), ('elbow', 'wrist'),
                          ('leg', 'knee'), ('knee', 'ankle'))
}


def _promote_siblings(sequence, identify, primary):
    """Reorder only those entries sharing a validated humanoid parent."""
    result = list(sequence)
    positions = defaultdict(list)
    for index, item in enumerate(result):
        identity = identify(item)
        if identity is not None and identity[0] in primary:
            positions[identity[0]].append((index, identity[1]))
    changed = 0
    for parent, siblings in positions.items():
        first = siblings[0][0]
        preferred = next((index for index, child in siblings if child == primary[parent]), first)
        if preferred != first:
            # Rotate sibling entries within their existing slots so unrelated objects
            # and FBX skin/bind-pose connections preserve their serialization order.
            indices = [index for index, _ in siblings if index <= preferred]
            original = [result[index] for index in indices]
            for index, item in zip(indices, [original[-1], *original[:-1]]):
                result[index] = item
            changed += 1
    return result, changed


def _order_export_data(data):
    """Keep skeletal identity, parenting, weights and transforms intact while changing FBX order."""
    def identify(bone):
        """Only a real bone parent establishes a sibling group in the export."""
        if bone not in data.data_bones or bone.parent not in data.data_bones:
            return None
        return bone.parent.fbx_uuid, bone.fbx_uuid

    candidates = defaultdict(set)
    labels = {}
    for bone in data.data_bones:
        identity = identify(bone)
        if not identity:
            continue
        armature_data = bone.bdata.id_data
        if armature_data not in labels:
            labels[armature_data] = {name: canonical_axis_joint(role[0].upper() + role[1:])
                                     for role, name in vrm_humanoid_assignments(armature_data).items()}
        assigned = labels[armature_data]
        child_name, parent_name = bone.bdata.name, bone.parent.bdata.name
        child = assigned.get(child_name) or canonical_axis_joint(child_name)
        parent = assigned.get(parent_name) or canonical_axis_joint(parent_name)
        if _MAIN_CHILD.get(parent) == child:
            candidates[identity[0]].add(identity[1])
    # Multiple aliases on one parent may represent competing control and deform
    # chains. A unique match is required before placing a child first for Unity.
    primary = {parent: next(iter(children)) for parent, children in candidates.items() if len(children) == 1}
    if not primary:
        print('Prioritized 0 of 0 FBX humanoid limb child connection(s).')
        return data
    child_links = {identity for bone in data.data_bones if (identity := identify(bone))}

    def identify_link(link):
        """Distinguish bone parenting from the FBX object, geometry and skin connections."""
        kind, child, parent, _ = link
        return (parent, child) if kind == b'OO' and (parent, child) in child_links else None

    connections, reordered = _promote_siblings(data.connections, identify_link, primary)
    objects, _ = _promote_siblings(data.objects, identify, primary)
    print('Prioritized %d of %d FBX humanoid limb child connection(s).' % (reordered, len(primary)))
    return data._replace(connections=connections, objects={obj: data.objects[obj] for obj in objects})


@contextmanager
def prioritize_limb_children(enabled):
    """Restore the stock exporter immediately after the synchronous Unity export."""
    if not enabled:
        yield
        return
    from io_scene_fbx import export_fbx_bin

    original = export_fbx_bin.fbx_data_from_scene

    def ordered_export_data(*args, **kwargs):
        """Preserve Blender's export implementation and update only the serialized sibling order."""
        return _order_export_data(original(*args, **kwargs))

    export_fbx_bin.fbx_data_from_scene = ordered_export_data
    try:
        yield
    finally:
        export_fbx_bin.fbx_data_from_scene = original
