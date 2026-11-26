"""Temporary display-to-FBX material adaptation for Blender's FBX exporter."""

from contextlib import contextmanager

from . import common as Common


def _mmd_export_source(material):
    """Fit only original MMD surface graphs because they cannot be read by stock FBX."""
    tree = material.node_tree
    if tree is None or not Common.is_mmd_material(material):
        return None
    outputs = [node for node in tree.nodes if node.type == 'OUTPUT_MATERIAL']
    if any(link.from_node.type == 'BSDF_PRINCIPLED' for output in outputs
           for link in output.inputs['Surface'].links):
        return None  # An authored FBX-compatible pair already exists.
    output = tree.get_output_node('EEVEE') or tree.get_output_node('ALL')
    links = output.inputs['Surface'].links if output else ()
    shader = links[0].from_node if links else None
    if (shader is None or shader.type != 'GROUP' or shader.node_tree is None
            or shader.node_tree.name.partition('.')[0] != 'MMDShaderDev'):
        return None
    return shader


def _direct_image_source(socket, output_type):
    """Reuse the actual MMD texture node so selected images and UV routing carry into FBX."""
    links = socket.links if socket else ()
    if not links:
        return None
    link = links[0]
    if (link.from_node.type == 'TEX_IMAGE' and link.from_node.image
            and link.from_socket.identifier == output_type):
        return link.from_socket
    return None


def _add_export_nodes(tree, source, added, opacity):
    """Expose linked diffuse and Alpha to FBX without substituting MMD display shading."""
    shader = tree.nodes.new('ShaderNodeBsdfPrincipled')
    added.append(shader)
    shader.label = 'CATS temporary FBX shader'
    shader.inputs['Base Color'].default_value = source.inputs['Diffuse Color'].default_value
    shader.inputs['Roughness'].default_value = 0.8
    surface_alpha = source.inputs['Alpha'].default_value
    shader.inputs['Alpha'].default_value = surface_alpha * source.inputs['Base Alpha'].default_value
    diffuse = _direct_image_source(source.inputs.get('Base Tex'), 'Color')
    if diffuse is not None:
        tree.links.new(diffuse, shader.inputs['Base Color'])
    alpha = _direct_image_source(source.inputs.get('Base Alpha'), 'Alpha')
    if alpha is not None:
        img = alpha.node.image
        if img not in opacity:
            opacity[img] = Common.image_alpha_is_uniform_one(img)
        if not opacity[img]:
            tree.links.new(alpha, shader.inputs['Alpha'])
    output = tree.nodes.new('ShaderNodeOutputMaterial')
    added.append(output)
    output.label = 'CATS temporary FBX output'
    tree.links.new(shader.outputs['BSDF'], output.inputs['Surface'])
    output.is_active_output = False
    return diffuse is not None


def _restore_output_selection(tree, outputs, active):
    """Node creation can change Blender's active selection, so restore the saved identities."""
    for output, was_active in outputs:
        if output.is_active_output != was_active:
            output.is_active_output = was_active
    tree.nodes.active = active


@contextmanager
def fbx_materials(objects):
    """Guarantee temporary FBX nodes vanish on success, cancellation or exporter error."""
    materials = dict.fromkeys(slot.material for obj in objects if obj.type == 'MESH'
                              for slot in obj.material_slots if slot.material)
    pending = []
    opacity = {}
    linked_diffuse = 0
    try:
        for material in materials:
            source = _mmd_export_source(material)
            if source is None:
                continue
            tree = material.node_tree
            outputs = [(node, node.is_active_output) for node in tree.nodes if node.type == 'OUTPUT_MATERIAL']
            active = tree.nodes.active
            added = []
            pending.append((tree, outputs, active, added))
            linked_diffuse += _add_export_nodes(tree, source, added, opacity)
            _restore_output_selection(tree, outputs, active)
        print('FBX export prepared %d MMD material(s), %d with a linked diffuse texture.' %
              (len(pending), linked_diffuse))
        yield
    finally:
        for tree, outputs, active, added in reversed(pending):
            for node in reversed(added):
                tree.nodes.remove(node)
            _restore_output_selection(tree, outputs, active)
        print('FBX export restored %d MMD material graph(s).' % len(pending))
