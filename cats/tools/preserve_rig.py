"""Audit and repair an existing rig without rebuilding its controller hierarchy."""

import re
from collections import Counter
from dataclasses import dataclass

import bpy

from . import common as Common


_REST_EPSILON = 1e-6
_HELPER_EPSILON = 1e-5
_HELPER_NAME = re.compile(r'(?:aux|helper|skn_|ctr_|(?:^|_)d(?:[._]|$))', re.IGNORECASE)
_NEEDS_TARGET = frozenset({
    'CHILD_OF', 'CLAMP_TO', 'COPY_LOCATION', 'COPY_ROTATION', 'COPY_SCALE',
    'COPY_TRANSFORMS', 'DAMPED_TRACK', 'FLOOR', 'FOLLOW_PATH', 'LIMIT_DISTANCE',
    'LOCKED_TRACK', 'SHRINKWRAP', 'SPLINE_IK', 'STRETCH_TO', 'TRACK_TO', 'TRANSFORM',
})


@dataclass(frozen=True)
class BoneState:
    """Keep the original rest matrix and metadata after Blender replaces RNA wrappers in Edit Mode."""

    rest: tuple
    length: float
    parent: str | None
    flags: tuple
    collections: tuple


@dataclass(frozen=True)
class ConstraintState:
    """Store stack entries by name, with every endpoint and writable setting captured by value."""

    name: str
    kind: str
    settings: tuple
    links: tuple


def _matrix_values(matrix):
    """Convert mutable matrices to values so later edits cannot change the snapshot."""
    return tuple(value for row in matrix for value in row)


def _collection_state(armature):
    """Track collection visibility and order separately from each bone's membership."""
    return tuple((c.name, c.parent.name if c.parent else None, c.is_visible, c.is_solo)
                 for c in armature.data.collections_all)


def _bone_state(bone):
    """Record bind orientation, hierarchy, visibility and membership to detect partial changes."""
    return BoneState(_matrix_values(bone.matrix_local), bone.length, bone.parent.name if bone.parent else None,
                     (bone.hide, bone.hide_select, bone.use_connect, bone.use_deform,
                      bone.use_inherit_rotation, bone.use_local_location, bone.inherit_scale),
                     tuple(sorted(c.name for c in bone.collections)))


def _references(constraint):
    """Cover single, pole, custom-space and weighted targets without treating inactive spaces as dependencies."""
    for object_name, bone_name in (('target', 'subtarget'), ('pole_target', 'pole_subtarget'),
                                   ('space_object', 'space_subtarget')):
        if hasattr(constraint, object_name):
            yield constraint, object_name, bone_name, True
    if constraint.type == 'ARMATURE':
        for target in constraint.targets:
            yield target, 'target', 'subtarget', target.weight != 0.0


def _settings(constraint):
    """Compare editable RNA settings without transient evaluation fields or Python RNA wrapper identity."""
    values = []
    for prop in constraint.bl_rna.properties:
        name = prop.identifier
        if prop.is_readonly or name in {'name', 'subtarget', 'pole_subtarget', 'space_subtarget'}:
            continue
        value = getattr(constraint, name)
        if prop.type in {'BOOLEAN', 'INT', 'FLOAT', 'ENUM', 'STRING'}:
            if getattr(prop, 'is_array', False):
                value = tuple(value)
            elif isinstance(value, set):
                value = tuple(sorted(value))
            values.append((name, value))
        elif prop.type == 'POINTER' and (value is None or isinstance(value, bpy.types.ID)):
            values.append((name, value.session_uid if value is not None else None))
    if constraint.type == 'ARMATURE':
        values.append(('weights', tuple(target.weight for target in constraint.targets)))
    return tuple(values)


def _constraint_signature(constraint):
    """Preserve the endpoints independently of other settings so a proven rename can be allowed."""
    links = []
    for item, object_name, bone_name, _ in _references(constraint):
        target = getattr(item, object_name)
        links.append((target.session_uid if target is not None else None,
                      getattr(item, bone_name, '')))
    return ConstraintState(constraint.name, constraint.type, _settings(constraint), tuple(links))


def _ik_chain(owner, constraint):
    """Include every solved ancestor because IK can move joints above the constraint owner."""
    joint = owner if constraint.use_tail else owner.parent
    count = constraint.chain_count
    while joint is not None:
        yield joint
        if count == 1:
            break
        count = max(0, count - 1)
        joint = joint.parent


def _protected_bones(armature):
    """Keep controller names and any chain or ancestor a native IK solve relies on."""
    protected = {pb.name for pb in armature.pose.bones if Common.is_ik_fk_control_bone_name(pb.name)}
    for owner in armature.pose.bones:
        for constraint in owner.constraints:
            if constraint.type != 'IK':
                continue
            protected.add(owner.name)
            protected.update(joint.name for joint in _ik_chain(owner, constraint))
            for item, obj_name, bone_name, _ in _references(constraint):
                name = getattr(item, bone_name, '')
                if getattr(item, obj_name) == armature and name in armature.pose.bones:
                    protected.add(name)
    for name in tuple(protected):
        protected.update(parent.name for parent in armature.pose.bones[name].parent_recursive)
    return protected


def _control_constraint_signature(armature):
    """Capture all pose constraints in stack order because reordering affects evaluation."""
    return {pb.name: tuple(_constraint_signature(c) for c in pb.constraints)
            for pb in armature.pose.bones if pb.constraints}


def snapshot(armature):
    """Capture controller, bone and constraint signatures before the preserved path changes anything."""
    return ({bone.name: _bone_state(bone) for bone in armature.data.bones},
            _collection_state(armature), _protected_bones(armature),
            _control_constraint_signature(armature))


def _matches_rest(left, right):
    """Use a tight numerical tolerance so a coincident but reoriented bone is not a match."""
    return max(abs(a - b) for a, b in zip(left, right)) <= _REST_EPSILON


def _bone_name_map(armature, previous, protected):
    """Resolve a renamed endpoint only if exactly one unclaimed bone has the original bind pose."""
    current = {bone.name: _bone_state(bone) for bone in armature.data.bones}
    if len(current) != len(previous) or (protected - current.keys()):
        raise RuntimeError('Protected repair changed the size of the rig or removed an IK/FK control')
    remap = {name: name for name in previous.keys() & current.keys()}
    available = current.keys() - previous.keys()
    for missing in sorted(previous.keys() - current.keys()):
        candidates = [name for name in available if _same_bind(previous[missing], current[name])]
        if len(candidates) != 1:
            raise RuntimeError(f'Cannot identify a unique rest-pose match for bone {missing!r}')
        remap[missing] = candidates[0]
        available.remove(candidates[0])
    for old_name, new_name in remap.items():
        old, new = previous[old_name], current[new_name]
        if (not _same_bind(old, new) or old.flags != new.flags
                or old.collections != new.collections or remap.get(old.parent) != new.parent):
            raise RuntimeError(f'Protected repair changed the bind pose, hierarchy or visibility of bone {old_name!r}')
    return remap


def _same_bind(left, right):
    """Include bone length because Blender's bind matrix omits the tail distance."""
    return abs(left.length - right.length) <= _REST_EPSILON and _matches_rest(left.rest, right.rest)


def _plan_constraints(armature, before, remap):
    """Reject unexpected stack edits before applying any target redirects or removing any constraints."""
    current = _control_constraint_signature(armature)
    if current.keys() != {remap[name] for name in before}:
        raise RuntimeError('Protected repair added or removed a constraint owner')
    expected = {}
    changes = []
    for old_owner, old_stack in before.items():
        owner = remap[old_owner]
        live = current[owner]
        if len(live) != len(old_stack):
            raise RuntimeError(f'Protected repair changed the length of {owner!r} constraint stack')
        expected[owner] = []
        for old, new, constraint in zip(old_stack, live, armature.pose.bones[owner].constraints):
            if (old.name, old.kind, old.settings) != (new.name, new.kind, new.settings):
                raise RuntimeError(f'Protected repair changed {owner!r} constraint {old.name!r}')
            if len(old.links) != len(new.links):
                raise RuntimeError(f'Protected repair changed {owner!r} constraint {old.name!r} target count')
            mapped = []
            for (item, object_name, bone_name, _), (old_id, old_name), new_link in zip(
                    _references(constraint), old.links, new.links):
                target = getattr(item, object_name)
                new_name = remap.get(old_name, old_name) if target == armature else old_name
                if new_link not in ((old_id, old_name), (old_id, new_name)):
                    raise RuntimeError(f'Protected repair changed an unrelated target of {owner!r} {old.name!r}')
                if new_name != old_name:
                    changes.append((item, bone_name, new_name))
                mapped.append((old_id, new_name))
            expected[owner].append(ConstraintState(old.name, old.kind, old.settings, tuple(mapped)))
    return expected, changes


def _reachable(graph, node, sought):
    """Make cycle detection iterative so a long imported bone chain cannot overflow the stack."""
    stack, seen = [node], set()
    while stack:
        current = stack.pop()
        if current in sought:
            return True
        if current not in seen:
            seen.add(current)
            stack.extend(graph[current])
    return False


def _local_targets(armature, owner, constraint, view_layer):
    """Distinguish actual broken references from valid targetless IK and dormant custom spaces."""
    local = set()
    for item, object_name, bone_name, active in _references(constraint):
        if object_name == 'space_object':
            active = constraint.owner_space == 'CUSTOM' or constraint.target_space == 'CUSTOM'
        if not active:
            continue
        target = getattr(item, object_name)
        name = getattr(item, bone_name, '')
        required = (item != constraint or (object_name == 'target' and constraint.type in _NEEDS_TARGET)
                    or object_name == 'space_object' or name)
        if target is None:
            if required:
                return set(), 'missing target object'
            continue
        if target.type == 'ARMATURE' and name and name not in target.data.bones:
            return set(), 'missing target bone'
        if target == armature and name:
            if name == owner.name:
                return set(), 'self-reference'
            local.add(name)
    # Blender clears a self-reference set through RNA and flags that constraint invalid.
    # Only trust its evaluation flag for known target-driven constraints in this layer.
    target = getattr(constraint, 'target', None)
    if (not constraint.is_valid and not constraint.mute and constraint.influence > 0.0
            and armature.data.pose_position == 'POSE' and constraint.type in _NEEDS_TARGET
            and target and target.name in view_layer.objects):
        return set(), 'invalid evaluated target'
    return local, None


def _invalid_constraints(armature, view_layer):
    """Identify bad links individually and stop a dependency loop at the edge that closes it."""
    graph = {pb.name: {pb.parent.name} if pb.parent else set() for pb in armature.pose.bones}
    dropped = []
    for owner in armature.pose.bones:
        for constraint in owner.constraints:
            targets, problem = _local_targets(armature, owner, constraint, view_layer)
            if problem is None and targets and not constraint.mute and constraint.influence != 0.0:
                if constraint.type == 'IK':
                    affected = {joint.name for joint in _ik_chain(owner, constraint)}
                else:
                    affected = {owner.name}
                if any(_reachable(graph, target, affected) for target in targets):
                    problem = 'dependency cycle'
                else:
                    for bone_name in affected:
                        graph[bone_name].update(targets)
            if problem is not None:
                dropped.append((owner.name, constraint.name, problem))
    return dropped


def _helper_attachments(armature):
    """Find coincident, unconstrained auxiliaries that can follow IK without changing the current pose."""
    if armature.data.pose_position != 'POSE':
        return []
    joints = {}
    protected = _protected_bones(armature)
    for owner in armature.pose.bones:
        if owner.constraints:
            protected.add(owner.name)
        for c in owner.constraints:
            for item, object_name, bone_name, _ in _references(c):
                name = getattr(item, bone_name, '')
                if getattr(item, object_name) == armature and name in armature.pose.bones:
                    protected.add(name)
            if c.type == 'IK' and c.target and c.is_valid and not c.mute and c.influence > 0.0:
                joints.update((joint.name, joint) for joint in _ik_chain(owner, c))
    for name in tuple(protected):
        protected.update(parent.name for parent in armature.pose.bones[name].parent_recursive)

    result = []
    for helper in armature.pose.bones:
        if helper.name in protected or not _HELPER_NAME.search(helper.name):
            continue
        if helper.name.lower().startswith(('_dummy_', '_shadow_')):
            continue
        candidates = [joint for joint in joints.values()
                      if (armature.matrix_world.to_3x3() @ (helper.bone.head_local - joint.bone.head_local)).length
                      <= _HELPER_EPSILON]
        if len(candidates) != 1:
            continue
        joint = candidates[0]
        if joint in helper.parent_recursive or helper in joint.parent_recursive:
            continue
        predicted = helper.bone.convert_local_to_pose(helper.matrix_basis, helper.bone.matrix_local,
                                                      parent_matrix=joint.matrix,
                                                      parent_matrix_local=joint.bone.matrix_local)
        if _matches_rest(_matrix_values(armature.matrix_world @ predicted),
                         _matrix_values(armature.matrix_world @ helper.matrix)):
            result.append((helper.name, joint.name))
    return result


def _apply_helper_attachments(armature, plan):
    """Reparent only the proven helpers, leaving the native IK/FK chains and bind matrices intact."""
    if not plan:
        return
    previous_mode = armature.mode
    Common.set_active(armature)
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        bones = armature.data.edit_bones
        for helper_name, joint_name in plan:
            helper = bones[helper_name]
            helper.use_connect = False
            helper.parent = bones[joint_name]
    finally:
        bpy.ops.object.mode_set(mode=previous_mode)


def finish(context, armature, state, *, attach_helpers):
    """Validate the preserved rig and repair just its provably stale or invalid links."""
    previous, collections, protected, signatures = state
    if collections != _collection_state(armature):
        raise RuntimeError('Protected repair changed the bone collections')
    remap = _bone_name_map(armature, previous, protected)
    expected, redirects = _plan_constraints(armature, signatures, remap)
    for item, bone_name, name in redirects:
        setattr(item, bone_name, name)
    context.view_layer.update()
    dropped = _invalid_constraints(armature, context.view_layer)
    reasons = Counter()
    for owner, name, reason in dropped:
        stack = armature.pose.bones[owner].constraints
        stack.remove(stack[name])
        expected[owner] = [entry for entry in expected[owner] if entry.name != name]
        reasons[reason] += 1
        print(f'CATS preserve: removed {owner!r} constraint {name!r} ({reason})')

    context.view_layer.update()
    helpers = _helper_attachments(armature) if attach_helpers else []
    _apply_helper_attachments(armature, helpers)
    if _control_constraint_signature(armature) != {owner: tuple(stack) for owner, stack in expected.items() if stack}:
        raise RuntimeError('Protected repair failed to preserve the expected constraint signatures')
    total = sum(len(stack) for stack in signatures.values())
    details = ', '.join(f'{reason}: {count}' for reason, count in sorted(reasons.items())) or 'no failures'
    print(f'Preserved {total - len(dropped)}/{total} constraints, redirected {len(redirects)}, '
          f'dropped {len(dropped)} ({details})')
    print(f'CATS preserve: attached {len(helpers)} auxiliary bone(s) to IK joints')
    return {'preserved': total - len(dropped), 'redirected': len(redirects),
            'dropped': dict(reasons), 'helpers': helpers}
