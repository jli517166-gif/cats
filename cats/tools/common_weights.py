"""CATS common helpers for the weights domain.

Implementations are moved verbatim from tools.common; tools.common re-exports
the public compatibility surface used by existing operators.
"""

def remove_unused_vertex_groups(ignore_main_bones=False):
    remove_count = 0
    unselect_all()
    for mesh in get_meshes_objects(mode=2):
        mesh.update_from_editmode()

        vgroup_used = {i: False for i, k in enumerate(mesh.vertex_groups)}

        for v in mesh.data.vertices:
            for g in v.groups:
                if g.weight > 0.0:
                    vgroup_used[g.group] = True

        for i, used in sorted(vgroup_used.items(), reverse=True):
            if not used:
                if ignore_main_bones and mesh.vertex_groups[i].name in Bones.dont_delete_these_main_bones:
                    continue
                mesh.vertex_groups.remove(mesh.vertex_groups[i])
                remove_count += 1
    return remove_count


def remove_unused_vertex_groups_of_mesh(mesh):
    remove_count = 0
    unselect_all()
    mesh.update_from_editmode()

    vgroup_used = {i: False for i, k in enumerate(mesh.vertex_groups)}

    for v in mesh.data.vertices:
        for g in v.groups:
            if g.weight > 0.0:
                vgroup_used[g.group] = True

    for i, used in sorted(vgroup_used.items(), reverse=True):
        if not used:
            mesh.vertex_groups.remove(mesh.vertex_groups[i])
            remove_count += 1
    return remove_count


def find_center_vector_of_vertex_group(mesh, vertex_group):
    data = mesh.data
    verts = data.vertices
    verts_in_group = []

    for vert in verts:
        i = vert.index
        try:
            if mesh.vertex_groups[vertex_group].weight(i) > 0:
                verts_in_group.append(vert)
        except RuntimeError:
            # vertex is not in the group
            pass

    # Find the average vector point of the vertex cluster
    divide_by = len(verts_in_group)
    total = Vector()

    if divide_by == 0:
        return False

    for vert in verts_in_group:
        total += vert.co

    average = total / divide_by

    return average


def vertex_group_exists(mesh_name, bone_name):
    mesh = get_objects().get(mesh_name)
    if not mesh or mesh.type != 'MESH':
        return False

    group = mesh.vertex_groups.get(bone_name)
    if group is None:
        return False

    data = mesh.data
    verts = data.vertices

    for vert in verts:
        i = vert.index
        try:
            group.weight(i)
            return True
        except:
            pass

    return False


def repair_mesh(mesh, armature_name):
    """Keep rigid bone attachments because replacing bone parenting with an empty skin modifier detaches accessories."""
    armature = get_armature(armature_name=armature_name)
    if armature and mesh.parent == armature and mesh.parent_type == 'BONE':
        print('Kept 1 rigid bone attachment on %s -> %s.' % (mesh.name, mesh.parent_bone))
        return
    mesh.parent_type = 'OBJECT'
    if armature:
        matrix_world = mesh.matrix_world.copy()
        mesh.parent = armature
        mesh.matrix_world = matrix_world
    # Remove duplicate armature modifiers
    mod_count = 0
    for mod in list(mesh.modifiers):
        mod.show_expanded = False
        if mod.type == 'ARMATURE':
            mod_count += 1
            if mod_count > 1:
                mesh.modifiers.remove(mod)
                continue
            mod.object = armature
            mod.show_viewport = True
    # Add armature mod if there is none
    if mod_count == 0:
        mod = mesh.modifiers.new("Armature", 'ARMATURE')
        mod.object = armature
    print("repair_mesh is over!")


def _mesh_weight_map(mesh, group):
    weights = {}
    if not mesh or not group:
        return weights

    for vertex in mesh.data.vertices:
        try:
            weight = group.weight(vertex.index)
        except RuntimeError:
            continue
        if weight > 0.0:
            weights[vertex.index] = min(max(weight, 0.0), 1.0)
    return weights


def _transfer_skin_weights(mesh, routes, remove_groups, deform_names):
    """Merge all parts of a transfer before writing so Blender's 1.0 cap cannot discard weight."""
    groups = {group.index: group for group in mesh.vertex_groups}
    destinations = {index for route in routes.values() for index, _ in route}
    deform = {index for index, group in groups.items() if group.name in deform_names} | destinations
    affected = scaled = 0
    for vertex in mesh.data.vertices:
        weights = {g.group: g.weight for g in vertex.groups if g.weight > 0}
        sources = weights.keys() & routes.keys()
        if not sources:
            continue
        merged = {}
        for index in sources:
            for target, fraction in routes[index]:
                merged[target] = merged.get(target, 0.0) + weights[index] * fraction
        for index in merged.keys() - sources:
            merged[index] += weights.get(index, 0.0)
        largest = max(merged.values())
        if largest > 1.0:
            remaining = {index: weights[index] for index in weights.keys() & deform - sources}
            remaining.update(merged)
            merged = {index: weight / largest for index, weight in remaining.items()}
            scaled += 1
        for index, weight in merged.items():
            groups[index].add([vertex.index], weight, 'REPLACE')
        affected += 1
    for group in remove_groups:
        mesh.vertex_groups.remove(group)
    if affected:
        print('Transferred weights on %d vertex/vertices of %s, proportionally scaled %d.'
              % (affected, mesh.name, scaled))
    return affected


def _deforming_bone_names(armature):
    """Read the live mode because rename steps run before Edit Mode bone names are committed."""
    if armature is None:
        return set()
    bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    return {bone.name for bone in bones if bone.use_deform}


def _merge_vertex_group_into(mesh, source_group, target_group, deform_names=()):
    """Transfer a complete influence rather than clamp its destination before normalization."""
    if not mesh or not source_group or not target_group or source_group.index == target_group.index:
        return 0
    return _transfer_skin_weights(mesh, {source_group.index: ((target_group.index, 1.0),)},
                                  (source_group,), deform_names)


def _merge_duplicate_bone_vertex_groups(mesh, bone_names):
    if not mesh or not bone_names:
        return 0

    changed = 0
    exact_names = set(bone_names)
    case_map = {name.casefold(): name for name in bone_names}
    for group in list(mesh.vertex_groups):
        if group.name in exact_names:
            continue

        target_name = case_map.get(group.name.casefold())
        if not target_name or target_name == group.name:
            continue

        target_group = mesh.vertex_groups.get(target_name)
        if target_group:
            changed += _merge_vertex_group_into(mesh, group, target_group, bone_names)
        else:
            group.name = target_name
            changed += 1

    return changed


def _normalize_deform_vertex_weights(mesh, deform_group_names):
    if not mesh or not deform_group_names:
        return 0

    deform_groups = [group for group in mesh.vertex_groups if group.name in deform_group_names]
    if not deform_groups:
        return 0

    changed = 0
    deform_indices = {group.index for group in deform_groups}
    index_to_group = {group.index: group for group in deform_groups}
    normalized = []

    for vertex in mesh.data.vertices:
        current = []
        total = 0.0
        for assignment in vertex.groups:
            if assignment.group not in deform_indices:
                continue
            weight = min(max(assignment.weight, 0.0), 1.0)
            if weight <= 0.0:
                continue
            current.append((assignment.group, weight))
            total += weight

        if total <= 0.0:
            continue

        if abs(total - 1.0) <= 0.0005 and all(abs(weight - min(max(weight, 0.0), 1.0)) <= 0.0005 for _, weight in current):
            continue

        for group_index, weight in current:
            normalized.append((index_to_group[group_index], vertex.index, weight / total))

    for group, vertex_index, weight in normalized:
        group.add([vertex_index], weight, 'REPLACE')
        changed += 1

    return changed


def repair_armature_binding(armature=None, normalize_weights=True):
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return {'meshes': 0, 'weight_updates': 0, 'group_updates': 0, 'deform_bones': 0}

    armature_name = armature.name
    bone_names = {bone.name for bone in armature.data.bones}
    weighted_bone_names = set()
    stats = {'meshes': 0, 'weight_updates': 0, 'group_updates': 0, 'deform_bones': 0}

    switch('OBJECT')
    meshes = []
    for mesh in get_meshes_objects(armature_name=armature_name, mode=0, check=False):
        if mesh not in meshes:
            meshes.append(mesh)
    for mesh in get_meshes_objects(mode=2, check=False):
        if mesh in meshes:
            continue
        if any(mod.type == 'ARMATURE' and mod.object == armature for mod in mesh.modifiers):
            meshes.append(mesh)

    for mesh in meshes:
        if not mesh or mesh.type != 'MESH':
            continue

        stats['meshes'] += 1
        if mesh.parent == armature and mesh.parent_type == 'BONE':
            print('Preserved 1 bone-parented binding on %s -> %s.' % (mesh.name, mesh.parent_bone))
            continue
        mesh.update_from_editmode()
        repair_mesh(mesh, armature_name)
        stats['group_updates'] += _merge_duplicate_bone_vertex_groups(mesh, bone_names)
        mesh.data.update()

        mesh_bone_groups = {group.name for group in mesh.vertex_groups if group.name in bone_names}
        for vertex in mesh.data.vertices:
            for assignment in vertex.groups:
                if assignment.weight <= 0.0:
                    continue
                if assignment.group < len(mesh.vertex_groups):
                    group_name = mesh.vertex_groups[assignment.group].name
                    if group_name in mesh_bone_groups:
                        weighted_bone_names.add(group_name)

        if normalize_weights:
            stats['weight_updates'] += _normalize_deform_vertex_weights(mesh, mesh_bone_groups)
            mesh.data.update()

    if weighted_bone_names:
        switch('OBJECT')
        for bone in armature.data.bones:
            if bone.name in weighted_bone_names and not bone.use_deform:
                bone.use_deform = True
                stats['deform_bones'] += 1

    print('repair_armature_binding:', stats)
    return stats


def weight_statistics(armature=None):
    """Per bone: weighted vertex centre and principal axis, taken from the skinning weights.

    The centre alone is a poor direction for elongated helpers (a shoe or wing bone would point
    backwards, because most of its vertices sit behind the head). The principal axis of the same
    weighted vertices is the direction the part actually runs in - that is what a bone has to
    follow. Returns ``{bone_name: (centre, axis, total_weight)}``.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return {}

    sums = {}
    for mesh in get_meshes_objects(armature_name=armature.name):
        if mesh.type != 'MESH' or mesh.name not in bpy.context.view_layer.objects:
            continue
        matrix = mesh.matrix_world
        group_names = dict((vg.index, vg.name) for vg in mesh.vertex_groups)
        for vertex in mesh.data.vertices:
            position = matrix @ vertex.co
            for group in vertex.groups:
                weight = group.weight
                if weight <= 0.001:
                    continue
                name = group_names.get(group.group)
                if name is None:
                    continue
                entry = sums.get(name)
                if entry is None:
                    entry = sums[name] = [0.0, [0.0, 0.0, 0.0],
                                          [[0.0] * 3 for _ in range(3)]]
                entry[0] += weight
                for i in range(3):
                    entry[1][i] += position[i] * weight
                    for j in range(3):
                        entry[2][i][j] += position[i] * position[j] * weight

    statistics = {}
    for name, (total, mean_sum, second) in sums.items():
        if total <= 0:
            continue
        centre = Vector((mean_sum[0] / total, mean_sum[1] / total, mean_sum[2] / total))
        covariance = [[second[i][j] / total - centre[i] * centre[j] for j in range(3)]
                      for i in range(3)]
        axis = _dominant_axis(covariance)
        statistics[name] = (centre, axis, total)
    return statistics


def _dominant_axis(covariance):
    """Dominant eigenvector of a symmetric 3x3 matrix (power iteration - no numpy needed)."""
    vector = Vector((1.0, 1.0, 1.0))
    for _ in range(24):
        product = Vector((
            covariance[0][0] * vector.x + covariance[0][1] * vector.y + covariance[0][2] * vector.z,
            covariance[1][0] * vector.x + covariance[1][1] * vector.y + covariance[1][2] * vector.z,
            covariance[2][0] * vector.x + covariance[2][1] * vector.y + covariance[2][2] * vector.z))
        if product.length < 1e-12:
            return None
        vector = product / product.length
    return vector


def weight_directions(armature=None):
    """Weighted vertex centre per bone (kept for callers that only need the centre)."""
    return dict((name, entry[0]) for name, entry in weight_statistics(armature).items())


def isEmptyGroup(group_name):
    mesh = get_objects().get('Body')
    if mesh is None:
        return True
    vgroup = mesh.vertex_groups.get(group_name)
    if vgroup is None:
        return True

    for vert in mesh.data.vertices:
        for group in vert.groups:
            if group.group == vgroup.index:
                if group.weight > 0:
                    return False

    return True


def removeEmptyGroups(obj, thres=0):
    z = []
    for v in obj.data.vertices:
        for g in v.groups:
            if g.weight > thres:
                if g not in z:
                    z.append(obj.vertex_groups[g.group])
    for r in obj.vertex_groups:
        if r not in z:
            obj.vertex_groups.remove(r)


def removeZeroVerts(obj, thres=0):
    for v in obj.data.vertices:
        z = []
        for g in v.groups:
            if not g.weight > thres:
                z.append(g)
        for r in z:
            obj.vertex_groups[g.group].remove([v.index])


def delete_zero_weight(armature_name=None, ignore='', preserve_ik=True, preserve_fk=True, preserve_constraints=True,
                       protected_names=()):
    """An unweighted bone can still be required by retained physics or another caller."""
    if not armature_name:
        armature_name = bpy.context.scene.armature

    armature = get_armature(armature_name=armature_name)
    switch('EDIT')

    protected_bone_names = get_ik_fk_control_bone_names(
        armature,
        preserve_ik=preserve_ik,
        preserve_fk=preserve_fk,
        preserve_constraints=preserve_constraints
    ) | set(protected_names)
    bone_names_to_work_on = set([bone.name for bone in armature.data.edit_bones])

    bone_name_to_edit_bone = dict()
    for edit_bone in armature.data.edit_bones:
        bone_name_to_edit_bone[edit_bone.name] = edit_bone

    vertex_group_names_used = set()
    vertex_group_name_to_objects_having_same_named_vertex_group = dict()
    for objects in get_meshes_objects(armature_name=armature_name):
        vertex_group_id_to_vertex_group_name = dict()
        for vertex_group in objects.vertex_groups:
            vertex_group_id_to_vertex_group_name[vertex_group.index] = vertex_group.name
            if vertex_group.name not in vertex_group_name_to_objects_having_same_named_vertex_group:
                vertex_group_name_to_objects_having_same_named_vertex_group[vertex_group.name] = set()
            vertex_group_name_to_objects_having_same_named_vertex_group[vertex_group.name].add(objects)
        for vertex in objects.data.vertices:
            for group in vertex.groups:
                if group.weight > 0:
                    vertex_group_names_used.add(vertex_group_id_to_vertex_group_name.get(group.group))

    not_used_bone_names = bone_names_to_work_on - vertex_group_names_used

    count = 0
    for bone_name in not_used_bone_names:
        if bone_name in protected_bone_names or is_ik_fk_control_bone_name(bone_name, preserve_ik, preserve_fk, preserve_fk):
            continue
        if not bpy.context.scene.keep_end_bones or not is_end_bone(bone_name, armature_name):
            if bone_name not in Bones.dont_delete_these_bones and 'Root_' not in bone_name and bone_name != ignore:
                armature.data.edit_bones.remove(bone_name_to_edit_bone[bone_name])  # delete bone
                count += 1
                if bone_name in vertex_group_name_to_objects_having_same_named_vertex_group:
                    for objects in vertex_group_name_to_objects_having_same_named_vertex_group[bone_name]:  # delete vertex groups
                        vertex_group = objects.vertex_groups.get(bone_name)
                        if vertex_group is not None:
                            objects.vertex_groups.remove(vertex_group)

    return count


def mix_weights(mesh, vg_from, vg_to, mix_strength=1.0, mix_mode='ADD', delete_old_vg=True, *, armature=None):
    """Resolve the bound rig for older callers so overflow scaling includes every skin influence."""
    mesh.active_shape_key_index = 0

    from_group = mesh.vertex_groups.get(vg_from)
    to_group = mesh.vertex_groups.get(vg_to)
    if not from_group or not to_group:
        return
    if mix_mode == 'ADD' and mix_strength == 1.0 and delete_old_vg:
        armature = armature or mesh.find_armature()
        return _merge_vertex_group_into(mesh, from_group, to_group, _deforming_bone_names(armature))

    from_index = from_group.index
    to_index = to_group.index
    updates = []
    removals = []

    for vertex in mesh.data.vertices:
        from_weight = 0.0
        to_weight = 0.0
        has_from = False
        has_to = False

        for group in vertex.groups:
            if group.group == from_index:
                from_weight = group.weight
                has_from = True
            if group.group == to_index:
                to_weight = group.weight
                has_to = True

        if not has_from:
            continue

        if mix_mode == 'SUB':
            new_weight = max(0.0, to_weight - from_weight * mix_strength)
        else:
            new_weight = min(1.0, to_weight + from_weight * mix_strength)

        if new_weight > 0.0:
            updates.append((vertex.index, new_weight))
        elif has_to:
            removals.append(vertex.index)

    for vertex_index, weight in updates:
        to_group.add([vertex_index], weight, 'REPLACE')
    if removals:
        to_group.remove(removals)

    if delete_old_vg:
        mesh.vertex_groups.remove(from_group)
    mesh.active_shape_key_index = 0  # This line fixes a visual bug in 2.80 which causes random weights to be stuck after being merged


def rename_vertex_group_preserve_weights(mesh, old_name, new_name, *, armature=None):
    if not mesh or old_name == new_name:
        return

    old_group = mesh.vertex_groups.get(old_name)
    if not old_group:
        return

    new_group = mesh.vertex_groups.get(new_name)
    if not new_group:
        old_group.name = new_name
        return

    _merge_vertex_group_into(mesh, old_group, new_group, _deforming_bone_names(armature))


def sync_vertex_groups_for_renamed_bone(old_name, new_name, armature=None):
    if not old_name or not new_name or old_name == new_name:
        return

    meshes = get_meshes_objects(armature_name=armature.name if armature else None, check=False)
    for mesh in meshes:
        rename_vertex_group_preserve_weights(mesh, old_name, new_name, armature=armature)


def rename_bone_preserve_weights(bone, new_name, armature=None):
    if not bone or not new_name:
        return

    old_name = bone.name
    if old_name == new_name:
        return

    owner = getattr(bone.id_data, 'data', bone.id_data)
    bones = getattr(owner, 'edit_bones', ()) or getattr(owner, 'bones', ())
    if new_name in bones:
        # Blender generates a suffix for the renamed bone. The existing bone
        # and its group still own the unsuffixed name.
        bone.name = new_name
        sync_vertex_groups_for_renamed_bone(old_name, bone.name, armature=armature)
        return
    sync_vertex_groups_for_renamed_bone(old_name, new_name, armature=armature)
    bone.name = new_name
    if bone.name != new_name:
        sync_vertex_groups_for_renamed_bone(new_name, bone.name, armature=armature)


def get_used_vertex_group_names(mesh):
    """Names of every vertex group of *mesh* that has at least one vertex with a weight above 0."""
    index_to_name = dict((vertex_group.index, vertex_group.name) for vertex_group in mesh.vertex_groups)
    used = set()
    for vertex in mesh.data.vertices:
        for group in vertex.groups:
            if group.weight > 0:
                used.add(index_to_name.get(group.group))
    return used


def reassign_weights_of_deleted_bones(armature, bone_names):
    """Move weights that are still assigned to bones that are about to be deleted onto the closest
    surviving parent bone (falling back to Hips).

    A bone that is removed while meshes still weight vertices to it leaves those vertices with a
    vertex group that has no bone behind it - the vertices keep their weight value but stop
    following the model. Instead of dropping that weight it is merged into a bone that survives.
    """
    if armature is None or not bone_names:
        return 0

    delete_names = set(bone_names)
    target_cache = {}
    moved = 0

    meshes = get_meshes_objects(armature_name=armature.name)
    if not meshes:
        return 0

    previous_mode = armature.mode
    switch('OBJECT')
    try:
        deform_names = _deforming_bone_names(armature)
        hips_exists = 'Hips' in deform_names and 'Hips' not in delete_names
        skipped_names = delete_names | (set(armature.data.bones.keys()) - deform_names)
        for mesh in meshes:
            used_names = get_used_vertex_group_names(mesh)
            for bone_name in sorted(delete_names & used_names):
                if bone_name not in target_cache:
                    target = get_surviving_parent_bone_name(armature, bone_name, skipped_names)
                    if target is None and hips_exists:
                        target = 'Hips'
                    target_cache[bone_name] = target
                target = target_cache[bone_name]
                if target is None or target == bone_name:
                    continue
                if mesh.vertex_groups.get(target) is None:
                    # The target is always an existing bone, so the new group is bound to something
                    mesh.vertex_groups.new(name=target)
                mix_weights(mesh, bone_name, target, armature=armature)
                moved += 1
    finally:
        switch(previous_mode)
    return moved


def fix_twist_bones(mesh, bones_to_delete, armature=None):
    # This will fix MMD twist bones

    for bone_type in ['Hand', 'Arm']:
        for suffix in ['L', 'R']:
            prefix = 'Left' if suffix == 'L' else 'Right'
            bone_parent_name = prefix + ' ' + ('elbow' if bone_type == 'Hand' else 'arm')
            twist_bone_name = bone_type + 'Twist_' + suffix

            vg_twist = mesh.vertex_groups.get(twist_bone_name)
            if not vg_twist:
                print('1. no ' + twist_bone_name)
                continue
            vg_parent = mesh.vertex_groups.get(bone_parent_name)
            if not vg_parent:
                # Not every rig has a bone literally called 'Left arm' / 'Left elbow' (VRM and FBX
                # models often go shoulder -> elbow -> wrist, and some MMD models name them
                # differently). Creating the group anyway would mix the twist weights into a group
                # that no bone uses, which silently breaks the skinning of those vertices. Use the
                # twist bone's real parent bone instead and skip the mix if there is nothing valid.
                print('2. no ' + bone_parent_name)
                parent_name = get_surviving_parent_bone_name(armature, twist_bone_name)
                vg_parent = mesh.vertex_groups.get(parent_name) if parent_name else None
                if not vg_parent:
                    print('3. no vertex group for the parent of ' + twist_bone_name + ' - skipping')
                    continue

            vg_twist1 = mesh.vertex_groups.get(bone_type + 'Twist1_' + suffix)
            vg_twist2 = mesh.vertex_groups.get(bone_type + 'Twist2_' + suffix)
            vg_twist3 = mesh.vertex_groups.get(bone_type + 'Twist3_' + suffix)

            routes = {vg_twist.index: ((vg_twist.index, 0.8), (vg_parent.index, 0.2))}
            remove = []
            for group, share in ((vg_twist1, 0.25), (vg_twist2, 0.5), (vg_twist3, 0.75)):
                if group is not None:
                    routes[group.index] = ((vg_twist.index, share), (vg_parent.index, 1.0 - share))
                    remove.append(group)
                    bones_to_delete.append(group.name)
            _transfer_skin_weights(mesh, routes, remove, _deforming_bone_names(armature))


__all__ = ['remove_unused_vertex_groups', 'remove_unused_vertex_groups_of_mesh', 'find_center_vector_of_vertex_group', 'vertex_group_exists', 'repair_mesh', '_mesh_weight_map', '_merge_vertex_group_into', '_merge_duplicate_bone_vertex_groups', '_normalize_deform_vertex_weights', 'repair_armature_binding', 'weight_statistics', '_dominant_axis', 'weight_directions', 'isEmptyGroup', 'removeEmptyGroups', 'removeZeroVerts', 'delete_zero_weight', 'mix_weights', 'rename_vertex_group_preserve_weights', 'sync_vertex_groups_for_renamed_bone', 'rename_bone_preserve_weights', 'get_used_vertex_group_names', 'reassign_weights_of_deleted_bones', 'fix_twist_bones']

def _wire_common(namespace):
    """Bind the completed common namespace after circular-safe import."""
    globals().update(namespace)
