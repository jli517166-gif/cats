"""CATS common helpers for the bones domain.

Implementations are moved verbatim from tools.common; tools.common re-exports
the public compatibility surface used by existing operators.
"""

def remove_bone(find_bone):
    armature = get_armature()
    switch('EDIT')
    for bone in armature.data.edit_bones:
        if bone.name == find_bone:
            armature.data.edit_bones.remove(bone)


def get_bone_angle(p1, p2):
    try:
        ret = degrees((p1.head - p1.tail).angle(p2.head - p2.tail))
    except ValueError:
        ret = 0

    return ret


def get_bones_head(self, context):
    return get_bones(names=['Head'])


def get_bones_eye_l(self, context):
    return get_bones(names=['Eye_L', 'EyeReturn_L'])


def get_bones_eye_r(self, context):
    return get_bones(names=['Eye_R', 'EyeReturn_R'])


def get_bones_merge(self, context):
    return get_bones(armature_name=bpy.context.scene.merge_armature_into)


def get_bones(names=None, armature_name=None, check_list=False):
    if not names:
        names = []
    if not armature_name:
        armature_name = bpy.context.scene.armature

    choices = []
    armature = get_armature(armature_name=armature_name)

    if not armature:
        bpy.types.Object.Enum = choices
        return bpy.types.Object.Enum

    # print("")
    # print("START DEBUG UNICODE")
    # print("")
    for bone in armature.data.bones:
        # print(bone.name)
        try:
            # 1. Will be returned by context.scene
            # 2. Will be shown in lists
            # 3. will be shown in the hover description (below description)
            choices.append((bone.name, bone.name, bone.name))
        except UnicodeDecodeError:
            print("ERROR", bone.name)

    choices.sort(key=lambda x: tuple(x[0].lower()))

    choices2 = []
    for name in names:
        if name in armature.data.bones and choices[0][0] != name:
            choices2.append((name, name, name))

    if not check_list:
        for choice in choices:
            choices2.append(choice)

    bpy.types.Object.Enum = choices2

    return bpy.types.Object.Enum


def _constraint_target_bones(constraint, armature):
    names = set()
    target = getattr(constraint, 'target', None)
    if target and target.type == 'ARMATURE' and target != armature:
        return names

    for attr in ('subtarget', 'pole_subtarget'):
        value = getattr(constraint, attr, '')
        if value:
            names.add(value)
    return names


def _pose_constraint_is_ik_fk_related(
        pose_bone,
        constraint,
        armature,
        protected_names=None,
        preserve_ik=True,
        preserve_fk=True,
        preserve_constraints=True):
    if protected_names is None:
        protected_names = set()

    if preserve_constraints:
        return True
    if preserve_ik and constraint.type == 'IK':
        return True
    if is_ik_fk_control_bone_name(pose_bone.name, preserve_ik, preserve_fk, preserve_fk):
        return True
    if is_ik_fk_control_bone_name(constraint.name, preserve_ik, preserve_fk, preserve_fk):
        return True

    for target_name in _constraint_target_bones(constraint, armature):
        if target_name in protected_names:
            return True
        if is_ik_fk_control_bone_name(target_name, preserve_ik, preserve_fk, preserve_fk):
            return True
    return False


def _armature_bone_names(armature):
    if not armature:
        return []
    bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    return [name for name in (_safe_bone_name(bone) for bone in bones) if name]


def _safe_bone_name(bone):
    """Bone name as a str, or None when Blender cannot decode it.

    MMD models can contain bone names stored as raw Shift-JIS bytes; reading ``Bone.name`` then
    raises ``UnicodeDecodeError``. Such a bone can never be a controller, so it is simply skipped
    instead of letting the whole repair abort.
    """
    try:
        return bone.name
    except UnicodeDecodeError:
        return None


def get_ik_fk_control_bone_names(armature=None, preserve_ik=True, preserve_fk=True, preserve_constraints=True):
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return set()

    protected = {
        name for name in _armature_bone_names(armature)
        if is_ik_fk_control_bone_name(name, preserve_ik, preserve_fk, preserve_fk)
    }

    if armature.pose:
        for pose_bone in armature.pose.bones:
            if is_ik_fk_control_bone_name(pose_bone.name, preserve_ik, preserve_fk, preserve_fk):
                protected.add(pose_bone.name)
            for constraint in pose_bone.constraints:
                target_names = _constraint_target_bones(constraint, armature)
                is_ik_constraint = preserve_ik and constraint.type == 'IK'
                has_named_control = (
                    is_ik_fk_control_bone_name(constraint.name, preserve_ik, preserve_fk, preserve_fk)
                    or any(is_ik_fk_control_bone_name(target_name, preserve_ik, preserve_fk, preserve_fk)
                           for target_name in target_names)
                )
                if preserve_constraints or is_ik_constraint or has_named_control:
                    protected.add(pose_bone.name)
                    protected.update(target_names)
                if is_ik_constraint:
                    continue
                if is_ik_fk_control_bone_name(constraint.name, preserve_ik, preserve_fk, preserve_fk):
                    continue
                for target_name in target_names:
                    if is_ik_fk_control_bone_name(target_name, preserve_ik, preserve_fk, preserve_fk):
                        protected.add(target_name)

    return protected


def snapshot_bone_parenting(armature=None, bone_names=None):
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return {}

    wanted = set(bone_names) if bone_names is not None else None
    bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    parents = {}
    for bone in bones:
        name = _safe_bone_name(bone)
        if name is None:
            continue
        if wanted is not None and name not in wanted:
            continue
        parents[name] = _safe_bone_name(bone.parent) if bone.parent else None
    return parents


def snapshot_bone_hierarchy(armature=None):
    """Remember ``{bone name: (parent name or None, rest head)}`` before the repair starts."""
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return {}
    bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    snapshot = {}
    for bone in bones:
        name = _safe_bone_name(bone)
        if name is None:
            continue
        snapshot[name] = (_safe_bone_name(bone.parent) if bone.parent else None,
                          bone.head_local.copy())
    return snapshot


def restore_orphan_bone_parents(armature=None, snapshot=None, tolerance=None):
    """Re-attach bones whose parent was deleted to the surviving bone of the same joint.

    MMD rigs duplicate their skeleton: next to ``ひざ`` (knee) there is ``ひざD``, ``_dummy_ひざD``
    and ``_shadow_ひざD``. The repair deletes those twins, and their children (accessory bones such
    as a leg tie, a shoelace or a bag) then hang off whatever survived closest in the hierarchy -
    usually one joint too high, so the accessory stops following the knee or the ankle.

    Every original bone is followed by its **rest position** (the repair renames bones, so names are
    useless here) and the original parent chain is walked upwards until a bone that survived the
    repair is found. That survivor is the joint the deleted parent represented.

    Example for ``LegD2_L`` (a leg helper): its parent ``足D.L`` was deleted, but ``足.L`` sat on
    exactly the same spot and became ``Left leg`` - so the helper is re-attached to ``Left leg``
    instead of the ``Hips`` fallback.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE' or not snapshot:
        return 0

    set_active(armature)
    switch('EDIT')
    edit_bones = armature.data.edit_bones

    weights = {}
    for mesh in get_meshes_objects(armature_name=armature.name):
        for group_name in get_used_vertex_group_names(mesh):
            weights[group_name] = weights.get(group_name, 0) + 1

    # original name -> (parent name, rest head); and the reverse lookup by rest position, because
    # a bone that was renamed can only be recognised by where it sits
    by_position = [(info[1], name) for name, info in snapshot.items()]

    def original_of(bone):
        name = _safe_bone_name(bone)
        if name is not None and name in snapshot and (snapshot[name][1] - bone.head).length <= 1e-5:
            return name
        for head, original_name in by_position:
            if (bone.head - head).length <= 1e-5:
                return original_name
        return None

    def successor_of(original_name, exclude):
        """Bone that took over the role of *original_name* (it sits on the same rest position)."""
        info = snapshot.get(original_name)
        if info is None:
            return None
        joint = info[1]
        found = []
        for bone in edit_bones:
            name = _safe_bone_name(bone)
            if name is None or name in exclude or name in orphans:
                continue
            if (bone.head - joint).length > 1e-5:
                continue
            found.append((weights.get(name, 0), name))
        if not found:
            return None
        found.sort(key=lambda item: (-item[0], item[1]))
        return found[0][1]

    orphans = set()
    assignments = {}
    standard_bones = set(Bones.dont_delete_these_bones)
    for bone in list(edit_bones):
        name = _safe_bone_name(bone)
        if name is None or name in standard_bones:
            # The standard chain (Hips/Spine/Chest/arms/legs/fingers) is parented by
            # repair_standard_hierarchy() and must not be second-guessed here.
            continue
        original_name = original_of(bone)
        if original_name is None:
            continue
        original_parent = snapshot[original_name][0]
        if original_parent is None:
            continue

        # walk up the *original* hierarchy until a bone that survived the repair shows up
        ancestor = original_parent
        for _ in range(8):
            if ancestor is None:
                break
            successor = successor_of(ancestor, exclude=(name,))
            if successor and successor != name:
                current_parent = _safe_bone_name(bone.parent) if bone.parent else None
                if current_parent != successor:
                    assignments[name] = successor
                break
            ancestor = snapshot.get(ancestor, (None, None))[0]

    # bones that adopt a new parent must not adopt one that is orphaned as well (keeps siblings from
    # reparenting each other) and may never become their own descendant
    for name, target_name in assignments.items():
        bone = edit_bones.get(name)
        target = edit_bones.get(target_name)
        if bone is None or target is None or target == bone:
            continue
        descendants = set()
        stack = list(bone.children)
        while stack:
            child = stack.pop()
            child_name = _safe_bone_name(child)
            if child_name is None or child_name in descendants:
                continue
            descendants.add(child_name)
            stack.extend(child.children)
        if target_name in descendants:
            continue
        if target in descendants:
            continue
        ancestor = target
        cycle = False
        while ancestor is not None:
            if ancestor == bone:
                cycle = True
                break
            ancestor = ancestor.parent
        if cycle:
            continue
        bone.parent = target
        orphans.add(name)

    switch('OBJECT')
    if orphans:
        print('Re-attached %d bone(s) to the joint their deleted helper parent stood for.' % len(orphans))
    return len(orphans)


def _position_is_taken(edit_bones, position, tolerance=1e-5):
    for bone in edit_bones:
        if (bone.head - position).length <= tolerance:
            return True
    return False


def find_bone_at_position(armature=None, position=None, tolerance=1e-5):
    """Name of the bone that currently sits on *position* (bones never move during a repair, so
    this follows a bone that was renamed)."""
    if not armature or position is None:
        return None
    bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    best, best_distance = None, None
    for bone in bones:
        name = _safe_bone_name(bone)
        if name is None:
            continue
        distance = (bone.head - position).length
        if best_distance is None or distance < best_distance:
            best, best_distance = name, distance
    if best_distance is not None and best_distance <= tolerance:
        return best
    return None


def fix_world_aligned_bone_orientation(armature):
    """Point bones along the skeleton on rigs that imported world aligned.

    FBX/XPS/game rips come in with the bone matrices taken from the file's world matrix, so bones
    point along an axis that has nothing to do with the limb they belong to (the whole model then
    animates sideways). Two rules are applied **per bone**, so a rig only needs *some* bad bones to
    be repaired - it does not have to be aligned as a whole:

    * a bone with exactly one child points at that child;
    * an end bone (accessory, shoe lace, helper) with no child takes over its parent's direction,
      which is the direction the chain continues in.

    Both only fire when the bone deviates by more than 60 degrees, so a healthy rig is untouched.
    """
    if not armature or armature.type != 'ARMATURE':
        return 0

    previous_mode = armature.mode
    switch('EDIT')
    edit_bones = armature.data.edit_bones

    # Does this rig even need it? A world aligned import (FBX/XPS/ripped game models) has its
    # *chain* bones pointing somewhere else than at their child. A healthy rig - MMD, VRoid, VRChat -
    # always points a chain bone at its child, so those models are left completely alone.
    considered = 0
    mismatched = 0
    for bone in edit_bones:
        if len(bone.children) != 1:
            continue
        direction = bone.tail - bone.head
        to_child = bone.children[0].head - bone.head
        if direction.length < 1e-6 or to_child.length < 1e-6:
            continue
        considered += 1
        if direction.normalized().dot(to_child.normalized()) < 0.5:
            mismatched += 1
    if considered < 4 or mismatched < considered * 0.5:
        if previous_mode != 'EDIT':
            switch(previous_mode)
        return 0

    fixed = 0
    for bone in edit_bones:
        direction = bone.tail - bone.head
        if direction.length < 1e-6:
            continue

        target = None
        if len(bone.children) == 1:
            target = bone.children[0].head - bone.head
        elif len(bone.children) == 0 and bone.parent is not None:
            parent_direction = bone.parent.tail - bone.parent.head
            if parent_direction.length > 1e-6:
                target = parent_direction
        if target is None or target.length < 1e-6:
            continue
        if direction.normalized().dot(target.normalized()) >= 0.5:
            continue
        bone.tail = bone.head + target.normalized() * direction.length
        fixed += 1
    if previous_mode != 'EDIT':
        switch(previous_mode)
    if fixed:
        print('Re-oriented %d bone(s) along the skeleton.' % fixed)
    return fixed


def attach_aux_bones_to_nearest_joint(armature=None, tolerance=0.03):
    """Hang an auxiliary bone that sits *on* a standard joint off that joint.

    MMD keeps a whole second "D" skeleton next to the real one, and the deform helper at the ankle
    is a child of the helper at the knee - 40 cm away. That is how the source file is built, but the
    helper ends up looking (and behaving) detached from the foot it belongs to. Every helper bone
    that sits within *tolerance* of a standard joint, and closer to it than to its current parent,
    is attached to that joint instead.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    set_active(armature)
    switch('EDIT')
    edit_bones = armature.data.edit_bones
    standard = [name for name in Bones.dont_delete_these_bones if name in edit_bones]

    moved = 0
    for bone in list(edit_bones):
        name = _safe_bone_name(bone)
        if name is None or name in standard:
            continue
        if not HELPER_BONE_PATTERN.search(name) and not re.search(
                r'(aux|shoe|toe|ankle|wrist|assist|補助|dummy|d_|_d$)', name, re.IGNORECASE):
            continue
        closest, closest_distance = None, None
        for joint_name in standard:
            distance = (edit_bones[joint_name].head - bone.head).length
            if closest_distance is None or distance < closest_distance:
                closest, closest_distance = joint_name, distance
        if closest is None:
            continue
        if bone.parent is not None and _safe_bone_name(bone.parent) == closest:
            continue
        # the joint has to be *clearly* closer than the current parent (the MMD ankle helper hangs
        # 40 cm away from the knee it is parented to, but only 5 cm from the ankle it belongs to)
        limit = tolerance
        if bone.parent is not None:
            limit = max(tolerance, (bone.parent.head - bone.head).length / 3.0)
        if closest_distance > limit:
            continue
        target = edit_bones[closest]
        # never create a cycle
        walker = target
        cycle = False
        while walker is not None:
            if walker == bone:
                cycle = True
                break
            walker = walker.parent
        if cycle:
            continue
        bone.parent = target
        moved += 1
    switch('OBJECT')
    if moved:
        print('Attached %d helper bone(s) to the joint they sit on.' % moved)
    return moved


def attach_preserved_ik_helpers(armature=None):
    """Attach joint-local helpers to the bones moved by the original IK rig.

    The control rig itself is left intact. Only a helper clearly sitting on an
    IK-driven joint, far closer to that joint than to its current parent, is
    reparented. Its rest head and tail stay in armature space, so descendants
    such as shoelaces follow the joint without moving in the rest pose.
    """
    if armature is None:
        armature = get_armature()
    if armature is None or armature.type != 'ARMATURE':
        return 0
    # Reparenting a helper while a user pose is active changes its evaluated
    # transform. Keep that pose intact and defer the optional helper retarget.
    if any(abs(pose_bone.matrix_basis[i][j] - (1.0 if i == j else 0.0)) > 1e-5
           for pose_bone in armature.pose.bones for i in range(4) for j in range(4)):
        return 0
    driven = set()
    controls = set()
    constrained = set()
    for pose_bone in armature.pose.bones:
        for constraint in pose_bone.constraints:
            constrained.add(pose_bone.name)
            if constraint.type == 'IK' and constraint.target == armature:
                driven.add(pose_bone.name)
                if constraint.subtarget:
                    controls.add(constraint.subtarget)
                if constraint.pole_subtarget:
                    controls.add(constraint.pole_subtarget)
    if not driven:
        return 0

    previous_mode = armature.mode
    set_active(armature)
    switch('EDIT')
    bones = armature.data.edit_bones
    joints = [bones[name] for name in driven if name in bones]
    if not joints:
        if previous_mode != 'EDIT':
            switch(previous_mode)
        return 0
    height = max(b.head.z for b in bones) - min(b.head.z for b in bones)
    tolerance = max(0.03, height * 0.03)
    moved = 0
    for bone in list(bones):
        name = _safe_bone_name(bone)
        if not name or name in controls or name in driven or name in constrained:
            continue
        # Moving an ancestor of a controller would silently change the control
        # hierarchy even if the helper itself has no constraint.
        stack = list(bone.children)
        protected_descendant = False
        while stack:
            child = stack.pop()
            if child.name in controls or child.name in driven or child.name in constrained:
                protected_descendant = True
                break
            stack.extend(child.children)
        if protected_descendant:
            continue
        if name.lower().startswith(('_dummy_', '_shadow_')):
            continue
        if not re.search(r'(aux|helper|skn_|ctr_|D[._]|_D$)', name, re.IGNORECASE):
            continue
        candidates = sorted((((joint.head - bone.head).length, joint) for joint in joints),
                            key=lambda item: item[0])
        distance, target = candidates[0]
        if len(candidates) > 1 and candidates[1][0] <= max(distance * 1.25, distance + 1e-4):
            continue  # equally close left/right joints: no reliable choice
        if distance > tolerance or bone.parent == target:
            continue
        parent_distance = ((bone.parent.head - bone.head).length
                           if bone.parent else float('inf'))
        if parent_distance < max(tolerance, distance * 3.0):
            continue
        ancestor = target
        while ancestor and ancestor != bone:
            ancestor = ancestor.parent
        if ancestor == bone:
            continue
        bone.use_connect = False
        bone.parent = target
        moved += 1
    if previous_mode != 'EDIT':
        switch(previous_mode)
    if moved:
        print('IK/FK-safe repair attached %d auxiliary bone(s) to driven joints.' % moved)
    return moved


def fix_aux_bone_orientation_by_weights(armature=None):
    """Point helper / end bones along the mesh they deform.

    Ripped models (and MMD helper chains) keep whatever direction the source file had, so shoe,
    wing, hair, calf and skirt helpers stick out sideways. Their vertex group says which part they
    move, and the *principal axis* of those vertices is the direction that part runs in - so the
    bone is aimed along it (sign taken from the parent chain, length unchanged). Only bones that
    look like helpers are touched; the real chain keeps pointing at its children.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    statistics = weight_statistics(armature)
    if not statistics:
        return 0

    # Vertex positions and PCA axes are in world space; EditBone coordinates are
    # in armature space. Applying a world axis directly rotates helpers incorrectly
    # whenever the armature object has a non-identity transform.
    world_to_armature = armature.matrix_world.inverted_safe()
    direction_to_armature = world_to_armature.to_3x3()

    previous_mode = armature.mode
    switch('EDIT')
    edit_bones = armature.data.edit_bones
    fixed = 0
    for bone in edit_bones:
        name = _safe_bone_name(bone)
        if name is None or bone.children:
            continue  # a bone with a child already knows where to point
        entry = statistics.get(name)
        if entry is None:
            continue
        centre, axis, _ = entry
        if axis is None:
            continue
        centre = world_to_armature @ centre
        axis = direction_to_armature @ axis
        if axis.length < 1e-6:
            continue
        if not HELPER_BONE_PATTERN.search(name) and not re.search(
                r'(aux|shake|adv|skirt|boot|shoe|wing|hair|tail|cloth|裙|髪|翼|補助)', name, re.IGNORECASE):
            continue  # only helper bones - never the real chain
        direction = bone.tail - bone.head
        if direction.length < 1e-6:
            continue
        target = axis.copy()
        # the axis has no sign of its own: take the one that continues the parent chain, falling
        # back to "towards the vertices it deforms"
        reference = None
        if bone.parent is not None:
            reference = bone.parent.tail - bone.parent.head
        if reference is None or reference.length < 1e-6:
            reference = centre - bone.head
        if reference.length > 1e-6 and target.dot(reference) < 0:
            target = -target
        if direction.normalized().dot(target.normalized()) >= 0.85:
            continue
        bone.tail = bone.head + target.normalized() * direction.length
        fixed += 1
    if previous_mode != 'EDIT':
        switch(previous_mode)
    if fixed:
        print('Aimed %d helper bone(s) along the mesh they deform.' % fixed)
    return fixed


def _bone_descendant_count(bone):
    return sum(1 + _bone_descendant_count(child) for child in bone.children)


def attach_orphan_bones_to_hips(armature=None):
    """Make sure the armature has exactly one root bone.

    Bones that ended up without a parent (typically protected IK/FK helper bones such as the
    MMD ``ParentNode`` cluster) are attached to ``Hips``. Reparenting does not move a bone
    because ``EditBone.head/tail`` live in armature space, so the rest pose and all
    constraints keep working - but the whole rig now follows a single root.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    pre_mode = armature.mode
    set_active(armature)
    switch('EDIT')

    edit_bones = armature.data.edit_bones
    hips = edit_bones.get('Hips')
    if not hips:
        # Not every rig has a Hips bone (a few VRM/FBX rigs use their own root bone). Such a model
        # would keep two or more roots, so promote the root with the biggest skeleton under it.
        roots = [bone for bone in edit_bones if bone.parent is None]
        if len(roots) < 2:
            if pre_mode != 'EDIT':
                switch(pre_mode)
            return 0
        hips = max(roots, key=_bone_descendant_count)

    hips.parent = None
    moved = 0
    for bone in edit_bones:
        if bone == hips or bone.parent is not None:
            continue
        # hips itself has no parent, so this can never create a cycle
        bone.parent = hips
        moved += 1

    if pre_mode != 'EDIT':
        switch(pre_mode)

    if moved:
        # the root bone name can be undecodable on MMD models, so never let the log break the fix
        name = _safe_bone_name(hips) or '<root>'
        print('Attached %d orphan bone(s) to %s to keep a single armature root.' % (moved, name))
    return moved


def restore_bone_parenting(armature=None, parent_snapshot=None):
    if not parent_snapshot:
        return 0
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    pre_mode = armature.mode
    set_active(armature)
    switch('EDIT')

    edit_bones = armature.data.edit_bones
    restored = 0
    for bone_name, parent_name in parent_snapshot.items():
        bone = edit_bones.get(bone_name)
        if not bone:
            continue

        parent = edit_bones.get(parent_name) if parent_name else None
        if parent_name and not parent:
            continue

        ancestor = parent
        cycle = False
        while ancestor:
            if ancestor == bone:
                cycle = True
                break
            ancestor = ancestor.parent
        if cycle:
            continue

        if bone.parent != parent:
            bone.parent = parent
            restored += 1

    if pre_mode != 'EDIT':
        switch(pre_mode)
    return restored


def delete_bone_constraints(
        armature_name=None,
        protect_ik_fk=False,
        preserve_ik=True,
        preserve_fk=True,
        preserve_constraints=True):
    if not armature_name:
        armature_name = bpy.context.scene.armature

    armature = get_armature(armature_name=armature_name)
    switch('POSE')

    protected_names = get_ik_fk_control_bone_names(
        armature,
        preserve_ik=preserve_ik,
        preserve_fk=preserve_fk,
        preserve_constraints=preserve_constraints
    ) if protect_ik_fk else set()
    for bone in armature.pose.bones:
        if len(bone.constraints) > 0:
            for constraint in list(bone.constraints):
                if protect_ik_fk and _pose_constraint_is_ik_fk_related(
                        bone,
                        constraint,
                        armature,
                        protected_names,
                        preserve_ik=preserve_ik,
                        preserve_fk=preserve_fk,
                        preserve_constraints=preserve_constraints):
                    continue
                bone.constraints.remove(constraint)

    switch('EDIT')


def is_end_bone(name, armature_name):
    armature = get_armature(armature_name=armature_name)
    end_bone = armature.data.edit_bones.get(name)
    if end_bone and end_bone.parent and len(end_bone.parent.children) == 1:
        return True
    return False


def correct_bone_positions(armature_name=None):
    if not armature_name:
        armature_name = bpy.context.scene.armature
    armature = get_armature(armature_name=armature_name)

    upper_chest = armature.data.edit_bones.get('Upper Chest') or armature.data.edit_bones.get('UpperChest')
    chest = armature.data.edit_bones.get('Chest')
    neck = armature.data.edit_bones.get('Neck')
    head = armature.data.edit_bones.get('Head')

    # The spine has to point at the chest. FBX/XPS rigs import with every bone aligned to the world
    # matrix (all bones point along -Y), and this function corrected chest, neck and the limbs but
    # never the spine - so a ripped model kept a horizontal spine bone.
    spine = armature.data.edit_bones.get('Spine')
    if spine is not None:
        target = None
        for candidate in (upper_chest, chest, neck):
            if candidate is not None:
                target = candidate.head
                break
        if target is not None and (target - spine.head).length > 1e-4:
            spine.tail = target

    if chest and neck:
        if upper_chest and bpy.context.scene.keep_upper_chest:
            chest.tail = upper_chest.head
            upper_chest.tail = neck.head
        else:
            chest.tail = neck.head
    if neck and head:
        neck.tail = head.head

    if 'Left shoulder' in armature.data.edit_bones:
        if 'Left arm' in armature.data.edit_bones:
            if 'Left elbow' in armature.data.edit_bones:
                if 'Left wrist' in armature.data.edit_bones:
                    shoulder = armature.data.edit_bones.get('Left shoulder')
                    arm = armature.data.edit_bones.get('Left arm')
                    elbow = armature.data.edit_bones.get('Left elbow')
                    wrist = armature.data.edit_bones.get('Left wrist')
                    shoulder.tail = arm.head
                    arm.tail = elbow.head
                    elbow.tail = wrist.head

    if 'Right shoulder' in armature.data.edit_bones:
        if 'Right arm' in armature.data.edit_bones:
            if 'Right elbow' in armature.data.edit_bones:
                if 'Right wrist' in armature.data.edit_bones:
                    shoulder = armature.data.edit_bones.get('Right shoulder')
                    arm = armature.data.edit_bones.get('Right arm')
                    elbow = armature.data.edit_bones.get('Right elbow')
                    wrist = armature.data.edit_bones.get('Right wrist')
                    shoulder.tail = arm.head
                    arm.tail = elbow.head
                    elbow.tail = wrist.head

    if 'Left leg' in armature.data.edit_bones:
        if 'Left knee' in armature.data.edit_bones:
            if 'Left ankle' in armature.data.edit_bones:
                leg = armature.data.edit_bones.get('Left leg')
                knee = armature.data.edit_bones.get('Left knee')
                ankle = armature.data.edit_bones.get('Left ankle')

                if 'Left leg 2' in armature.data.edit_bones:
                    leg = armature.data.edit_bones.get('Left leg 2')

                leg.tail = knee.head
                knee.tail = ankle.head
                toe = armature.data.edit_bones.get('Left toe')
                _point_foot_at_toe(ankle, toe)

    if 'Right leg' in armature.data.edit_bones:
        if 'Right knee' in armature.data.edit_bones:
            if 'Right ankle' in armature.data.edit_bones:
                leg = armature.data.edit_bones.get('Right leg')
                knee = armature.data.edit_bones.get('Right knee')
                ankle = armature.data.edit_bones.get('Right ankle')

                if 'Right leg 2' in armature.data.edit_bones:
                    leg = armature.data.edit_bones.get('Right leg 2')

                leg.tail = knee.head
                knee.tail = ankle.head
                toe = armature.data.edit_bones.get('Right toe')
                _point_foot_at_toe(ankle, toe)


def _point_foot_at_toe(ankle, toe):
    """Aim the foot bone at its toe - but only when the toe really sits in front of the ankle.

    Some rigs (3ds Max Biped rips for example) place the toe bone below the ankle, and pointing the
    foot there would turn a correct forward pointing foot into a downward pointing one. In that case
    the toe itself is aimed along the foot instead, so it does not stay stuck pointing upwards.
    """
    if ankle is None or toe is None:
        return
    direction = toe.head - ankle.head
    if direction.length <= 1e-4:
        return
    if direction.normalized().z < -0.5:
        foot = ankle.tail - ankle.head
        if foot.length > 1e-6 and toe.length > 1e-6:
            toe.tail = toe.head + foot.normalized() * toe.length
        return
    ankle.tail = toe.head


def get_bone_orientations(armature):
    x_cord = 0
    y_cord = 1
    z_cord = 2
    fbx = False
    # armature = get_armature()
    #
    # for index, bone in enumerate(armature.pose.bones):
    #     if 'Head' in bone.name:
    #     #if index == 5:
    #         bone_pos = bone.matrix
    #         print(bone_pos)
    #         world_pos = armature.matrix_world * bone.matrix
    #         print(world_pos)
    #         print(bone_pos[0][0], world_pos[0][0])
    #         if round(abs(bone_pos[0][0]), 4) != round(abs(world_pos[0][0]), 4):
    #             z_cord = 1
    #             y_cord = 2
    #             fbx = True
    #             break

    return x_cord, y_cord, z_cord, fbx


def fix_zero_length_bones(armature, x_cord, y_cord, z_cord):
    pre_mode = armature.mode
    set_active(armature)
    switch('EDIT')

    for bone in armature.data.edit_bones:
        if round(bone.head[x_cord], 4) == round(bone.tail[x_cord], 4) \
                and round(bone.head[y_cord], 4) == round(bone.tail[y_cord], 4) \
                and round(bone.head[z_cord], 4) == round(bone.tail[z_cord], 4):
            bone.tail[z_cord] += 0.1

    switch(pre_mode)


def fix_bone_orientations(armature, preserve_ik=True, preserve_fk=True, preserve_constraints=True):
    # Connect all bones with their children if they have exactly one
    protected_bone_names = get_ik_fk_control_bone_names(
        armature,
        preserve_ik=preserve_ik,
        preserve_fk=preserve_fk,
        preserve_constraints=preserve_constraints
    )
    for bone in armature.data.edit_bones:
        if bone.name in protected_bone_names or is_ik_fk_control_bone_name(bone.name, preserve_ik, preserve_fk, preserve_fk):
            continue
        if any(child.name in protected_bone_names or is_ik_fk_control_bone_name(child.name, preserve_ik, preserve_fk, preserve_fk) for child in bone.children):
            continue
        if len(bone.children) == 1 and bone.name not in ['LeftEye', 'RightEye', 'Head', 'Hips']:
            p1 = bone.head
            p2 = bone.children[0].head
            dist = ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2 + (p2[2] - p1[2]) ** 2) ** (1/2)

            # Only connect them if the other bone is a certain distance away, otherwise blender will delete them
            if dist > 0.005:
                bone.tail = bone.children[0].head
                if bone.parent and len(bone.parent.children) == 1:  # if the bone's parent bone only has one child, connect the bones (Don't connect them all because that would mess up hand/finger bones)
                    bone.use_connect = True


def bone_inherits_scale(bone):
    """Return True when the bone inherits its parent's scale.

    Blender < 4.0 exposed ``Bone.use_inherit_scale`` (bool). Blender 4.0+ replaced it
    with ``Bone.inherit_scale`` (enum: FULL/FIX_SHEAR/ALIGNED/AVERAGE/NONE/NONE_LEGACY).
    """
    if bone is None:
        return False

    flag = getattr(bone, 'use_inherit_scale', None)
    if flag is not None:
        return bool(flag)

    mode = getattr(bone, 'inherit_scale', None)
    if mode is None:
        return False

    return mode not in ('NONE', 'NONE_LEGACY')


def get_surviving_parent_bone_name(armature, bone_name, ignore_names=None):
    """Name of the closest parent bone of *bone_name* that is not listed in *ignore_names*.

    Used whenever a bone is about to be deleted: its weight has to end up on a bone that still
    exists afterwards, otherwise the vertices it influenced stop following the model.
    """
    if armature is None:
        return None
    ignore_names = set(ignore_names or ())
    try:
        bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    except (AttributeError, RuntimeError):
        return None
    bone = bones.get(bone_name)
    while bone is not None:
        bone = bone.parent
        if bone is None:
            return None
        if bone.name not in ignore_names:
            return bone.name
    return None


def fix_twist_bone_names(armature):
    # This will fix MMD twist bone names after the vertex groups have been fixed
    for bone_type in ['Hand', 'Arm']:
        for suffix in ['L', 'R']:
            bone_twist = armature.data.edit_bones.get(bone_type + 'Twist_' + suffix)
            if bone_twist:
                rename_bone_preserve_weights(bone_twist, 'z' + bone_twist.name, armature=armature)


__all__ = ['remove_bone', 'get_bone_angle', 'get_bones_head', 'get_bones_eye_l', 'get_bones_eye_r', 'get_bones_merge', 'get_bones', '_constraint_target_bones', '_pose_constraint_is_ik_fk_related', '_armature_bone_names', '_safe_bone_name', 'get_ik_fk_control_bone_names', 'snapshot_bone_parenting', 'snapshot_bone_hierarchy', 'restore_orphan_bone_parents', '_position_is_taken', 'find_bone_at_position', 'fix_world_aligned_bone_orientation', 'attach_aux_bones_to_nearest_joint', 'attach_preserved_ik_helpers', 'fix_aux_bone_orientation_by_weights', '_bone_descendant_count', 'attach_orphan_bones_to_hips', 'restore_bone_parenting', 'delete_bone_constraints', 'is_end_bone', 'correct_bone_positions', '_point_foot_at_toe', 'get_bone_orientations', 'fix_zero_length_bones', 'fix_bone_orientations', 'bone_inherits_scale', 'get_surviving_parent_bone_name', 'fix_twist_bone_names']

def _wire_common(namespace):
    """Bind the completed common namespace after circular-safe import."""
    globals().update(namespace)
