"""Add reversible Blender animation controls without editing the imported bind skeleton or weights."""
import json
import re
from math import cos, pi, sin

import bpy
from mathutils import Matrix, Vector

from . import animation_expressions, animation_gaze, animation_structure, bone_axis_display, bone_axis_repair, common as Common
from .register import register_wrap
from .translations import t

_TAG = 'cats_animation_controls'
_ROOT = 'CATS_CTRL_Root'
_COLLECTIONS = ('CATS Controls · FK', 'CATS Controls · IK', 'CATS Controls · Mechanism',
                'CATS Controls · Accessories', 'CATS Controls · Face', 'CATS Controls · Eyes',
                'CATS Controls · Expressions')
_SEARCH_ITEM_CACHE = {}


def _roles():
    """Identify primary joints separately so weighted accessories cannot be mistaken for the main humanoid chain."""
    roles = ['Hips', 'Spine', 'Chest', 'Upper Chest', 'Neck', 'Head']
    for side in ('Left', 'Right'):
        roles.extend('%s %s' % (side, part) for part in
                     ('shoulder', 'arm', 'elbow', 'wrist', 'leg', 'knee', 'ankle', 'toe'))
        roles.extend('%s%d_%s' % (finger, index, side[0])
                     for finger, first in bone_axis_repair._FINGERS for index in range(first, first + 3))
    return roles


def _limbs(named):
    """Require verified joint ancestry, allowing intermediary helpers without guessing a different limb."""
    result = {}
    for side in ('Left', 'Right'):
        for kind, parts in (('arm', ('arm', 'elbow', 'wrist')), ('leg', ('leg', 'knee', 'ankle'))):
            chain = [named.get('%s %s' % (side, part)) for part in parts]
            if any(bone is None for bone in chain):
                continue
            if chain[0] not in chain[1].parent_recursive or chain[1] not in chain[2].parent_recursive:
                continue
            if min((chain[i + 1].head_local - chain[i].head_local).length for i in (0, 1)) < 1e-5:
                continue
            result[kind + '.' + side[0]] = [bone.name for bone in chain]
    return result


def _control_sources(rig, named):
    """Cover retained weighted helpers as well as humanoid joints because a primary-only rig cannot animate accessories."""
    primary = {named[role].name for role in _roles() if role in named}
    structure = animation_structure.plan(rig, primary)
    weighted = set(structure['weighted'])
    eyes = animation_gaze.eye_pair(rig, named, weighted)
    selected = primary | set(structure['extensions']) | set(eyes.values())
    gaze = animation_gaze.plan(rig, named, weighted)
    print('Animation coverage: %d primary, %d retained helper/face control(s), %d weighted bone(s) covered.'
          % (len(primary), len(selected - primary), len(selected.intersection(weighted))))
    return selected, primary, gaze, structure


def _control_parent(bone, selected, primary, fk_names):
    """Build the primary FK backbone first while extension branches and fingers follow the final IK/FK joint."""
    parent = bone.parent
    if parent is None or not any(b.name in selected for b in bone.parent_recursive):
        return _ROOT
    role = bone_axis_repair.canonical_axis_joint(parent.name)
    if bone.name in primary and parent.name in primary and role not in {
            'Left wrist', 'Right wrist', 'Left ankle', 'Right ankle'}:
        return fk_names[parent.name]
    return parent.name


def _control_category(source, primary):
    """Keep unknown head attachments with accessories; head ancestry alone does not make a hair ornament facial anatomy."""
    if source in primary:
        return 0
    return 4 if re.search(r'eye|brow|mouth|jaw|tongue|teeth|lip|face|目|口|舌|歯|眉|顔', source, re.IGNORECASE) else 3


def _limb_visibility(rig, manifest):
    """Hide inactive handles with driven pose visibility because a visible but inactive IK box looks broken."""
    manifest['visibility_drivers'] = []
    for limb in manifest['limbs'].values():
        for name, expression in [(n, 'ik >= 0.5') for n in limb['fk']] + [
                (limb['target'], 'ik < 0.5'), (limb['pole'], 'ik < 0.5')]:
            driver = rig.pose.bones[name].driver_add('hide').driver
            driver.type, driver.expression = 'SCRIPTED', expression
            variable = driver.variables.new()
            variable.name, variable.type = 'ik', 'SINGLE_PROP'
            variable.targets[0].id = rig
            variable.targets[0].data_path = 'pose.bones[%s][%s]' % (json.dumps(_ROOT), json.dumps(limb['property']))
            manifest['visibility_drivers'].append(name)
    print('Animation visibility: bound %d active-mode handle visibility driver(s).' % len(manifest['visibility_drivers']))


def _upgrade_generated(rig, manifest):
    """Replace only an unanimated CATS v1 layer; refusing authored edits avoids silently losing a user's animation."""
    for data in (rig, rig.data):
        animation = data.animation_data
        if animation and (animation.action or animation.nla_tracks):
            raise ValueError('旧版控制器已有动画，请先保留该项目并烘焙动画；不能自动重建并丢弃关键帧。')
    created = set(manifest['created'])
    owned_constraints = {(limb['mechanism'][1], 'CATS IK solver', 'IK')
                         for limb in manifest['limbs'].values()} | {
                         (limb['outputs'][2], 'CATS IK hand/foot rotation', 'COPY_ROTATION')
                         for limb in manifest['limbs'].values()}
    if manifest.get('gaze'):
        owned_constraints.update((e['aim'], 'CATS Eye aim', 'DAMPED_TRACK')
                                 for e in manifest['gaze']['eyes'].values())
    for pose in rig.pose.bones:
        if pose.name not in created and any(c.name not in {'CATS FK control', 'CATS IK blend'} for c in pose.constraints):
            raise ValueError('旧版控制器已附加自定义约束，停止自动重建：' + pose.name)
        allowed = {v['property'] for v in manifest['limbs'].values()} if pose.name == manifest['root'] else set()
        if pose.name in created and set(pose.keys()) - allowed:
            raise ValueError('旧版控制器已有自定义属性，停止自动重建：' + pose.name)
        if pose.name in created and any((pose.name, c.name, c.type) not in owned_constraints for c in pose.constraints):
            raise ValueError('旧版控制器已有自定义约束，停止自动重建：' + pose.name)
    if rig.animation_data:
        owned = {rig.pose.bones[n].constraints['CATS IK blend'].path_from_id('influence')
                 for limb in manifest['limbs'].values() for n in limb['source']}
        owned.update(rig.pose.bones[n].path_from_id('hide') for n in manifest.get('visibility_drivers', []))
        if any(driver.data_path not in owned for driver in rig.animation_data.drivers):
            raise ValueError('旧版控制器已有自定义驱动器，停止自动重建以保留绑定。')
    remove(rig)
    print('Animation upgrade: removed %d CATS v1 control bone(s); preserved current source pose and weights.' % len(created))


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
    elif kind == 'FACE':
        vertices = [(-1,0,-1),(1,0,-1),(1,0,1),(-1,0,1),
                    (-.7,0,.5),(.7,0,.5),(-.7,0,0),(.7,0,0),(-.7,0,-.5),(.7,0,-.5)]
        edges = [(0,1),(1,2),(2,3),(3,0),(4,5),(6,7),(8,9)]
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
    upgrading = False
    upgrade_workflow = None
    if _TAG in rig:
        manifest = json.loads(rig[_TAG])
        missing = set(manifest['created']) - set(rig.data.bones.keys())
        if missing:
            raise ValueError('Generated controller bones are missing: ' + ', '.join(sorted(missing)))
        if manifest.get('version', 1) < 3:
            upgrade_workflow = manifest.get('workflow')
            _upgrade_generated(rig, manifest)
            upgrading = True
        else:
            print('Animation controls: reused %d bone(s), %d IK/FK limb(s); created 0.' %
                  (len(manifest['created']), len(manifest['limbs'])))
            return manifest
    if not upgrading and bone_axis_repair.has_authored_pose(rig):
        constraints = sum(len(bone.constraints) for bone in rig.pose.bones)
        print('Animation controls: kept authored rig; %d bone(s), %d constraint(s); created 0.' %
              (len(rig.data.bones), constraints))
        return None
    named = bone_axis_repair._named_bones(rig.data.bones)
    selected, primary, gaze, structure = _control_sources(rig, named)
    expressions = animation_expressions.plan(rig, named)
    limbs = _limbs(named)
    if not limbs:
        print('Animation controls: created 0; no verified two-segment humanoid limb chain.')
        return None
    originals = [(bone.name, bone.matrix_local.copy(), bone.length,
                  bone.parent.name if bone.parent else None) for group in (primary, selected - primary)
                 for bone in rig.data.bones if bone.name in group]
    source_matrices = _snapshot(rig)
    display_directions = bone_axis_display._display_targets(rig.data.bones)
    height = max(max(bone.head_local[axis] for bone in rig.data.bones)
                 - min(bone.head_local[axis] for bone in rig.data.bones) for axis in range(3))
    scale = max(height * .025, .01)
    fk_names = {name: 'CATS_FK_' + name for name in selected}
    planned = {_ROOT, *fk_names.values()} | animation_gaze.names(gaze)
    if expressions:
        planned.add(expressions['controller'])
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
    for name, _, _, parent in originals:
        bones[fk_names[name]].parent = bones[_control_parent(rig.data.bones[name], selected, primary, fk_names)]
    manifest = {'version': 3, 'root': _ROOT, 'created': sorted(planned), 'limbs': {}, 'fk': fk_names,
                'primary': sorted(primary), 'gaze': gaze, 'structure': structure, 'expressions': expressions,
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
    animation_gaze.build(bones, gaze, fk_names, _new_bone, scale)
    animation_expressions.build(bones, expressions, _new_bone, scale)
    Common.switch('OBJECT')
    collections = [rig.data.collections.new(name) for name in _COLLECTIONS]
    manifest['collections'] = [c.name for c in collections]
    primary_controls = {fk_names[n] for n in primary}
    for name in manifest['created']:
        bone = rig.data.bones[name]
        category = 0 if name.startswith('CATS_FK_') else 2 if name.startswith(('CATS_MCH_', 'CATS_Out_')) else 1
        if name.startswith('CATS_Gaze'):
            category = 5
        elif expressions and name == expressions['controller']:
            category = 6
        elif name.startswith('CATS_FK_') and name not in primary_controls:
            category = _control_category(name[len('CATS_FK_'):], primary)
        for collection in tuple(bone.collections):
            collection.unassign(bone)
        collections[category].assign(bone)
        if category != 2:
            pose = rig.pose.bones[name]
            pose.custom_shape = _shape('FK' if category in (0, 3, 4) else 'IK')
            pose.use_custom_shape_bone_size = False
            pose.custom_shape_scale_xyz = (scale * (.28 if category in (3, 4) else 1 if category == 0 else 1.4),) * 3
    collections[2].is_visible = False
    # The initial workspace shows the simple body backbone. Complete branches
    # remain selectable through their category switches or the search popup.
    collections[3].is_visible = collections[4].is_visible = False
    _style_fk_controls(rig, fk_names, display_directions, scale)
    _style_controller_roles(rig, manifest, scale)
    animation_gaze.bind(rig, gaze, _shape, scale)
    animation_expressions.bind(rig, expressions, _shape, scale)
    for bone in rig.data.bones:
        if bone.name in selected:
            _set_pose_matrix(rig, fk_names[bone.name], source_matrices[bone.name])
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
    _limb_visibility(rig, manifest)
    rig[_TAG] = json.dumps(manifest, ensure_ascii=False)
    for key in manifest['limbs']:
        switch(rig, key, 'IK')
    if upgrading and upgrade_workflow == 'SIMPLE_ANIMATION':
        # Earlier releases already fused source groups. New controls cannot
        # reconstruct those missing channels without the original asset.
        manifest['workflow'], manifest['deform_bones'] = 'BASE_EXTENSIONS', len(source_matrices)
        manifest['legacy_reduced_source'] = True
        prepare_animation_view(rig, manifest)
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


def _select_active_limb_handle(rig, limb, mode):
    """Move selection off the now-hidden handle so the next G/R operation cannot edit an inactive controller."""
    active = rig.data.bones.active
    if active is None:
        return
    prior = active.name
    if mode == 'IK' and prior in limb['fk']:
        target = limb['target']
    elif mode == 'FK' and prior in {limb['target'], limb['pole']}:
        target = limb['fk'][2 if prior == limb['target'] else 1]
    else:
        return
    for pose in rig.pose.bones:
        pose.select = pose.name == target
    rig.data.bones.active = rig.data.bones[target]
    print('Animation selection: redirected 1 inactive %s handle selection to %s.' % (mode, target))


def remove(rig):
    """Remove only this generator's control layer; refuse removal if users have bound new geometry to it."""
    manifest = json.loads(rig[_TAG])
    created = set(manifest['created'])
    animation_expressions.validate_removal(rig, manifest.get('expressions'))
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
    animation_expressions.unbind(rig, manifest.get('expressions'))
    for name in manifest.get('visibility_drivers', []):
        rig.pose.bones[name].driver_remove('hide')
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
        if collection.name in manifest.get('collections', _COLLECTIONS) and not collection.bones:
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
            prepare_animation_view(rig, manifest)
            Common.set_active(rig)
            Common.switch('POSE')
            self.report({'INFO'}, t('AnimationControls.generated') %
                        (len(manifest['created']), len(manifest['limbs'])))
            if manifest.get('legacy_reduced_source'):
                self.report({'WARNING'}, t('AnimationControls.legacy_reduced'))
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
        _select_active_limb_handle(rig, json.loads(rig[_TAG])['limbs'][self.limb], self.mode)
        return {'FINISHED'}


def _control_search_items(self, context):
    """Retain enum strings for Blender's callback lifetime and expose original branch names for searchable selection."""
    rig = Common.get_armature()
    if rig is None or _TAG not in rig:
        return []
    cache_key = rig.name, rig[_TAG]
    if cache_key not in _SEARCH_ITEM_CACHE:
        manifest = json.loads(rig[_TAG])
        rows = [(n, n, manifest['fk'][n]) for n in sorted(manifest['fk'])]
        if manifest.get('expressions'):
            rows.insert(0, ('@EXPRESSIONS', t('AnimationControls.expressions'), ''))
        _SEARCH_ITEM_CACHE[cache_key] = rows
    return _SEARCH_ITEM_CACHE[cache_key]


@register_wrap
class SelectControl(bpy.types.Operator):
    """Find hair, clothes, facial and base controls without selecting through overlapping bone widgets."""
    bl_idname = 'cats_armature.select_animation_control'
    bl_label = t('AnimationControls.search')
    bl_description = t('AnimationControls.search_desc')
    bl_property = 'source'
    bl_options = {'REGISTER', 'UNDO'}
    source: bpy.props.EnumProperty(items=_control_search_items)

    @classmethod
    def poll(cls, context):
        """Limit selection to this generator's known layer rather than searching an authored rig's hidden internals."""
        rig = Common.get_armature()
        return rig is not None and _TAG in rig and rig.mode != 'EDIT'

    def invoke(self, context, event):
        """Use a native searchable list because complete animation branches can contain hundreds of controls."""
        if self.properties.is_property_set('source'):
            return self.execute(context)
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        """Reveal the selected control's category while leaving its transforms and the deform layer untouched."""
        rig = Common.get_armature()
        manifest = json.loads(rig[_TAG])
        expressions = manifest.get('expressions')
        name = (expressions['controller'] if expressions else None) if self.source == '@EXPRESSIONS' else manifest['fk'].get(self.source)
        if name is None:
            return {'CANCELLED'}
        for key, limb in manifest['limbs'].items():
            if self.source in limb['source'] and rig.pose.bones[manifest['root']][limb['property']] >= .5:
                if self.source == limb['source'][2]:
                    name = limb['target']
                else:
                    switch(rig, key, 'FK')
        Common.set_active(rig)
        Common.switch('POSE')
        for pose in rig.pose.bones:
            pose.select = pose.name == name
        for collection in rig.data.bones[name].collections:
            collection.is_visible = True
        rig.data.bones.active = rig.data.bones[name]
        print('Animation selection: selected 1 %s control; changed 0 source transforms.' % self.source)
        return {'FINISHED'}


@register_wrap
class SelectGaze(bpy.types.Operator):
    """Expose eye targets directly because small overlapping face handles are difficult to locate in a dense rig."""
    bl_idname = 'cats_armature.select_gaze'
    bl_label = t('AnimationControls.select_gaze')
    bl_description = t('AnimationControls.select_gaze_desc')
    bl_options = {'REGISTER', 'UNDO'}
    target: bpy.props.EnumProperty(items=(('BOTH', 'Both', ''), ('L', 'Left', ''), ('R', 'Right', '')))

    @classmethod
    def poll(cls, context):
        """Offer selection only for a generated rig so authored eye controls remain under their own rig UI."""
        rig = Common.get_armature()
        return rig is not None and _TAG in rig and rig.mode != 'EDIT'

    def execute(self, context):
        """Select one real target and reveal its own collection without changing the pose or source bone visibility."""
        rig = Common.get_armature()
        gaze = json.loads(rig[_TAG]).get('gaze')
        if not gaze:
            self.report({'WARNING'}, t('AnimationControls.no_gaze'))
            return {'CANCELLED'}
        name = gaze['master'] if self.target == 'BOTH' else gaze['eyes'][self.target]['target']
        Common.set_active(rig)
        Common.switch('POSE')
        for pose in rig.pose.bones:
            pose.select = pose.name == name
        for collection in rig.data.bones[name].collections:
            collection.is_visible = True
        rig.data.bones.active = rig.data.bones[name]
        print('Animation gaze: selected 1 %s target; changed 0 pose channels.' % self.target)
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
