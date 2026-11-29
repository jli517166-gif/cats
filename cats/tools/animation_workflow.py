"""Build a simple humanoid control backbone with complete animation extensions, independently of SIMPLE reduction."""

from . import animation_controls, bone_axis_repair


def prepare(armature, generate_controls=True):
    """Plan the base before extensions without fusing their independent skin channels; animation needs those channels later."""
    if 'cats_animation_controls' in armature:
        manifest = animation_controls.generate(armature)
        if manifest.get('workflow') in {'SIMPLE_ANIMATION', 'BASE_EXTENSIONS'}:
            animation_controls.prepare_animation_view(armature, manifest)
        print('Animation workflow: reused %d control bone(s); merged 0 bone(s), 0 weight group(s).'
              % len(manifest['created']))
        return 0, 0, manifest
    if bone_axis_repair.has_authored_pose(armature):
        print('Animation workflow: preserved %d authored bone(s); merged 0, generated 0.'
              % len(armature.data.bones))
        return 0, 0, None
    before = len(armature.data.bones)
    # SIMPLE's alternating accessory-joint fusion is intentionally destructive.
    # Reusing it here removes channels before controllers can discover them.
    # The animation backbone is the small primary control layer; source skin
    # bones and their full extension branches remain intact behind that layer.
    deform_count = len(armature.data.bones)
    manifest = animation_controls.generate(armature) if generate_controls else None
    if manifest:
        manifest['workflow'] = 'BASE_EXTENSIONS'
        manifest['deform_bones'] = deform_count
        animation_controls.prepare_animation_view(armature, manifest)
    print('Animation workflow: preserved %d/%d source bone(s), merged 0 weight group(s), generated %d control bone(s).'
          % (deform_count, before, len(manifest['created']) if manifest else 0))
    return 0, 0, manifest
