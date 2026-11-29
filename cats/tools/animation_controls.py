"""Add reversible Blender animation controls without editing the imported bind skeleton or weights."""
import json
from math import cos, pi, sin

import bpy
from mathutils import Matrix, Vector

from . import bone_axis_display, bone_axis_repair, common as Common
from .register import register_wrap
from .translations import t

_TAG = 'cats_animation_controls'
_ROOT = 'CATS_CTRL_Root'
_COLLECTIONS = ('CATS Controls · FK', 'CATS Controls · IK', 'CATS Controls · Mechanism')


def _roles():
    """Limit generation to recognized human joints so sockets and similarly named helpers are not rebuilt."""
    roles = ['Hips', 'Spine', 'Chest', 'Upper Chest', 'Neck', 'Head']
    for side in ('Left', 'Right'):
        roles.extend('%s %s' % (side, part) for part in
                     ('shoulder', 'arm', 'elbow', 'wrist', 'leg', 'knee', 'ankle', 'toe'))
        roles.extend('%s%d_%s' % (finger, index, side[0])
                     for finger, first in bone_axis_repair._FINGERS for index in range(first, first + 3))
    return roles


def _limbs(named):
    """Require a real two-segment parent chain because a guessed IK chain can move unrelated bones."""
    result = {}
    for side in ('Left', 'Right'):
        for kind, parts in (('arm', ('arm', 'elbow', 'wrist')), ('leg', ('leg', 'knee', 'ankle'))):
            chain = [named.get('%s %s' % (side, part)) for part in parts]
            if any(bone is None for bone in chain):
                continue
            if chain[1].parent != chain[0] or chain[2].parent != chain[1]:
                continue
            if min((chain[i + 1].head_local - chain[i].head_local).length for i in (0, 1)) < 1e-5:
                continue
            result[kind + '.' + side[0]] = [bone.name for bone in chain]
    return result


def _shape(kind):
    """Keep shared controller wire shapes unlinked so no model vertices or export objects are added."""
    marker = 'cats_animation_shape'
    existing = next((obj for obj in bpy.data.objects if obj.get(marker) == kind), None)
    if existing:
        return existing
    if kind == 'ROOT':
        vertices = [((1.0 if i % 4 == 0 else .82) * cos(i * pi / 16),
                     (1.0 if i % 4 == 0 else .82) * sin(i * pi / 16), 0) for i in range(32)]
        edges = [(i, (i + 1) % 32) for i in range(32)]
    elif kind == 'POLE':
        vertices = [(0, 0, 1), (1, 0, 0), (0, 0, -1), (-1, 0, 0)]
        edges = [(i, (i + 1) % 4) for i in range(4)]
    elif kind == 'IK':
        vertices = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
        edges = [(i, j) for i, a in enumerate(vertices) for j, b in enumerate(vertices)
                 if j > i and sum(x != y for x, y in zip(a, b)) == 1]
    else:
        vertices = [(cos(i * pi / 8), 0, sin(i * pi / 8)) for i in range(16)]
        edges = [(i, (i + 1) % 16) for i in range(16)]
    mesh = bpy.data.meshes.new('CATS %s Control Shape' % kind)
    mesh.from_pydata(vertices, edges, [])
    obj = bpy.data.objects.new(mesh.name, mesh)
    obj[marker] = kind
    return obj


def _new_bone(bones, name, matrix, length, parent=None):
    """Create only non-deforming controls; existing rest matrices and vertex groups remain untouched."""
    bone = bones.new(name)
    # A newly allocated EditBone has zero length; establish an axis before
    # assigning its rotation matrix or Blender discards that orientation.
    bone.length = max(length, 1e-4)
    bone.matrix = matrix
    bone.use_deform = False
    bone.parent = bones.get(parent) if parent else None
    return bone


def _constraint(owner, kind, rig, target, label):
    """Use armature pose space so moving or scaling the avatar object cannot double-transform a control."""
    constraint = owner.constraints.new(kind)
    constraint.name = 'CATS ' + label
    constraint.target, constraint.subtarget = rig, target
    constraint.owner_space = constraint.target_space = 'POSE'
    return constraint


def _style_fk_controls(rig, fk_names, directions, scale):
    """Size finger rings from actual joint spacing and align their display without rewriting game bind axes."""
    styled = 0
    for source, target in fk_names.items():
        direction = directions.get(source)
        if direction is None or direction.length < 1e-5:
            continue
        pose = rig.pose.bones[target]
        local = rig.data.bones[target].matrix_local.to_quaternion().inverted() @ direction.normalized()
        pose.custom_shape_rotation_euler = Vector((0, 1, 0)).rotation_difference(local).to_euler()
        radius = min(scale, max(direction.length * .35, scale * .12))
        pose.custom_shape_scale_xyz = (radius,) * 3
        styled += 1
    print('Animation control display: aligned and sized %d FK handle(s).' % styled)


def _style_controller_roles(rig, manifest, scale):
    """Distinguish master, FK rings, IK handles and poles so beginners can select the intended control."""
    for source, name in manifest['fk'].items():
        role = bone_axis_repair.canonical_axis_joint(source)
        side = 'L' if role.startswith('Left ') or role.endswith('_L') else 'R' if role.startswith('Right ') or role.endswith('_R') else ''
        rig.pose.bones[name].color.palette = {'L': 'THEME04', 'R': 'THEME03'}.get(side, 'THEME09')
    root = rig.pose.bones[manifest['root']]
    root.custom_shape = _shape('ROOT')
    root.custom_shape_scale_xyz = (scale * 6,) * 3
    root.color.palette = 'THEME09'
    named = bone_axis_repair._named_bones(rig.data.bones)
    if 'Hips' in named and 'Neck' in named:
        up = named['Neck'].head_local - named['Hips'].head_local
        if up.length > 1e-5:
            # FBX armature-local up need not be Blender world Z. Orient only
            # the widget so the ground master is horizontal in either system.
            local = root.bone.matrix_local.to_quaternion().inverted() @ up.normalized()
            root.custom_shape_rotation_euler = Vector((0, 0, 1)).rotation_difference(local).to_euler()
    for key, limb in manifest['limbs'].items():
        palette = 'THEME04' if key.endswith('.L') else 'THEME03'
        target = rig.pose.bones[limb['target']]
        pole = rig.pose.bones[limb['pole']]
        target.color.palette = pole.color.palette = palette
        pole.custom_shape = _shape('POLE')
        pole.custom_shape_scale_xyz = (scale * .65,) * 3
    print('Animation widgets: styled %d FK ring(s), %d IK box(es), %d pole diamond(s), 1 ground master.'
          % (len(manifest['fk']), len(manifest['limbs']), len(manifest['limbs'])))


def prepare_animation_view(rig, manifest):
    """Separate deform bones from selectable handles because overlapping imported bones obscure simple animation."""
    created = set(manifest['created'])
    if 'deform_collection' not in manifest:
        originals = [bone for bone in rig.data.bones if bone.name not in created]
        manifest['source_collections'] = {bone.name: [c.name for c in bone.collections] for bone in originals}
        collection = rig.data.collections.new('CATS Animation · Deform')
        manifest['deform_collection'] = collection.name
        for bone in originals:
            for prior in tuple(bone.collections):
                prior.unassign(bone)
            collection.assign(bone)
        collection.is_visible = False
        print('Animation view: grouped %d deform bone(s); 0 bind transforms or weights changed.' % len(originals))
    for pose in rig.pose.bones:
        pose.select = pose.name == manifest['root']
    rig.data.bones.active = rig.data.bones[manifest['root']]
    rig[_TAG] = json.dumps(manifest, ensure_ascii=False)


def _restore_deform_collections(rig, manifest):
    """Restore only recorded membership so removing controllers also restores the editable simple skeleton."""
    collection = rig.data.collections_all.get(manifest.get('deform_collection', ''))
    restored = 0
    for name, names in manifest.get('source_collections', {}).items():
        bone = rig.data.bones.get(name)
        if bone is None:
            continue
        if collection:
            collection.unassign(bone)
        for prior_name in names:
            prior = rig.data.collections_all.get(prior_name)
            if prior is None:
                prior = rig.data.collections.new(prior_name)
            prior.assign(bone)
        restored += 1
    if collection:
        if not collection.bones:
            rig.data.collections.remove(collection)
        else:
            collection.is_visible = True
    print('Animation view: restored %d source bone collection membership(s).' % restored)


def _pole_position(points, fallback):
    """Place the pole in the authored bend plane; a straight limb uses a stable torso-facing fallback."""
    start, middle, end = points
    axis = (end - start).normalized()
    bend = middle - start - axis * (middle - start).dot(axis)
    if bend.length < 1e-5:
        bend = fallback - axis * fallback.dot(axis)
    if bend.length < 1e-5:
        bend = axis.cross(Vector((1, 0, 0)))
    length = (middle - start).length + (end - middle).length
    return middle + bend.normalized() * length


def _snapshot(rig):
    """Freeze evaluated source transforms before adding constraints or changing an IK/FK switch."""
    bpy.context.view_layer.update()
    evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return {bone.name: bone.matrix.copy() for bone in evaluated.pose.bones}


def _set_pose_matrix(rig, name, matrix):
    """Flush each parent change before setting a child matrix so controller snapping does not accumulate offsets."""
    rig.pose.bones[name].matrix = matrix
    bpy.context.view_layer.update()


def _fit_pole(rig, limb, matrices):
    """Fit the pole roll against the authored elbow/knee so arbitrary game bind axes do not flip the limb."""
    constraint = rig.pose.bones[limb['mechanism'][1]].constraints['CATS IK solver']
    wanted = matrices[limb['source'][1]].translation
    best_angle, best_error = 0.0, float('inf')
    step = pi / 4
    for refinement in range(7):
        centre = best_angle
        for offset in range(-4, 5) if refinement == 0 else (-1, 0, 1):
            angle = (centre + offset * step + pi) % (2 * pi) - pi
            constraint.pole_angle = angle
            bpy.context.view_layer.update()
            evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
            actual = evaluated.pose.bones[limb['mechanism'][1]].head
            error = (actual - wanted).length_squared
            if error < best_error:
                best_angle, best_error = angle, error
        step *= .25
    constraint.pole_angle = best_angle
    bpy.context.view_layer.update()


def generate(rig):
    """Add a separate non-deforming control layer only when no authored rig or animation would be overridden."""
    if _TAG in rig:
        manifest = json.loads(rig[_TAG])
        missing = set(manifest['created']) - set(rig.data.bones.keys())
        if missing:
            raise ValueError('Generated controller bones are missing: ' + ', '.join(sorted(missing)))
        print('Animation controls: reused %d bone(s), %d IK/FK limb(s); created 0.' %
              (len(manifest['created']), len(manifest['limbs'])))
        return manifest
    if bone_axis_repair.has_authored_pose(rig):
        constraints = sum(len(bone.constraints) for bone in rig.pose.bones)
        print('Animation controls: kept authored rig; %d bone(s), %d constraint(s); created 0.' %
              (len(rig.data.bones), constraints))
        return None
    named = bone_axis_repair._named_bones(rig.data.bones)
    selected = {named[role].name for role in _roles() if role in named}
    limbs = _limbs(named)
    if not limbs:
        print('Animation controls: created 0; no verified two-segment humanoid limb chain.')
        return None
    originals = [(bone.name, bone.matrix_local.copy(), bone.length,
                  bone.parent.name if bone.parent else None) for bone in rig.data.bones if bone.name in selected]
    source_matrices = _snapshot(rig)
    display_directions = bone_axis_display._display_targets(rig.data.bones)
    height = max(max(bone.head_local[axis] for bone in rig.data.bones)
                 - min(bone.head_local[axis] for bone in rig.data.bones) for axis in range(3))
    scale = max(height * .025, .01)
    fk_names = {name: 'CATS_FK_' + name for name in selected}
    planned = {_ROOT, *fk_names.values()}
    for key in limbs:
        planned.update('CATS_%s_%s' % (kind, key) for kind in ('IK', 'Pole', 'MCH_A', 'MCH_B', 'Out_A', 'Out_B', 'Out_C'))
    collisions = planned.intersection(rig.data.bones.keys())
    if collisions:
        raise ValueError('Controller names already in use: ' + ', '.join(sorted(collisions)))
    mode = rig.mode
    Common.set_active(rig)
    Common.switch('EDIT')
    bones = rig.data.edit_bones
    _new_bone(bones, _ROOT, Matrix.Identity(4), scale * 4)
    for name, matrix, length, parent in originals:
        _new_bone(bones, fk_names[name], matrix, length)
    limb_ends = {chain[2] for chain in limbs.values()}
    for name, _, _, parent in originals:
        # Fingers and toes follow the final blended wrist/ankle, rather than
        # the inactive FK endpoint when that limb is currently driven by IK.
        control_parent = parent if parent in limb_ends else fk_names.get(parent, _ROOT)
        bones[fk_names[name]].parent = bones.get(control_parent) if parent else bones[_ROOT]
    manifest = {'version': 1, 'root': _ROOT, 'created': sorted(planned), 'limbs': {}, 'fk': fk_names,
                'show_custom_shapes': rig.data.show_bone_custom_shapes}
    for key, chain in limbs.items():
        targets = {kind: 'CATS_%s_%s' % (kind, key) for kind in ('IK', 'Pole', 'MCH_A', 'MCH_B', 'Out_A', 'Out_B', 'Out_C')}
        positions = [bones[name].head.copy() for name in chain]
        target = _new_bone(bones, targets['IK'], bones[chain[2]].matrix.copy(), scale * 2, _ROOT)
        pole_matrix = Matrix.Translation(_pole_position(positions, Vector((0, -1, 0))))
        _new_bone(bones, targets['Pole'], pole_matrix, scale, _ROOT)
        parent = bones[chain[0]].parent.name if bones[chain[0]].parent else _ROOT
        for index, kind in enumerate(('MCH_A', 'MCH_B')):
            bone = _new_bone(bones, targets[kind], Matrix.Identity(4), scale,
                             parent if index == 0 else targets['MCH_A'])
            bone.head, bone.tail = positions[index], positions[index + 1]
        for index, kind in enumerate(('Out_A', 'Out_B', 'Out_C')):
            _new_bone(bones, targets[kind], bones[chain[index]].matrix.copy(), bones[chain[index]].length,
                      targets['MCH_A'] if index == 0 else targets['MCH_B'])
        manifest['limbs'][key] = {'source': chain, 'fk': [fk_names[n] for n in chain],
                                  'target': target.name, 'pole': targets['Pole'],
                                  'mechanism': [targets['MCH_A'], targets['MCH_B']],
                                  'outputs': [targets['Out_A'], targets['Out_B'], targets['Out_C']],
                                  'property': 'ik_' + key.replace('.', '_')}
    Common.switch('OBJECT')
    collections = [rig.data.collections.new(name) for name in _COLLECTIONS]
    for name in manifest['created']:
        bone = rig.data.bones[name]
        category = 0 if name.startswith('CATS_FK_') else 2 if name.startswith(('CATS_MCH_', 'CATS_Out_')) else 1
        for collection in tuple(bone.collections):
            collection.unassign(bone)
        collections[category].assign(bone)
        if category != 2:
            pose = rig.pose.bones[name]
            pose.custom_shape = _shape('FK' if category == 0 else 'IK')
            pose.use_custom_shape_bone_size = False
            pose.custom_shape_scale_xyz = (scale if category == 0 else scale * 1.4,) * 3
    collections[2].is_visible = False
    _style_fk_controls(rig, fk_names, display_directions, scale)
    _style_controller_roles(rig, manifest, scale)
    for name in selected:
        _constraint(rig.pose.bones[name], 'COPY_TRANSFORMS', rig, fk_names[name], 'FK control')
    for key, limb in manifest['limbs'].items():
        solver = rig.pose.bones[limb['mechanism'][1]].constraints.new('IK')
        solver.name, solver.target, solver.subtarget = 'CATS IK solver', rig, limb['target']
        solver.pole_target, solver.pole_subtarget = rig, limb['pole']
        solver.chain_count, solver.use_tail, solver.use_stretch = 2, True, False
        _constraint(rig.pose.bones[limb['outputs'][2]], 'COPY_ROTATION', rig, limb['target'], 'IK hand/foot rotation')
        root = rig.pose.bones[_ROOT]
        root[limb['property']] = 0.0
        root.id_properties_ui(limb['property']).update(min=0.0, max=1.0,
                                                      description='0 = FK; 1 = IK. Use the snap switch buttons to avoid a pose jump.')
        for name, target in zip(limb['source'], limb['outputs']):
            constraint = _constraint(rig.pose.bones[name], 'COPY_TRANSFORMS', rig, target, 'IK blend')
            driver = constraint.driver_add('influence').driver
            driver.type = 'SUM'
            variable = driver.variables.new()
            variable.name, variable.type = 'ik', 'SINGLE_PROP'
            variable.targets[0].id = rig
            variable.targets[0].data_path = 'pose.bones[%s][%s]' % (json.dumps(_ROOT), json.dumps(limb['property']))
        _fit_pole(rig, limb, source_matrices)
    rig[_TAG] = json.dumps(manifest, ensure_ascii=False)
    rig.data.show_bone_custom_shapes = True
    Common.switch(mode)
    print('Animation controls: created %d non-deforming bone(s), %d FK control(s), %d IK/FK limb(s).'
          % (len(planned), len(selected), len(limbs)))
    return manifest


def switch(rig, key, mode):
    """Snap the destination controls before switching so IK/FK changes preserve the visible pose."""
    manifest = json.loads(rig[_TAG])
    limb = manifest['limbs'][key]
    matrices = _snapshot(rig)
    if mode == 'IK':
        _set_pose_matrix(rig, limb['target'], matrices[limb['source'][2]])
        pole = rig.pose.bones[limb['pole']].matrix.copy()
        pole.translation = _pole_position([matrices[n].translation for n in limb['source']], Vector((0, -1, 0)))
        _set_pose_matrix(rig, limb['pole'], pole)
        _fit_pole(rig, limb, matrices)
        # Nearly straight imported limbs leave the solver's roll weakly
        # determined. Snap output offsets too, or a tiny roll error becomes a
        # visible jump at distant weapon, sleeve and finger helper bones.
        for source, target in zip(limb['source'], limb['outputs']):
            _set_pose_matrix(rig, target, matrices[source])
    else:
        for source, target in zip(limb['source'], limb['fk']):
            _set_pose_matrix(rig, target, matrices[source])
    rig.pose.bones[_ROOT][limb['property']] = float(mode == 'IK')
    rig.update_tag()
    bpy.context.view_layer.update()
    print('Animation controls: snapped %d control(s), switched %s to %s.' %
          (5 if mode == 'IK' else 3, key, mode))


def remove(rig):
    """Remove only this generator's control layer; refuse removal if users have bound new geometry to it."""
    manifest = json.loads(rig[_TAG])
    created = set(manifest['created'])
    for bone in rig.data.bones:
        if bone.name not in created and bone.parent and bone.parent.name in created:
            raise ValueError('An original or user bone is now attached to generated controls: ' + bone.name)
    for obj in bpy.data.objects:
        if obj.parent == rig and obj.parent_type == 'BONE' and obj.parent_bone in created:
            raise ValueError('A user object is attached to generated control: ' + obj.name)
        if obj.type == 'MESH' and obj.find_armature() == rig:
            if created.intersection(Common.get_used_vertex_group_names(obj)):
                raise ValueError('Generated controls now carry user skin weights: ' + obj.name)
        owners = (obj, *obj.pose.bones) if obj.pose else (obj,)
        for owner in owners:
            if obj == rig and owner != obj and owner.name in created:
                continue
            for constraint in owner.constraints:
                generated = (obj == rig and owner != obj and owner.name in manifest['fk']
                             and constraint.name in {'CATS FK control', 'CATS IK blend'})
                if generated:
                    continue
                for target, subtarget in (('target', 'subtarget'), ('pole_target', 'pole_subtarget')):
                    if getattr(constraint, target, None) == rig and getattr(constraint, subtarget, '') in created:
                        raise ValueError('A user constraint references generated controls: ' + owner.name)
    root = rig.pose.bones[_ROOT]
    for limb in manifest['limbs'].values():
        if root[limb['property']] != 0:
            switch(rig, next(key for key, value in manifest['limbs'].items() if value == limb), 'FK')
    pose = _snapshot(rig)
    removed_constraints = 0
    for name in manifest['fk']:
        owner = rig.pose.bones[name]
        for constraint in tuple(owner.constraints):
            if constraint.name in {'CATS FK control', 'CATS IK blend'} and constraint.subtarget in created:
                if constraint.name == 'CATS IK blend':
                    constraint.driver_remove('influence')
                owner.constraints.remove(constraint)
                removed_constraints += 1
    mode = rig.mode
    Common.set_active(rig)
    Common.switch('EDIT')
    for name in created:
        rig.data.edit_bones.remove(rig.data.edit_bones[name])
    Common.switch('OBJECT')
    _restore_deform_collections(rig, manifest)
    # Keep the visible pose after deleting the controls. The original rig's
    # parent order is needed because each matrix assignment updates its children.
    for bone in rig.data.bones:
        if bone.name in pose:
            _set_pose_matrix(rig, bone.name, pose[bone.name])
    for collection in tuple(rig.data.collections_all):
        if collection.name in _COLLECTIONS and not collection.bones:
            rig.data.collections.remove(collection)
    del rig[_TAG]
    if not any(bone.custom_shape and bone.custom_shape.get('cats_visual_bone_axis') for bone in rig.pose.bones):
        rig.data.show_bone_custom_shapes = manifest['show_custom_shapes']
    Common.switch(mode)
    print('Animation controls: removed %d control bone(s), %d source constraint(s); kept %d source bone(s).'
          % (len(created), removed_constraints, len(rig.data.bones)))


@register_wrap
class GenerateControls(bpy.types.Operator):
    """Expose generation independently so an already repaired model needs no second repair pass."""
    bl_idname = 'cats_armature.generate_controls'
    bl_label = t('AnimationControls.generate')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        """Reject Edit Mode because generation needs stable pose and dependency graph data."""
        rig = Common.get_armature()
        return rig is not None and rig.mode != 'EDIT'

    def execute(self, context):
        """Generate once, preserve authored controllers, and leave generated handles ready to select."""
        rig = Common.get_armature()
        manifest = generate(rig)
        if manifest:
            Common.set_active(rig)
            Common.switch('POSE')
            self.report({'INFO'}, t('AnimationControls.generated') %
                        (len(manifest['created']), len(manifest['limbs'])))
        else:
            self.report({'INFO'}, t('AnimationControls.kept_authored'))
        return {'FINISHED'}


@register_wrap
class SwitchLimb(bpy.types.Operator):
    """Expose pose-preserving switches instead of asking users to blend unmatched controls manually."""
    bl_idname = 'cats_armature.switch_limb'
    bl_label = t('AnimationControls.switch')
    bl_options = {'REGISTER', 'UNDO'}
    limb: bpy.props.EnumProperty(items=tuple((key, t('AnimationControls.' + key), '')
                                            for key in ('arm.L', 'arm.R', 'leg.L', 'leg.R')))
    mode: bpy.props.EnumProperty(items=(('IK', 'IK', ''), ('FK', 'FK', '')))

    @classmethod
    def poll(cls, context):
        """Show switches only for an existing generated rig so authored rigs retain their own controls."""
        rig = Common.get_armature()
        return rig is not None and _TAG in rig and rig.mode != 'EDIT'

    def execute(self, context):
        """Apply one explicit limb change and keep the rest of the character's controls untouched."""
        rig = Common.get_armature()
        if self.limb not in json.loads(rig[_TAG])['limbs']:
            self.report({'WARNING'}, t('AnimationControls.missing_limb'))
            return {'CANCELLED'}
        switch(rig, self.limb, self.mode)
        return {'FINISHED'}


@register_wrap
class RemoveControls(bpy.types.Operator):
    """Make the generated layer removable after a saved project is reopened."""
    bl_idname = 'cats_armature.remove_controls'
    bl_label = t('AnimationControls.remove')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        """Only generated control rigs expose removal; authored control rigs are never selected."""
        rig = Common.get_armature()
        return rig is not None and _TAG in rig and rig.mode != 'EDIT'

    def execute(self, context):
        """Delete generator-owned data and preserve the final visible pose for continued editing."""
        remove(Common.get_armature())
        return {'FINISHED'}
