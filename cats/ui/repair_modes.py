"""Explain the effects of the repair operator in terms of the selected scene settings."""

import bpy

from ..tools.armature import _repair_options_from_scene, repair_allows_automatic_axes, repair_route
from ..tools.register import register_wrap
from ..tools.translations import t


_GROUPS = (
    ('local', ('TARGETED', 'NAMES', 'SURFACE', 'DISPLAY_AXES', 'AXES')),
    ('preserve', ('SAFE',)),
    ('animation', ('ANIMATION',)),
    ('platform', ('VRCHAT', 'VRM')),
    ('convert', ('FULL', 'SIMPLE', 'ARMATURE', 'WEIGHTS')),
    ('advanced', ('CUSTOM', 'MATERIALS', 'CLEANUP')),
)

_ROUTE_EFFECTS = {
    'TARGETED': ('targeted', 'keep_rig'),
    'NAMES': ('names', 'keep_rig', 'keep_physics'),
    'SURFACE': ('surface', 'keep_rig', 'keep_physics'),
    'VRCHAT': ('vrchat', 'keep_rig', 'binding', 'surface'),
    'VRM': ('vrm', 'keep_rig', 'binding', 'surface'),
    'ANIMATION': ('simple_animation', 'binding'),
    'AXES': ('axes', 'axes_guard'),
    'DISPLAY_AXES': ('display_axes',),
    'SIMPLE': ('merge_weights', 'drop_controls', 'surface'),
    'PROTECTED': ('protect_controls',),
}


def repair_effects(scene):
    """List possible edits, so a warning appears as soon as its setting takes effect."""
    options = _repair_options_from_scene(scene)
    route = repair_route(options)
    effects = list(_ROUTE_EFFECTS.get(route, ()))
    if route == 'COMPONENTS':
        effects.extend(('keep_rig', 'keep_physics'))
        if options['rename_bones']:
            effects.append('names')
        if options['uvs']:
            effects.append('uvs')
        if options['materials']:
            effects.append('materials')
    if route == 'ANIMATION' and scene.repair_generate_animation_controls:
        effects.append('generate_controls')
    if route == 'PROTECTED':
        if options['materials']:
            effects.append('surface')
        if options['shapekeys']:
            effects.append('shape_order')
        if options['hierarchy'] and options['preserve_ik']:
            effects.append('helpers')
    if route == 'LEGACY':
        if options['armature_pipeline']:
            effects.append('convert_rig')
            effects.append('reset_pose')
        if options['materials']:
            effects.append('surface')
        if options['shapekeys']:
            effects.append('shape_cleanup')
        if options['clean_objects']:
            effects.append('cleanup')
        if not options['armature_pipeline']:
            effects.append('keep_rig')
    if repair_allows_automatic_axes(options) and route not in {'TARGETED', 'ANIMATION', 'AXES'}:
        effects.append('possible_axes')
    if (route == 'LEGACY' and options['join_meshes']) or (
            route == 'SIMPLE' and options['simple_join_meshes']):
        effects.append('merge_meshes')
    if (route == 'LEGACY' and options['join_meshes'] and options['apply_geometry_modifiers']) or (
            options['materials'] and any(options[key] for key in (
                'remove_duplicate_shadows', 'separate_mmd_overlays'))):
        effects.append('geometry')
    if route not in {'NAMES', 'SURFACE', 'DISPLAY_AXES', 'COMPONENTS'}:
        effects.append('mmd_physics')
    if options['scope'] == 'CLEANUP' or (options['scope'] == 'FULL' and route == 'LEGACY') or (
            route == 'VRM' and scene.repair_clear_vrm_physics):
        effects.append('vrm_physics')
    return effects


@register_wrap
class RepairModeMenu(bpy.types.Menu):
    """Group the existing preset choices without changing how .blend files store them."""

    bl_idname = 'CATS_MT_repair_modes'
    bl_label = t('Scene.repair_model_scope.label')

    def draw(self, context):
        for group, scopes in _GROUPS:
            self.layout.label(text=t('RepairModes.group.' + group))
            for scope in scopes:
                self.layout.prop_enum(context.scene, 'repair_model_scope', scope)
            if group != _GROUPS[-1][0]:
                self.layout.separator()


def draw_repair_mode(layout, scene, compact=False):
    """Show the chosen mode and its effects in both entry points without a second settings model."""
    prefix = 'Scene.repair_model_scope.' + scene.repair_model_scope.lower()
    layout.menu(RepairModeMenu.bl_idname, text=t(prefix + '.label'), icon='DOWNARROW_HLT')
    effects = repair_effects(scene)
    if compact:
        most_relevant = ('convert_rig', 'drop_controls', 'merge_meshes', 'geometry',
                         'possible_axes', 'protect_controls', 'keep_rig')
        effects = list(dict.fromkeys([*effects[:1], *(e for e in most_relevant if e in effects)]))[:3]
    for effect in effects:
        icon = 'ERROR' if effect in {'convert_rig', 'drop_controls', 'merge_meshes', 'geometry'} else 'DOT'
        layout.label(text=t('RepairModes.effect.' + effect), icon=icon)
