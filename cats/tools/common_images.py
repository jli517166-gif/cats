"""CATS common helpers for the images domain.

Implementations are moved verbatim from tools.common; tools.common re-exports
the public compatibility surface used by existing operators.
"""

def get_texture_sizes(self, context):
    bpy.types.Object.Enum = [
        ("1024", "1024 (low)", "1024"),
        ("2048", "2048 (medium)", "2048"),
        ("4096", "4096 (high)", "4096")
    ]

    return bpy.types.Object.Enum


def image_alpha_needs_transparency(image, cutout_ratio=0.01, opaque_floor=0.9):
    """True only when the texture really carries transparency.

    Imported materials use the alpha channel for two very different things:

    * transparency - hair cards, lashes, cloth, stockings: the channel has real holes (a noticeable
      share of pixels below 0.5) or clearly transparent areas (anything below 0.9);
    * a gloss / specular / ambient occlusion mask - a smooth channel that only *dips* a little
      (measured on real rips: holes 0.0%, minimum 0.996, std 0.001). Feeding that into alpha makes
      the part look washed out and "shiny through" instead of glossy.

    Only the first case may drive alpha; the second is a mask and stays unconnected. The answer is
    cached per image, because a repair reads every texture and 2k buffers are expensive.
    """
    if image is None or image.size[0] == 0 or image.size[1] == 0:
        return False
    key = image.name
    if key in _ALPHA_TRANSPARENCY_CACHE:
        return _ALPHA_TRANSPARENCY_CACHE[key]
    result = False
    try:
        import numpy
        buffer = numpy.empty(len(image.pixels), dtype=numpy.float32)
        image.pixels.foreach_get(buffer)
        alpha = buffer[3::4]
        if alpha.size:
            holes = float((alpha < 0.5).mean())
            result = holes >= cutout_ratio or float(alpha.min()) < opaque_floor
    except (ImportError, RuntimeError, ValueError, AttributeError):
        result = True
    _ALPHA_TRANSPARENCY_CACHE[key] = result
    return result


def image_alpha_is_opaque(image, cutout_ratio=0.01):
    """Kept for the callers that only need "is there a cutout at all"."""
    return not image_alpha_needs_transparency(image, cutout_ratio=cutout_ratio)


def image_alpha_is_uniform_one(image):
    """Prove that an existing alpha link is redundant before removing it.

    The export heuristic is deliberately insufficient here: even a single texel
    below one can be the only part used by a hair card. Treat unreadable and
    multi-frame images as unknown, and keep the caller's link in those cases.
    """
    if (image is None or image.source not in {'FILE', 'GENERATED'}
            or not all(image.size) or image.channels != 4):
        return False
    import numpy

    buffer = numpy.empty(len(image.pixels), dtype=numpy.float32)
    if buffer.size == 0:
        return False
    image.pixels.foreach_get(buffer)
    return bool(numpy.all(buffer[3::4] == 1.0))


__all__ = ['get_texture_sizes', 'image_alpha_needs_transparency', 'image_alpha_is_opaque',
           'image_alpha_is_uniform_one']

def _wire_common(namespace):
    """Bind the completed common namespace after circular-safe import."""
    globals().update(namespace)
