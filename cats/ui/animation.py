"""Present animation binding as its own feature, leaving conversion and lightweight skeleton repair separate."""
import json
import bpy
from .main import ToolPanel
from ..tools import common as Common
from ..tools.register import register_wrap
from ..tools.translations import t


@register_wrap
class AnimationPanel(ToolPanel,bpy.types.Panel):
    """Give all controller tools one dedicated home instead of hiding them behind a repair preset."""
    bl_idname = 'CATS_PT_animation_binding'
    bl_label = t('AnimationControls.panel')

    def draw(self,context):
        """Expose generation and the complete existing control interface without changing the selected repair mode."""
        col = self.layout.column(align=True)
        armature_obj = Common.get_armature()
        if not armature_obj:
            col.label(text=t('AnimationControls.pose_hint'))
            return
        if len(Common.get_armature_objects()) > 1:
            col.prop(context.scene,'armature',icon='ARMATURE_DATA')
        col.label(text=t('AnimationControls.workflow_hint'))
        row = col.row()
        row.scale_y = 1.4
        row.operator('cats_animation.prepare',icon='CONSTRAINT_BONE')
        controls = col.box()
        controls.label(text=t('AnimationControls.pose_hint'))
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
