"""Aim recognized eye pivots through offset bones, preserving arbitrary imported eye bind frames."""
from mathutils import Vector
from .model_profile import vrm_humanoid_assignments


def eye_pair(rig, named, weighted):
    """Require exact eye roles and a Head ancestor so eyebrows or facial sockets cannot become eyeballs."""
    aliases = {
        'L': {'lefteye', 'left eye', 'eye_l', 'eye.l', 'eye01.l', 'skn_l_eye', 'bdy_l_eye', '左目', '目.l'},
        'R': {'righteye', 'right eye', 'eye_r', 'eye.r', 'eye01.r', 'skn_r_eye', 'bdy_r_eye', '右目', '目.r'},
    }
    native = vrm_humanoid_assignments(rig.data)
    head = named.get('Head')
    if head is None:
        return {}
    result = {}
    for side, role in (('L', 'leftEye'), ('R', 'rightEye')):
        candidates = [bone for bone in rig.data.bones if bone.name == native.get(role)
                      or bone.name.casefold() in aliases[side]]
        candidates = [bone for bone in candidates if head in bone.parent_recursive
                      and any(b.name in weighted for b in (bone, *bone.children_recursive))]
        if len(candidates) != 1:
            return {}
        result[side] = candidates[0].name
    return result


def plan(rig, named, weighted):
    """Infer forward only from corroborated eye/head geometry; game-local Y is not necessarily face-forward."""
    pair = eye_pair(rig, named, weighted)
    if len(pair) != 2 or any(role not in named for role in ('Hips', 'Neck', 'Head')):
        print('Animation gaze: recognized 0 complete eye pair(s); retained available FK controls.')
        return None
    left, right = [rig.data.bones[pair[side]].head_local.copy() for side in ('L', 'R')]
    up = named['Neck'].head_local - named['Hips'].head_local
    lateral = left - right
    if min(up.length, lateral.length) < 1e-5 or abs(up.normalized().dot(lateral.normalized())) > .3:
        print('Animation gaze: rejected 1 ambiguous eye plane; retained eye FK controls.')
        return None
    side = lateral.normalized()
    up = (up - side * up.dot(side)).normalized()
    centre = (left + right) * .5
    forward = centre - named['Head'].head_local
    forward -= up * forward.dot(up) + side * forward.dot(side)
    if forward.length < lateral.length * .05:
        print('Animation gaze: rejected 1 unverified forward axis; retained eye FK controls.')
        return None
    forward.normalize()
    distance = lateral.length * 5
    return {'master': 'CATS_Gaze', 'head': named['Head'].name, 'side': list(side),
            'forward': list(forward), 'distance': distance, 'centre': list(centre),
            'eyes': {key: {'source': source, 'target': 'CATS_Gaze_' + key,
                'aim': 'CATS_MCH_EyeAim_' + key, 'output': 'CATS_Out_Eye_' + key}
                for key, source in pair.items()},
            'driven': sorted({b.name for n in pair.values() for b in
                              (rig.data.bones[n], *rig.data.bones[n].children_recursive)})}


def names(gaze):
    """Reserve every gaze bone before editing so a name collision fails without a partial rig."""
    return {gaze['master'], *(entry[key] for entry in gaze['eyes'].values()
                             for key in ('target', 'aim', 'output'))} if gaze else set()


def build(bones, gaze, fk, new_bone, scale):
    """Use a forward-facing aim frame plus bind offset so rotating eyes never rewrites the source skeleton."""
    if not gaze:
        return
    forward = Vector(gaze['forward'])
    frame = Vector((0, 1, 0)).rotation_difference(forward).to_matrix().to_4x4()
    frame.translation = Vector(gaze['centre']) + forward * gaze['distance']
    new_bone(bones, gaze['master'], frame, scale, gaze['head'])
    for entry in gaze['eyes'].values():
        source = bones[entry['source']]
        aim = frame.copy()
        aim.translation = source.head
        new_bone(bones, entry['aim'], aim, scale, gaze['head'])
        new_bone(bones, entry['output'], source.matrix.copy(), source.length, entry['aim'])
        target = frame.copy()
        target.translation = source.head + forward * gaze['distance']
        new_bone(bones, entry['target'], target, scale, gaze['master'])
        bones[fk[entry['source']]].parent = bones[entry['output']]
    print('Animation gaze: built 2 offset eye pivots, 2 individual targets and 1 binocular target.')


def bind(rig, gaze, shape, scale):
    """Track with the mechanism's verified forward axis while leaving eye FK available as a local correction."""
    if not gaze:
        return
    for entry in gaze['eyes'].values():
        constraint = rig.pose.bones[entry['aim']].constraints.new('DAMPED_TRACK')
        constraint.name = 'CATS Eye aim'
        constraint.target, constraint.subtarget, constraint.track_axis = rig, entry['target'], 'TRACK_Y'
    for name in [gaze['master'], *(e['target'] for e in gaze['eyes'].values())]:
        pose = rig.pose.bones[name]
        pose.custom_shape = shape('FK')
        pose.use_custom_shape_bone_size = False
        pose.custom_shape_scale_xyz = (scale * (1.5 if name == gaze['master'] else .45),) * 3
        pose.color.palette = 'THEME02'
    print('Animation gaze: bound 2 valid tracking constraints; source weights and rest frames unchanged.')
