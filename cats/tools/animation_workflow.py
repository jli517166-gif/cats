"""Prepare a lightweight deformation skeleton before adding animation handles, separately from SIMPLE."""

from . import animation_controls, bone_axis_repair
from .simple_skeleton import simplify_skeleton


def prepare(armature, generate_controls=True):
    """Reduce only unanimated imports because replacing an authored control rig would destroy valid work."""
    if 'cats_animation_controls' in armature:
        manifest = animation_controls.generate(armature)
        if manifest.get('workflow') == 'SIMPLE_ANIMATION':
            animation_controls.prepare_animation_view(armature, manifest)
        print('Animation workflow: reused %d control bone(s); merged 0 bone(s), 0 weight group(s).'
              % len(manifest['created']))
        return 0, 0, manifest
    if bone_axis_repair.has_authored_pose(armature):
        print('Animation workflow: preserved %d authored bone(s); merged 0, generated 0.'
              % len(armature.data.bones))
        return 0, 0, None
    before = len(armature.data.bones)
    removed, groups = simplify_skeleton(armature)
    deform_count = len(armature.data.bones)
    manifest = animation_controls.generate(armature) if generate_controls else None
    if manifest:
        manifest['workflow'] = 'SIMPLE_ANIMATION'
        manifest['deform_bones'] = deform_count
        animation_controls.prepare_animation_view(armature, manifest)
    print('Animation workflow: %d -> %d source bone(s), merged %d weight group(s), generated %d control bone(s).'
          % (before, deform_count, groups, len(manifest['created']) if manifest else 0))
    return removed, groups, manifest
