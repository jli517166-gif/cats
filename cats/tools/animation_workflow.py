"""Build a simple humanoid control backbone with complete animation extensions, independently of SIMPLE reduction."""

import bpy
from . import animation_controls, bone_axis_repair, bone_axis_display, common as Common, mmd_physics, model_profile
from .register import register_wrap
from .translations import t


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


def run(operator, context, generate_controls=None):
    """Keep animation binding independent of the repair preset and all destructive conversion/material operations."""
    from .armature import _allows_automatic_control_display, _restore_animation_bindings
    from .rig_hierarchy import require_target_hierarchy
    rig = Common.get_armature()
    if rig.mode == 'EDIT':
        operator.report({'WARNING'},t('FixArmature.target.object_mode'))
        return {'CANCELLED'}
    meshes = Common.get_meshes_objects(armature_name=rig.name, check=False)
    profile = model_profile.resolve_profile('AUTO',rig,meshes)[0]
    if not require_target_hierarchy(operator,rig,profile):
        return {'CANCELLED'}
    mmd_physics.remove_model_physics(context,rig)
    meshes = Common.get_meshes_objects(armature_name=rig.name, check=False)
    restored = _restore_animation_bindings(rig,meshes)
    generate_controls = context.scene.repair_generate_animation_controls if generate_controls is None else generate_controls
    _, _, manifest = prepare(rig,generate_controls=generate_controls)
    if profile == 'FBX_XPS' and context.scene.repair_blender_bone_display and _allows_automatic_control_display(rig):
        bone_axis_display.update(rig)
    if manifest:
        Common.set_active(rig)
        Common.switch('POSE')
        operator.report({'INFO'},t('AnimationControls.generated') % (len(manifest['created']),len(manifest['limbs'])))
        if manifest.get('legacy_reduced_source'):
            operator.report({'WARNING'},t('AnimationControls.legacy_reduced'))
    else:
        operator.report({'INFO'},t('AnimationControls.kept_authored'))
    print('Independent animation binding: restored %d skin binding(s); changed 0 repair preset(s).' % restored)
    return {'FINISHED'}


@register_wrap
class PrepareAnimation(bpy.types.Operator):
    """Expose the full animation workflow without selecting a repair preset or running conversion first."""
    bl_idname = 'cats_animation.prepare'
    bl_label = t('AnimationControls.prepare')
    bl_description = t('AnimationControls.prepare_desc')
    bl_options = {'REGISTER','UNDO'}

    @classmethod
    def poll(cls,context):
        """Require stable object/pose data because controller generation cannot run on editable bone wrappers."""
        rig = Common.get_armature()
        return rig is not None and rig.mode != 'EDIT'

    def execute(self,context):
        """Use the independent binding path so the active repair preset has no side effects."""
        return run(self,context,generate_controls=True)
