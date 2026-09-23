"""Blender API compatibility boundary for CATS business modules.

Keep version and renamed-API decisions here so repair, material, bake and UI
code describe intent instead of the Blender release that implements it.
"""
import bpy


_PRINCIPLED_INPUT_ALIASES = {
    'Specular': ('Specular IOR Level', 'Specular'),
    'Specular IOR Level': ('Specular IOR Level', 'Specular'),
    'Emission': ('Emission Color', 'Emission'),
    'Emission Color': ('Emission Color', 'Emission'),
    'Transmission': ('Transmission Weight', 'Transmission'),
    'Clearcoat': ('Coat Weight', 'Clearcoat'),
    'Clearcoat Roughness': ('Coat Roughness', 'Clearcoat Roughness'),
    'Sheen': ('Sheen Weight', 'Sheen'),
    'Subsurface': ('Subsurface Weight', 'Subsurface'),
    # Blender 4 removed Transmission Roughness. A spare float socket preserves
    # the bake link-swapping algorithm without assuming an unavailable name.
    'Transmission Roughness': ('Sheen Roughness', 'Coat Roughness', 'Transmission Roughness'),
}

_SURFACE_RENDER_METHODS = {
    'OPAQUE': 'DITHERED',
    'CLIP': 'DITHERED',
    'HASHED': 'DITHERED',
    'BLEND': 'BLENDED',
    'DITHERED': 'DITHERED',
    'BLENDED': 'BLENDED',
}


def version_before(version):
    return bpy.app.version < tuple(version)


def version_at_least(version):
    return bpy.app.version >= tuple(version)


def principled_input(node, name):
    """Return a Principled input by semantic name across Blender 3.x-5.x."""
    for candidate in _PRINCIPLED_INPUT_ALIASES.get(name, (name,)):
        socket = node.inputs.get(candidate)
        if socket is not None:
            return socket
    return None


def set_material_blend_mode(material, mode):
    """Set legacy blend intent using the writable API of this Blender build."""
    if material is None:
        return False
    if hasattr(material, 'surface_render_method'):
        try:
            material.surface_render_method = _SURFACE_RENDER_METHODS.get(mode, mode)
            return True
        except (AttributeError, TypeError, ValueError):
            return False
    if hasattr(material, 'blend_method'):
        try:
            material.blend_method = mode
            return True
        except (AttributeError, TypeError, ValueError):
            return False
    return False


def set_view3d_shading_type(shading, shading_type):
    """Assign a viewport shading enum only when the current space exposes it."""
    try:
        available = {
            item.identifier for item in shading.bl_rna.properties['type'].enum_items
        }
    except (AttributeError, KeyError, TypeError):
        available = set()
    if available and shading_type not in available:
        return False
    try:
        shading.type = shading_type
        return True
    except (AttributeError, TypeError, ValueError):
        return False


def move_active_shape_key(move_type, steps=1):
    """Move the active key while containing Blender's adjacent-swap behavior.

    UP and DOWN perform one adjacent swap per operator call. TOP and BOTTOM are
    terminal moves and therefore run once even if a larger step count is passed.
    """
    calls = 1 if move_type in {'TOP', 'BOTTOM'} else max(0, int(steps))
    result = {'FINISHED'}
    for _ in range(calls):
        result = bpy.ops.object.shape_key_move(type=move_type)
        if 'FINISHED' not in result:
            break
    return result


def move_active_shape_key_to(mesh, target_index):
    """Move the active key to an earlier index with the fewest operator calls."""
    current_index = mesh.active_shape_key_index
    if current_index <= target_index:
        return {'FINISHED'}
    adjacent_calls = current_index - target_index
    top_then_down_calls = 1 + max(0, target_index - 1)
    if target_index > 0 and top_then_down_calls < adjacent_calls:
        result = move_active_shape_key('TOP')
        if 'FINISHED' in result and target_index > 1:
            result = move_active_shape_key('DOWN', target_index - 1)
        return result
    return move_active_shape_key('UP', adjacent_calls)


def iter_drivers(id_data):
    """Return drivers for Objects, Armatures, ShapeKeys and other ID owners."""
    animation = getattr(id_data, 'animation_data', None)
    return tuple(getattr(animation, 'drivers', ())) if animation else ()


def iter_pose_bone_drivers(pose_bone):
    """Return the Object-owned FCurves that animate one PoseBone."""
    try:
        path = pose_bone.path_from_id()
        owner = pose_bone.id_data
    except (AttributeError, RuntimeError):
        return ()
    return tuple(driver for driver in iter_drivers(owner)
                 if driver.data_path == path or driver.data_path.startswith(path + '.'))


def set_bake_target(bake_settings, use_vertex_colors):
    """Set the bake destination when the running Blender exposes the property."""
    if not hasattr(bake_settings, 'target'):
        return False
    bake_settings.target = 'VERTEX_COLORS' if use_vertex_colors else 'IMAGE_TEXTURES'
    return True
