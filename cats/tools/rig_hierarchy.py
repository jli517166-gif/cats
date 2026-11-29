"""Validate provable anatomical relationships without rebuilding existing animator control graphs."""
from . import bone_axis_repair, common as Common


def target_issues(rig, profile):
    """Reject named joints attached to the wrong limb; authored controller rigs need their native dependency graph instead."""
    authored = sum(bool(p.custom_shape and not p.custom_shape.get('cats_visual_bone_axis')
                        and not p.custom_shape.get('cats_animation_shape')) for p in rig.pose.bones)
    if authored and bone_axis_repair.has_authored_pose(rig):
        print('Hierarchy audit: preserved %d authored controller shape(s); native control graph owns joint dependencies.' % authored)
        return []
    named = bone_axis_repair._named_bones(rig.data.bones)
    torso = ('Spine', 'Chest', 'Upper Chest', 'Neck', 'Head')
    if profile != 'MMD':
        torso = ('Hips', *torso)
    chains = [torso]
    for side in ('Left', 'Right'):
        chains.extend((tuple(f'{side} {p}' for p in ('shoulder','arm','elbow','wrist')),
                       ('Hips', *(f'{side} {p}' for p in ('leg','knee','ankle','toe')))))
        for stem, start in bone_axis_repair._FINGERS:
            chains.append((f'{side} wrist', *(f'{stem}{i}_{side[0]}' for i in range(start,start+3))))
    errors, checked = [], 0
    for chain in chains:
        present = [named[n] for n in chain if n in named]
        for parent, child in zip(present, present[1:]):
            checked += 1
            if parent not in child.parent_recursive:
                errors.append('%s -> %s (actual parent: %s)' %
                              (parent.name,child.name,child.parent.name if child.parent else '<root>'))
    print('Hierarchy audit: checked %d named joint link(s), found %d invalid ancestry link(s).' % (checked,len(errors)))
    return errors


def require_target_hierarchy(operator, rig, profile):
    """Stop before editing a target workflow so a broken input cannot be reported as a prepared avatar or controller rig."""
    errors = target_issues(rig, profile)
    for message in errors:
        print('Invalid target hierarchy: '+message)
    if errors:
        from .translations import t
        operator.report({'WARNING'}, t('FixArmature.invalid_hierarchy') % (len(errors), '; '.join(errors[:3])))
        return False
    return True
