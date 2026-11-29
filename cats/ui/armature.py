import bpy
import json
from ..tools.armature import _repair_options_from_scene, repair_allows_automatic_axes

from .. import globs
from .main import ToolPanel
from ..tools import common as Common
from ..tools import compat as Compat
from ..tools import armature as Armature
from ..tools import importer as Importer
# REMOVED: # REMOVED: from ..tools import supporter as Supporter
from ..tools import eyetracking as Eyetracking
from ..tools import armature_manual as Armature_manual
from ..tools.register import register_wrap
from ..tools.translations import t
from .repair_modes import draw_repair_mode


@register_wrap
class ArmaturePanel(ToolPanel, bpy.types.Panel):
    bl_idname = 'VIEW3D_PT_armature_v3'
    bl_label = t('ArmaturePanel.label')

    def draw(self, context):
        layout = self.layout
        box = layout.box()

        
        col = box.column(align=True)

        if Compat.version_before((2, 79, 0)):
            col.separator()
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ArmaturePanel.warn.oldBlender1'), icon='ERROR')
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ArmaturePanel.warn.oldBlender2'), icon='BLANK1')
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ArmaturePanel.warn.oldBlender3'), icon='BLANK1')
            col.separator()
            col.separator()

            #     col.separator()
        #     row = col.row(align=True)
        #     row.scale_y = 0.75
        #     row.label(text='New Cats version available!', icon='INFO')
        #     row = col.row(align=True)
        #     row.scale_y = 0.75
            #     col.separator()
        #     col.separator()

        if not globs.dict_found:
            col.separator()
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ArmaturePanel.warn.noDict1'), icon='INFO')
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ArmaturePanel.warn.noDict2'), icon='BLANK1')
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ArmaturePanel.warn.noDict3'), icon='BLANK1')
            col.separator()
            col.separator()


        # row = col.row(align=True)
        # row.prop(context.scene, 'import_mode', expand=True)
        # row = col.row(align=True)
        # row.scale_y = 1.4
        # row.operator('armature_manual.import_model', icon='ARMATURE_DATA')

        arm_count = len(Common.get_armature_objects())
        if arm_count == 0:
            split = col.row(align=True)
            row = split.row(align=True)
            row.scale_y = 1.7
            row.operator(Importer.ImportAnyModel.bl_idname, text=t('ArmaturePanel.ImportAnyModel.label'), icon='ARMATURE_DATA')
            row = split.row(align=True)
            row.alignment = 'RIGHT'
            row.scale_y = 1.7
            row.operator(Importer.ModelsPopup.bl_idname, text="", icon='COLLAPSEMENU')
            return
        else:
            split = col.row(align=True)
            row = split.row(align=True)
            row.scale_y = 1.4
            row.operator(Importer.ImportAnyModel.bl_idname, text=t('ArmaturePanel.ImportAnyModel.label'), icon='ARMATURE_DATA')
            row.operator(Importer.ExportModel.bl_idname, icon='ARMATURE_DATA').action = 'CHECK'
            row = split.row(align=True)
            row.scale_y = 1.4
            row.operator(Importer.ModelsPopup.bl_idname, text="", icon='COLLAPSEMENU')

            # split = col.row(align=True)
            # row = split.row(align=True)
            # row.scale_y = 1.4
            # row.operator('importer.import_any_model', text='Import Model', icon='ARMATURE_DATA')
            # row = split.row(align=True)
            # row.scale_y = 1.4
            # row.operator("model.popup", text="", icon='COLLAPSEMENU')
            # row = split.row(align=True)
            # row.scale_y = 1.4
            # row.operator('importer.export_model', icon='ARMATURE_DATA').action = 'CHECK'
            #
            # split = col.row(align=True)
            # row = split.row(align=True)
            # row.scale_y = 1.4
            # row.operator("model.popup", text="", icon='COLLAPSEMENU')
            # row = split.row(align=True)
            # row.scale_y = 1.4
            # row.operator('importer.import_any_model', text='Import Model', icon='ARMATURE_DATA')
            # row.operator('importer.export_model', icon='ARMATURE_DATA').action = 'CHECK'

        if arm_count > 1:
            col.separator()
            col.separator()
            col.separator()
            row = col.row(align=True)
            row.scale_y = 1.1
            row.prop(context.scene, 'armature', icon='ARMATURE_DATA')

        armature_obj = Common.get_armature()
        if armature_obj and hasattr(armature_obj.data, 'vrm_addon_extension'):
            col.operator(Importer.ConfigureVRMHumanoid.bl_idname, icon='ARMATURE_DATA')

        col.separator()
        col.separator()

        draw_repair_mode(col, context.scene, compact=True)
        if context.scene.repair_model_scope == 'DISPLAY_AXES':
            col.prop(context.scene, 'repair_clear_axis_display')
        elif context.scene.repair_model_scope == 'VRM':
            col.prop(context.scene, 'repair_clear_vrm_physics')
        if repair_allows_automatic_axes(_repair_options_from_scene(context.scene)):
            col.prop(context.scene, 'repair_blender_bone_display')
        if context.scene.repair_model_scope == 'ANIMATION':
            col.prop(context.scene, 'repair_generate_animation_controls')
        split = col.row(align=True)
        row = split.row(align=True)
        row.scale_y = 1.5
        row.operator(Armature.FixArmature.bl_idname, icon=globs.ICON_FIX_MODEL)
        row = split.row(align=True)
        row.alignment = 'RIGHT'
        row.scale_y = 1.5
        row.operator(ModelSettings.bl_idname, text=t('RepairModes.details'), icon='PREFERENCES')
        if armature_obj and context.scene.repair_model_scope == 'VRCHAT':
            export = col.operator(Importer.ExportModel.bl_idname, text=t('ExportModel.vrchat.label'), icon='EXPORT')
            export.vrchat_armature = armature_obj.name

        if armature_obj and (context.scene.repair_model_scope == 'ANIMATION'
                             or 'cats_animation_controls' in armature_obj):
            controls = col.box()
            controls.label(text=t('AnimationControls.pose_hint'))
            controls.operator('cats_armature.generate_controls', icon='CONSTRAINT_BONE')
            if 'cats_animation_controls' in armature_obj:
                manifest = json.loads(armature_obj['cats_animation_controls'])
                structure = manifest.get('structure')
                if structure:
                    controls.label(text=t('AnimationControls.structure_counts') % (len(structure['base']), len(structure['extensions'])))
                    controls.label(text=t('AnimationControls.extension_hint'))
                controls.operator('cats_armature.select_animation_control', icon='VIEWZOOM')
                if manifest.get('legacy_reduced_source'):
                    controls.label(text=t('AnimationControls.legacy_reduced'), icon='ERROR')
                deform_view = armature_obj.data.collections_all.get(manifest.get('deform_collection', ''))
                if deform_view is not None:
                    controls.prop(deform_view, 'is_visible', text=t('AnimationControls.show_deform'))
                for key in manifest['limbs']:
                    row = controls.row(align=True)
                    row.label(text=t('AnimationControls.' + key))
                    for mode in ('FK', 'IK'):
                        active_ik = armature_obj.pose.bones[manifest['root']][manifest['limbs'][key]['property']] >= .5
                        button = row.operator('cats_armature.switch_limb', text=mode, depress=(mode == 'IK') == active_ik)
                        button.limb, button.mode = key, mode
                for name in manifest.get('collections', [])[3:]:
                    collection = armature_obj.data.collections_all.get(name)
                    if collection:
                        controls.prop(collection, 'is_visible', text=t('AnimationControls.collection.' + name.rsplit(' · ', 1)[-1]))
                if manifest.get('gaze'):
                    row = controls.row(align=True)
                    for target in ('BOTH', 'L', 'R'):
                        button = row.operator('cats_armature.select_gaze', text=t('AnimationControls.eye.' + target))
                        button.target = target
                expressions = manifest.get('expressions')
                if expressions:
                    button = controls.operator('cats_armature.select_animation_control', text=t('AnimationControls.expressions'))
                    button.source = '@EXPRESSIONS'
                    active = armature_obj.data.bones.active
                    if active and active.name == expressions['controller']:
                        controls.label(text=t('AnimationControls.expression_hint'))
                        controls.prop(context.scene, 'repair_expression_group')
                        controls.prop(context.scene, 'repair_expression_filter')
                        query = context.scene.repair_expression_filter.casefold()
                        group = context.scene.repair_expression_group
                        channels = [c for c in expressions['channels'] if (group == 'ALL' or c.get('category') == group)
                                    and query in (c['label'] + ' ' + c['mesh']).casefold()]
                        for channel in channels[:12]:
                            controls.prop(armature_obj.pose.bones[expressions['controller']], '["%s"]' % channel['property'], text=channel['label'], slider=True)
                        if len(channels) > 12:
                            controls.label(text=t('AnimationControls.expression_more') % len(channels))
                active = armature_obj.data.bones.active
                if active:
                    source = next((n for n,c in manifest['fk'].items() if c == active.name), None)
                    if source:
                        for key in armature_obj.pose.bones[source].keys():
                            if not key.startswith('_') and isinstance(armature_obj.pose.bones[source][key], (int,float)):
                                controls.prop(armature_obj.pose.bones[source], '[%s]' % json.dumps(key), text=key)
                controls.operator('cats_armature.remove_controls', icon='X')

        col.separator()
        col.separator()

        if not armature_obj or armature_obj.mode != 'POSE':
            split = col.row(align=True)
            row = split.row(align=True)
            row.scale_y = 1.1
            row.operator(Armature_manual.StartPoseMode.bl_idname, icon='POSE_HLT')
            row = split.row(align=True)
            row.alignment = 'RIGHT'
            row.scale_y = 1.1
            row.operator(Armature_manual.StartPoseModeNoReset.bl_idname, text="", icon='POSE_HLT')
        else:
            split = col.row(align=True)
            row = split.row(align=True)
            row.scale_y = 1.1
            row.operator(Armature_manual.StopPoseMode.bl_idname, icon=globs.ICON_POSE_MODE)
            row = split.row(align=True)
            row.alignment = 'RIGHT'
            row.scale_y = 1.1
            row.operator(Armature_manual.StopPoseModeNoReset.bl_idname, text='', icon=globs.ICON_POSE_MODE)
            if not Eyetracking.eye_left:
                row = col.row(align=True)
                row.scale_y = 0.9
                row.operator(Armature_manual.PoseToShape.bl_idname, icon='SHAPEKEY_DATA')
                row = col.row(align=True)
                row.scale_y = 0.9
                row.operator(Armature_manual.PoseToRest.bl_idname, icon='POSE_HLT')


@register_wrap
class ModelSettings(bpy.types.Operator):
    bl_idname = "cats_armature.settings"
    bl_label = t('ModelSettings.label')

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        dpi_value = Common.get_user_preferences().system.dpi
        width_value = (dpi_value * 13) // 4
        return context.window_manager.invoke_props_dialog(self, width=width_value)
        # 涓?.0.1淇敼

    def check(self, context):
        # Important for changing options
        return True

    def draw(self, context):
        scene = context.scene
        col = self.layout.column(align=True)
        draw_repair_mode(col, scene)
        options = Armature._repair_options_from_scene(scene)
        route = Armature.repair_route(options)
        scope = scene.repair_model_scope
        if scope == 'DISPLAY_AXES':
            col.prop(scene, 'repair_clear_axis_display')
            return
        if scope == 'ANIMATION':
            col.prop(scene, 'repair_generate_animation_controls')
            col.prop(scene, 'repair_blender_bone_display')
            return
        if scope in {'TARGETED', 'NAMES', 'SURFACE', 'ANIMATION'}:
            return
        col.separator()
        col.prop(scene, 'repair_model_type')
        if scope == 'VRM':
            col.prop(scene, 'repair_clear_vrm_physics')
        if scope in {'AXES', 'VRCHAT', 'VRM'}:
            return

        if scope == 'SIMPLE':
            col.prop(scene, 'repair_simple_join_meshes')
            return

        if scope != 'SAFE':
            col.separator()
            col.label(text=t('ModelSettings.section.protection'), icon='LOCKED')
            for prop in ('repair_preserve_ik', 'repair_preserve_fk', 'repair_preserve_constraints'):
                col.prop(scene, prop)

        if options['materials'] or (route == 'LEGACY' and options['join_meshes']):
            col.separator()
            col.label(text=t('ModelSettings.section.geometry'), icon='MODIFIER')
            if options['materials']:
                col.prop(scene, 'repair_separate_mmd_overlays')
                col.prop(scene, 'repair_remove_duplicate_shadows')
            if route == 'LEGACY' and options['join_meshes']:
                col.prop(scene, 'repair_apply_geometry_modifiers')

        if scope == 'CUSTOM':
            self.draw_custom(col, scene, route)

    @staticmethod
    def draw_custom(layout, scene, route):
        """Expose detailed switches by data type and indicate when the protection path overrides them."""
        layout.separator()
        for group, items in (
            ('skeleton', ('repair_rename_bones', 'repair_hierarchy', 'connect_bones', 'repair_weights',
                          'remove_zero_weight', 'keep_end_bones', 'keep_upper_chest', 'keep_twist_bones',
                          'fix_twist_bones')),
            ('mesh', ('fix_materials', 'repair_uvs', 'repair_shapekeys', 'join_meshes', 'combine_mats')),
            ('objects', ('repair_transforms', 'repair_clean_objects', 'repair_model_specific')),
        ):
            panel = layout.box().column(align=True)
            panel.label(text=t('RepairModes.custom.' + group))
            for prop in items:
                row = panel.row()
                if route == 'PROTECTED':
                    row.enabled = prop in {'fix_materials', 'repair_uvs', 'repair_shapekeys',
                                           'repair_hierarchy'}
                if prop == 'keep_end_bones':
                    row.enabled = row.enabled and scene.remove_zero_weight
                row.prop(scene, prop)
