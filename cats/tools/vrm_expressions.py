"""Preserve VRM expression targets during CATS model repair."""

from collections import Counter, defaultdict


def morph_bindings(armature):
    """Read native binding references so repair can preserve VRM 0.x and 1.0 expressions."""
    extension = getattr(armature.data, 'vrm_addon_extension', None)
    if extension is None:
        return
    if extension.spec_version == '1.0':
        for expression in extension.vrm1.expressions.all_name_to_expression_dict().values():
            for bind in expression.morph_target_binds:
                yield bind.node, bind.index
    else:
        for expression in extension.vrm0.blend_shape_master.blend_shape_groups:
            for bind in expression.binds:
                yield bind.mesh, bind.index


def protected_shape_names(armature, meshes):
    """Keep authored targets and their relative bases because VRM stores shape names as strings."""
    protected = defaultdict(set)
    mesh_by_name = {mesh.name: mesh for mesh in meshes}
    for node, name in morph_bindings(armature):
        mesh = mesh_by_name.get(node.mesh_object_name)
        if mesh is None or mesh.data.shape_keys is None:
            continue
        key = mesh.data.shape_keys.key_blocks.get(name)
        names = protected[mesh.name]
        while key is not None and key.name not in names:
            names.add(key.name)
            key = key.relative_key
    return protected


def plan_mesh_join(armature, meshes):
    """Keep parts separate if Blender would combine distinct expression targets or remove their keys."""
    if not meshes:
        return None, ()
    mesh_by_name = {mesh.name: mesh for mesh in meshes}
    bindings = []
    for node, name in morph_bindings(armature):
        mesh = mesh_by_name.get(node.mesh_object_name)
        if mesh is not None and mesh.data.shape_keys and name in mesh.data.shape_keys.key_blocks:
            bindings.append((node, name))
    if not bindings:
        return None, ()

    key_counts = Counter(key.name for mesh in meshes if mesh.data.shape_keys
                         for key in mesh.data.shape_keys.key_blocks)
    duplicate_targets = {name for _, name in bindings if key_counts[name] > 1}
    if duplicate_targets:
        return '%d expression target name(s) shared across meshes' % len(duplicate_targets), ()
    return None, bindings


def redirect_mesh_bindings(bindings, mesh):
    """Point each surviving expression target at the actual joined mesh used by the exporter."""
    if not bindings:
        return
    keys = mesh.data.shape_keys.key_blocks if mesh.data.shape_keys else ()
    missing = {name for _, name in bindings if name not in keys}
    if missing:
        raise RuntimeError('Mesh join lost %d VRM expression target(s): %s' % (len(missing), sorted(missing)))
    redirected = 0
    for node, _ in bindings:
        if node.mesh_object_name != mesh.name:
            node.mesh_object_name = mesh.name
            redirected += 1
    print('Redirected %d of %d VRM expression binding(s) after mesh join.' % (redirected, len(bindings)))
