"""Run one Fix Model configuration on one model and audit the result thoroughly."""
import bpy, sys, os, json, builtins, traceback

_p = builtins.print


def print(*a, **k):
    k['flush'] = True
    _p(*a, **k)


argv = sys.argv[sys.argv.index('--') + 1:]
mode, target, scope, preserve, model_type, out_path = argv[:6]
preserve = preserve == '1'

MODELS_IMPORT = mode == 'import'

bpy.ops.preferences.addon_enable(module='cats')
import cats
from cats.tools import common as Common


def enable_optional_importers():
    """Enable the VRM / official mmd_tools extensions so those formats can be imported."""
    for module in ('bl_ext.blender_org.vrm', 'bl_ext.user_default.mmd_tools'):
        try:
            bpy.ops.preferences.addon_enable(module=module)
            print('enabled', module)
        except Exception as e:
            print('could not enable', module, ':', e)


def load():
    if MODELS_IMPORT:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if target.lower().endswith(('.vrm', '.pmx', '.pmd')):
            enable_optional_importers()
        bpy.ops.preferences.addon_enable(module='cats')
        bpy.ops.cats_importer.import_any_model(filepath=target)
    else:
        bpy.ops.wm.open_mainfile(filepath=target)
        bpy.ops.preferences.addon_enable(module='cats')


load()
sc = bpy.context.scene
sc.repair_model_scope = scope
sc.repair_model_type = model_type
sc.repair_preserve_ik = preserve
sc.repair_preserve_fk = preserve
sc.repair_preserve_constraints = preserve


# ----------------------------------------------------------------------------- audit
def chains(bones):
    pick = lambda *names: next((n for n in names if n in bones), None)
    upper = pick('Upper Chest', 'UpperChest')
    chest = pick('Chest')
    spine = pick('Spine')
    hips = pick('Hips')
    neck = pick('Neck')
    head = pick('Head')
    chest_top = upper or chest
    out = {
        'torso': [x for x in (hips, spine, chest, upper, neck, head) if x],
        'left arm': [x for x in (chest_top, pick('Left shoulder'), pick('Left arm'),
                                 pick('Left elbow'), pick('Left wrist')) if x],
        'right arm': [x for x in (chest_top, pick('Right shoulder'), pick('Right arm'),
                                  pick('Right elbow'), pick('Right wrist')) if x],
        'left leg': [x for x in (hips, pick('Left leg'), pick('Left knee'), pick('Left ankle'),
                                 pick('Left toe')) if x],
        'right leg': [x for x in (hips, pick('Right leg'), pick('Right knee'), pick('Right ankle'),
                                  pick('Right toe')) if x],
    }
    for side, wrist in (('L', pick('Left wrist')), ('R', pick('Right wrist'))):
        if not wrist:
            continue
        for finger in ('Thumb', 'IndexFinger', 'MiddleFinger', 'RingFinger', 'LittleFinger'):
            if finger == 'Thumb':
                names = ['Thumb0_' + side, 'Thumb1_' + side, 'Thumb2_' + side]
            else:
                names = [finger + str(i) + '_' + side for i in (1, 2, 3)]
            present = [x for x in names if x in bones]
            if present:
                out['%s %s' % (finger.lower(), side)] = [wrist] + present
    return out, {'hips': hips, 'head': head, 'neck': neck}


def audit(tag):
    res = {'tag': tag}
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    if not arms:
        res['error'] = 'no armature'
        return res
    # audit exactly the armature the repair ran on (a .blend can hold prop rigs as well)
    arm = AUDIT_ARMATURE if AUDIT_ARMATURE in arms else arms[0]
    bones = arm.data.bones
    names = set(b.name for b in bones)
    res['bones'] = len(names)
    res['bone_names'] = sorted(names)

    roots = sorted(b.name for b in bones if b.parent is None)
    res['roots'] = roots

    cycles = []
    for b in bones:
        seen, cur = set(), b
        while cur is not None:
            if cur.name in seen:
                cycles.append(b.name)
                break
            seen.add(cur.name)
            cur = cur.parent
    res['cycles'] = cycles

    reached = set()
    stack = [b for b in bones if b.parent is None]
    while stack:
        b = stack.pop()
        if b.name in reached:
            continue
        reached.add(b.name)
        stack.extend(b.children)
    res['unreachable'] = sorted(names - reached)

    exp, key = chains(names)
    problems = []
    for label, chain in exp.items():
        present = [n for n in chain if n in names]
        for i in range(1, len(present)):
            child, want = present[i], present[i - 1]
            actual = bones[child].parent.name if bones[child].parent else None
            if actual == want:
                continue
            # A bone *between* the two is correct (MMD keeps 上半身1 between Spine and Chest), so
            # walk up a few steps before calling the chain broken.
            walker = bones[child].parent
            steps = 0
            while walker is not None and steps < 3:
                if walker.name == want:
                    actual = want
                    break
                walker = walker.parent
                steps += 1
            if actual != want:
                problems.append('%s: %s->%s want %s' % (label, child, actual, want))
    res['chain_problems'] = problems

    # fingers attached to the wrist?
    finger_bad = []
    for side, wrist in (('L', 'Left wrist'), ('R', 'Right wrist')):
        if wrist not in names:
            continue
        for finger in ('Thumb', 'IndexFinger', 'MiddleFinger', 'RingFinger', 'LittleFinger'):
            root = 'Thumb0_' + side if finger == 'Thumb' else finger + '1_' + side
            if root in names:
                actual = bones[root].parent.name if bones[root].parent else None
                if actual != wrist:
                    finger_bad.append('%s->%s (want %s)' % (root, actual, wrist))
    res['finger_problems'] = finger_bad

    dangling = []
    cons = 0
    for pb in arm.pose.bones:
        for c in pb.constraints:
            cons += 1
            for attr in ('subtarget', 'pole_subtarget'):
                v = getattr(c, attr, '')
                if v and v not in names:
                    dangling.append('%s.%s->%s' % (pb.name, c.name, v))
    res['constraints'] = cons
    res['dangling_constraints'] = dangling

    # pose deviation
    arm.data.pose_position = 'POSE'
    bpy.context.view_layer.update()
    dev = []
    dev_max = 0.0
    for pb in arm.pose.bones:
        d = (pb.matrix.translation - pb.bone.matrix_local.translation).length
        dev_max = max(dev_max, d)
        if d > 0.002:
            dev.append('%s:%.4f' % (pb.name, d))
    res['pose_deviations'] = dev
    res['pose_deviation_count'] = len(dev)
    res['pose_deviation_max'] = round(dev_max, 6)

    # skinning - only meshes the armature really drives (parent or Armature modifier), a mesh
    # without either never followed the rig and its groups say nothing about the fix. The groups
    # are checked against the bones of the armature that drives *that* mesh: a vertex group can
    # legitimately be unknown to another armature of the same file.
    arm_objects = [a for a in bpy.data.objects if a.type == 'ARMATURE']
    arm_names = set(a.name for a in arm_objects)
    bones_by_armature = dict((a.name, set(b.name for b in a.data.bones)) for a in arm_objects)

    def drivers(mesh):
        found = []
        if mesh.parent and mesh.parent.type == 'ARMATURE' and mesh.parent.name in arm_names:
            found.append(mesh.parent.name)
        elif mesh.parent and mesh.parent.parent and mesh.parent.parent.type == 'ARMATURE' \
                and mesh.parent.parent.name in arm_names:
            found.append(mesh.parent.parent.name)
        for mod in mesh.modifiers:
            if mod.type == 'ARMATURE' and mod.object and mod.object.name in arm_names:
                found.append(mod.object.name)
        return found

    def driven(mesh):
        return bool(drivers(mesh))

    unweighted = 0
    damaged = 0
    partly_dead = 0
    dead = []
    total_verts = 0
    total_faces = 0
    for mesh in [o for o in bpy.data.objects if o.type == 'MESH']:
        if mesh.name not in bpy.context.view_layer.objects or not driven(mesh):
            continue
        mesh_bones = set()
        for driver in drivers(mesh):
            mesh_bones |= bones_by_armature.get(driver, set())
        total_verts += len(mesh.data.vertices)
        total_faces += len(mesh.data.polygons)
        weighted = set()
        for v in mesh.data.vertices:
            tot = 0.0
            alive = False
            for g in v.groups:
                if g.weight > 0:
                    tot += g.weight
                    try:
                        name = mesh.vertex_groups[g.group].name
                    except Exception:
                        continue
                    weighted.add(name)
                    if name in mesh_bones:
                        alive = True
            if tot <= 0:
                unweighted += 1
            elif not alive:
                damaged += 1
        mesh_dead = [n for n in weighted if n not in mesh_bones]
        if mesh_dead:
            partly_dead += sum(
                1 for v in mesh.data.vertices
                if any(g.weight > 0 and mesh.vertex_groups[g.group].name in mesh_dead
                       for g in v.groups))
        dead += mesh_dead
    res['verts'] = total_verts
    res['faces'] = total_faces
    res['unweighted_verts'] = unweighted
    res['fully_dead_verts'] = damaged
    res['partly_dead_verts'] = partly_dead
    res['dead_weight_groups'] = sorted(set(dead))
    return res


# A .blend can hold several armatures (a character plus prop rigs like "rig head belle" or
# "Rig radio"). The repair works on the *selected* armature, so the character - the one whose bones
# actually drive meshes - has to be picked, not simply the first one in the file.
def weighted_bone_count(candidate):
    groups = set()
    for mesh in bpy.data.objects:
        if mesh.type != 'MESH':
            continue
        driven = (mesh.parent is not None and mesh.parent.name == candidate.name)
        driven = driven or any(m.type == 'ARMATURE' and m.object and m.object.name == candidate.name
                               for m in mesh.modifiers)
        if not driven:
            continue
        groups.update(vg.name for vg in mesh.vertex_groups)
    return sum(1 for b in candidate.data.bones if b.name in groups)


arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
if not arms:
    before = audit('before')
    print('RESULT %-9s preserve=%-5s NO_ARMATURE -> SKIP' % (scope, preserve))
    with open(out_path, 'w', encoding='utf-8') as fh:
        json.dump({'model': os.path.basename(target), 'scope': scope, 'preserve': preserve,
                   'model_type': model_type, 'fix_error': 'no armature',
                   'before': before, 'after': before}, fh, ensure_ascii=False, indent=1)
    print('=== MATRIX CELL DONE ===')
    sys.exit(0)

arm = max(arms, key=lambda o: (weighted_bone_count(o), len(o.data.bones)))
AUDIT_ARMATURE = arm
before = audit('before')
Common.unselect_all()
Common.set_active(arm)
sc.armature = arm.name
err = None
try:
    bpy.ops.cats_armature.fix()
except Exception as e:
    err = '%s: %s' % (type(e).__name__, e)
after = audit('after')

out = {
    'model': os.path.basename(target),
    'scope': scope, 'preserve': preserve, 'model_type': model_type,
    'fix_error': err,
    'before': before, 'after': after,
}
with open(out_path, 'w', encoding='utf-8') as fh:
    json.dump(out, fh, ensure_ascii=False, indent=1)

# Scopes that intentionally do not touch the skeleton (Materials Only / Cleanup Only) must not be
# blamed for a multi root rig the model already had - only the scopes that run the armature
# pipeline have to end up with a single root.
_SCOPE_PIPELINE = {'FULL': True, 'SAFE': True, 'ARMATURE': True, 'WEIGHTS': True,
                   'MATERIALS': False, 'CLEANUP': False, 'SIMPLE': True}
if scope == 'CUSTOM':
    rename_bones = bool(sc.repair_rename_bones)
    weights = bool(sc.repair_weights) and rename_bones
    armature_pipeline = bool(rename_bones or weights or sc.repair_hierarchy
                             or sc.repair_remove_zero_weight or sc.repair_connect_bones)
else:
    armature_pipeline = _SCOPE_PIPELINE.get(scope, True)

expected_chains = scope in ('FULL', 'SAFE', 'ARMATURE', 'SIMPLE') or (
    scope == 'CUSTOM' and sc.repair_rename_bones and sc.repair_hierarchy)

problems = []
if armature_pipeline and len(after.get('roots', [])) > 1:
    problems.append('roots=%d' % len(after.get('roots', [])))
for key, label in (('cycles', 'cycles'), ('unreachable', 'unreachable'),
                   ('dangling_constraints', 'dangling_constraints')):
    if after.get(key):
        problems.append('%s=%d' % (label, len(after[key])))
# A repair must never pull the rig further from its rest pose than the source already was. Scopes
# that deliberately keep the IK/FK constraints are judged with a small tolerance, because a kept MMD
# IK pulls the limb a few millimetres by design.
if preserve or scope == 'SAFE' or bool(sc.repair_preserve_ik or sc.repair_preserve_fk
                                       or sc.repair_preserve_constraints):
    if after.get('pose_deviation_max', 1e9) > max(before.get('pose_deviation_max', 0.0), 0.02):
        problems.append('pose_max=%.4f' % after.get('pose_deviation_max', -1))
else:
    if after.get('pose_deviation_count', 1e9) > before.get('pose_deviation_count', 0):
        problems.append('pose=%s>%s' % (after.get('pose_deviation_count'),
                                        before.get('pose_deviation_count')))
if after.get('unweighted_verts', 1e9) > before.get('unweighted_verts', 0):
    problems.append('unweighted=%s' % after.get('unweighted_verts'))
if after.get('fully_dead_verts', 1e9) > before.get('fully_dead_verts', 0):
    problems.append('fully_dead=%s>%s' % (after.get('fully_dead_verts'),
                                          before.get('fully_dead_verts')))
if after.get('partly_dead_verts', 1e9) > before.get('partly_dead_verts', 0):
    problems.append('partly_dead=%s>%s' % (after.get('partly_dead_verts'),
                                           before.get('partly_dead_verts')))
if after.get('error'):
    problems.append('audit_error=%s' % after['error'])
if expected_chains:
    if after.get('chain_problems'):
        problems.append('chains=%s' % ','.join(after['chain_problems']))
    if after.get('finger_problems'):
        problems.append('fingers=%s' % ','.join(after['finger_problems']))
    # A repair that silently standardises nothing must not pass: the standard names have to exist
    # when the model provides a skeleton at all (rigs without e.g. a toe bone are fine).
    names_after = after.get('bone_names') or []
    if names_after:
        missing = [n for n in ('Hips', 'Spine', 'Chest', 'Neck', 'Head',
                               'Left arm', 'Left elbow', 'Left wrist',
                               'Right arm', 'Right elbow', 'Right wrist',
                               'Left leg', 'Left knee', 'Left ankle',
                               'Right leg', 'Right knee', 'Right ankle')
                   if n not in names_after]
        # VRM/hand made rigs sometimes legitimately go shoulder -> elbow -> wrist without an upper
        # arm bone; only report a missing bone when the model has that limb chain at all.
        missing = [n for n in missing if not (
            n.endswith(' arm') and ('Left elbow' in names_after or 'Right elbow' in names_after)
            and n.replace(' arm', ' elbow') in names_after)]
        if missing:
            problems.append('missing_std=%s' % ','.join(missing))

verdict = 'OK' if not problems else 'PROBLEM'
print('RESULT %-9s preserve=%-5s roots=%-2d chains=%-2d fingers=%-2d dangling=%-2d pose=%-2d '
      'unweighted=%-4d deadverts=%-5d deadgroups=%d missing_std=%d chain_expected=%s -> %s' % (
          scope, preserve, len(after.get('roots', [])), len(after.get('chain_problems', [])),
          len(after.get('finger_problems', [])), len(after.get('dangling_constraints', [])),
          after.get('pose_deviation_count', -1), after.get('unweighted_verts', -1),
          after.get('fully_dead_verts', -1) + after.get('partly_dead_verts', -1),
          len(after.get('dead_weight_groups', [])), 0, expected_chains, verdict))
if problems:
    print('FAILED %s' % ' | '.join(problems))
print('=== MATRIX CELL DONE ===')
