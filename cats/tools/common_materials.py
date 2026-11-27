"""CATS common helpers for the materials domain.

Implementations are moved verbatim from tools.common; tools.common re-exports
the public compatibility surface used by existing operators.
"""

def alpha_source_of(material):
    """The texture node that drives the material's alpha, if any (Principled or MMD setup)."""
    if material is None or not material.use_nodes or material.node_tree is None:
        return None
    for node in material.node_tree.nodes:
        if node.type != 'BSDF_PRINCIPLED':
            continue
        socket = node.inputs.get('Alpha')
        if socket is not None and socket.is_linked:
            source = socket.links[0].from_node
            if source.type == 'TEX_IMAGE':
                return source
    # MMD materials drive their transparency with the material alpha / base texture
    for node in material.node_tree.nodes:
        if node.type == 'TEX_IMAGE' and node.image is not None:
            if node.name in ('mmd_base_tex',) or (node.label or '') == 'MainTexture':
                return node
    return None


def fix_fbx_material_transparency(mesh):
    """Make game-rip materials opaque again.

    FBX rips (ZZZ, Genshin, ...) import with dithered/hashed transparency and the diffuse texture's
    alpha channel plugged into the Principled alpha - even when that alpha carries no cutout at all.
    The whole model then renders washed out / semi transparent. Only materials whose alpha really is
    a cutout mask are left alone, everything else gets an opaque alpha again.
    """
    changed = 0
    for slot in mesh.material_slots:
        material = slot.material
        if material is None or not material.use_nodes:
            continue
        if is_mmd_material(material):
            continue
        bsdf = next((n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is None:
            continue
        socket = bsdf.inputs.get('Alpha')
        if socket is None:
            continue
        if socket.is_linked:
            link = socket.links[0]
            source = link.from_node
            if source.type != 'TEX_IMAGE' or image_alpha_needs_transparency(getattr(source, 'image', None)):
                continue  # a real cutout (hair, eyelashes, ...) - keep it
            material.node_tree.links.remove(link)
            changed += 1
        if abs(float(socket.default_value) - 1.0) > 1e-4:
            socket.default_value = 1.0
            changed += 1
        Compat.set_material_blend_mode(material, 'HASHED')
    return changed


def clean_material_names(mesh):
    for j, mat in enumerate(mesh.material_slots):
        if mat.name.endswith('.001'):
            mesh.active_material_index = j
            mesh.active_material.name = mat.name[:-4]
        if mat.name.endswith(('. 001', ' .001')):
            mesh.active_material_index = j
            mesh.active_material.name = mat.name[:-5]


def update_material_list(self=None, context=None):
    try:
        if hasattr(bpy.context.scene, 'smc_ob_data') and bpy.context.scene.smc_ob_data:
            bpy.ops.smc.refresh_ob_data()
    except AttributeError:
        print('Material Combiner not found')


def unify_materials():
    textures = []  # TODO

    for ob in get_objects():
        if ob.type == "MESH":
            for mat_slot in ob.material_slots:
                if mat_slot.material:
                    Compat.set_material_blend_mode(mat_slot.material, 'HASHED')
                    print('MAT: ', mat_slot.material.name)
                    if mat_slot.material.node_tree:
                        nodes = mat_slot.material.node_tree.nodes
                        image = None
                        for node in nodes:
                            # print(' ' + node.name + ', ' + node.type + ', ' + node.label)
                            if node.type == 'TEX_IMAGE' and 'toon' not in node.name and 'sphere' not in node.name:
                                image = node.image
                                # textures.append(node.image.name)
                            mat_slot.material.node_tree.nodes.remove(node)

                        # Create Image node
                        node_texture = nodes.new(type='ShaderNodeTexImage')
                        node_texture.location = 0, 0
                        node_texture.image = image
                        node_texture.label = 'Cats Texture'

                        # Create Principled BSDF node
                        node_prinipled = nodes.new(type='ShaderNodeBsdfPrincipled')
                        node_prinipled.location = 300, -220
                        node_prinipled.label = 'Cats Emission'
                        # Blender 4.0+: 'Specular' renamed to 'Specular IOR Level'
                        spec_input = Compat.principled_input(node_prinipled, 'Specular')
                        if spec_input:
                            spec_input.default_value = 0
                        node_prinipled.inputs['Roughness'].default_value = 0
                        # Blender 4.0+: 'Sheen Tint' changed from float to color
                        sheen_input = node_prinipled.inputs.get('Sheen Tint')
                        if sheen_input is not None:
                            try:
                                sheen_input.default_value = 0.0
                            except:
                                sheen_input.default_value = [0.0, 0.0, 0.0, 1.0]
                        # Blender 4.0+: 'Clearcoat Roughness' renamed to 'Coat Roughness'
                        coat_rough_input = node_prinipled.inputs.get('Coat Roughness') or node_prinipled.inputs.get('Clearcoat Roughness')
                        if coat_rough_input:
                            coat_rough_input.default_value = 0
                        node_prinipled.inputs['IOR'].default_value = 0

                        # Create Transparency BSDF node
                        node_transparent = nodes.new(type='ShaderNodeBsdfTransparent')
                        node_transparent.location = 325, -100
                        node_transparent.label = 'Cats Transparency'

                        # Create Mix Shader node
                        node_mix = nodes.new(type='ShaderNodeMixShader')
                        node_mix.location = 600, 0
                        node_mix.label = 'Cats Mix'

                        # Create Output node
                        node_output = nodes.new(type='ShaderNodeOutputMaterial')
                        node_output.location = 800, 0
                        node_output.label = 'Cats Output'

                        # Create 2nd Output node
                        node_output2 = nodes.new(type='ShaderNodeOutputMaterial')
                        node_output2.location = 800, -200
                        node_output2.label = 'Cats Export'

                        # Link nodes together
                        mat_slot.material.node_tree.links.new(node_texture.outputs['Color'], node_prinipled.inputs['Base Color'])
                        mat_slot.material.node_tree.links.new(node_texture.outputs['Alpha'], node_mix.inputs['Fac'])

                        mat_slot.material.node_tree.links.new(node_prinipled.outputs['BSDF'], node_mix.inputs[2])
                        mat_slot.material.node_tree.links.new(node_transparent.outputs['BSDF'], node_mix.inputs[1])

                        mat_slot.material.node_tree.links.new(node_mix.outputs['Shader'], node_output.inputs['Surface'])

                        mat_slot.material.node_tree.links.new(node_prinipled.outputs['BSDF'], node_output2.inputs['Surface'])

                    # break

    print(textures, len(textures))
    return {'FINISHED'}


def material_looks_broken(material):
    """True when the imported shader graph cannot render the material correctly.

    Importers (VRM/MToon, FBX, MMD, game rips) very often leave a Principled BSDF that was set up
    for a game engine instead of for Blender: shadeless values (Roughness 0, IOR 0, Specular 0),
    no shader at all, or a texture that is not connected to anything. Those materials render flat,
    washed out or black - rebuilding the graph from the textures fixes them.
    """
    if material is None or not material.use_nodes or material.node_tree is None:
        return False
    nodes = material.node_tree.nodes
    principled = [n for n in nodes if n.type == 'BSDF_PRINCIPLED']
    textures = [n for n in nodes if n.type == 'TEX_IMAGE' and n.image is not None]
    outputs = [n for n in nodes if n.type == 'OUTPUT_MATERIAL']
    if not outputs:
        return True
    surfaces = [link for output in outputs for link in output.inputs['Surface'].links]
    if not surfaces:
        return True
    if not textures:
        return False
    if not principled:
        return True
    bsdf = principled[0]
    inputs = bsdf.inputs
    if not inputs['Base Color'].is_linked:
        return True
    if 'IOR' in inputs and inputs['IOR'].default_value < 0.1:
        return True
    if inputs['Roughness'].default_value <= 0.0001 and not inputs['Roughness'].is_linked:
        return True
    specular = Compat.principled_input(bsdf, 'Specular')
    if specular is not None and specular.default_value <= 0.0001 and not specular.is_linked:
        return True
    # A fully metallic material with no metallic/roughness map is the classic game-rip import bug:
    # the model renders dark, shiny and "washed out" instead of showing its diffuse colour.
    if inputs['Metallic'].default_value >= 0.9 and not inputs['Metallic'].is_linked:
        return True
    return False


def is_mmd_material(material):
    """True for a material built by mmd_tools (it carries the MMD shader nodes)."""
    if material is None or not material.use_nodes or material.node_tree is None:
        return False
    for node in material.node_tree.nodes:
        node_name = (node.name or '').lower()
        if node_name in ('mmd_base_tex', 'mmd_toon_tex', 'mmd_sphere_tex', 'mmd_alpha_tex', 'mmd_shader'):
            return True
        if (node.label or '') in ('MainTexture', 'ToonTexture', 'SphereTexture'):
            return True
    return False


def _restore_mmd_output(tree, output):
    """Reconnect only the known output replaced by the earlier CATS MMD repair.

    Existing MMD graphs and user-authored output choices must stay intact. The
    legacy CATS marker identifies an output that can safely be restored without
    guessing the user's intent or replacing any shader nodes.
    """
    if output is None or not output.get('cats_mmd_repair'):
        return False
    shader = tree.nodes.get('mmd_shader')
    if (shader is None or shader.type != 'GROUP' or shader.node_tree is None
            or shader.node_tree.name.partition('.')[0] != 'MMDShaderDev'):
        return False
    tree.links.new(shader.outputs['Shader'], output.inputs['Surface'])
    del output['cats_mmd_repair']
    return True


def _repair_game_metallicity(material, shader):
    """Correct the all-metal FBX rip signature while keeping authored PBR inputs.

    The game FBX uses a uniformly metallic shader for diffuse-only character
    textures, including skin and lashes. Require the observed map naming and
    leave graphs with linked roughness or metallic inputs unchanged.
    """
    import re

    inputs = shader.inputs
    metallic = inputs['Metallic']
    if metallic.is_linked or metallic.default_value < 0.999 or inputs['Roughness'].is_linked:
        return False
    color_links = inputs['Base Color'].links
    if color_links:
        texture = color_links[0].from_node
        image = texture.image if texture.type == 'TEX_IMAGE' else None
        if image is None or not re.search(r'_D\.[A-Za-z0-9]+(?:\.\d{3})?$', image.name, re.I):
            return False
    else:
        if (not material.name.casefold().startswith('mat_hairshadow_')
                or any(n.type == 'TEX_IMAGE' and n.image for n in material.node_tree.nodes)):
            return False
    metallic.default_value = 0.0
    material.metallic = 0.0
    return True


def _drop_redundant_alpha(tree, shader, opacity):
    """A direct alpha link can be simplified only when all texels are opaque."""
    socket = shader.inputs['Alpha']
    if not socket.is_linked:
        return False
    link = socket.links[0]
    if link.from_node.type != 'TEX_IMAGE' or link.from_socket.identifier != 'Alpha':
        return False
    image = link.from_node.image
    if image not in opacity:
        opacity[image] = image_alpha_is_uniform_one(image)
    if not opacity[image]:
        return False
    tree.links.remove(link)
    socket.default_value = 1.0
    return True


def _repair_flat_fbx_emission(material, shader):
    """Remove the constant FBX game UI tint that washes out a separate diffuse texture.

    Limit this to the imported avatar UI pattern: a diffuse map, its direct
    duplicate alpha image, a grayscale fallback color and unlinked emission.
    An authored emission texture, a colored glow or a chosen intensity stays live.
    """
    if not (material.name.startswith('MAT_') and material.name.partition('.')[0].endswith('_UI')):
        return False
    color, strength = shader.inputs['Emission Color'], shader.inputs['Emission Strength']
    if color.is_linked or strength.is_linked or abs(strength.default_value - 1.0) > 1e-6:
        return False
    rgb = tuple(color.default_value)[:3]
    if max(rgb) - min(rgb) > 1e-6 or all(abs(rgb[0] - code / 255.0) > 1e-6 for code in (128, 255)):
        return False
    if shader.inputs['Specular IOR Level'].is_linked or shader.inputs['Specular IOR Level'].default_value != 1.0:
        return False
    base_links = shader.inputs['Base Color'].links
    alpha_links = shader.inputs['Alpha'].links
    if not base_links or not alpha_links:
        return False
    base, alpha = base_links[0], alpha_links[0]
    if (base.from_node.type != 'TEX_IMAGE' or alpha.from_node.type != 'TEX_IMAGE'
            or base.from_node == alpha.from_node or base.from_socket.identifier != 'Color'
            or alpha.from_socket.identifier != 'Alpha'):
        return False
    base_image, alpha_image = base.from_node.image, alpha.from_node.image
    if not base_image or not alpha_image:
        return False
    path = base_image.filepath
    if (not path or path != alpha_image.filepath
            or not path.rsplit('.', 1)[0].casefold().endswith('_d')
            or alpha_image.colorspace_settings.name != 'Non-Color'):
        return False
    strength.default_value = 0.0
    return True


def repair_materials(mesh, materials=None):
    """Repair display materials in place so imported shader graphs survive model repair.

    MMD and imported shader groups keep their engine output and transparency.
    Make only evidenced corrections on active Principled shaders. Export graph
    conversion remains separate because replacing the display output discards
    MMD layers and authored transparency.
    """
    counts = {'mmd_kept': 0, 'mmd_restored': 0, 'metallic': 0, 'flat_emission': 0, 'opaque_alpha': 0}
    opacity = {}
    if materials is None:
        materials = dict.fromkeys(slot.material for slot in mesh.material_slots if slot.material)
    for material in materials:
        tree = material.node_tree if material.use_nodes else None
        if tree is None:
            continue
        outputs = dict.fromkeys(tree.get_output_node(engine) for engine in ('ALL', 'EEVEE', 'CYCLES'))
        if is_mmd_material(material):
            restored = sum(_restore_mmd_output(tree, output) for output in outputs)
            counts['mmd_restored' if restored else 'mmd_kept'] += 1
            continue
        shaders = dict.fromkeys(link.from_node for output in outputs if output is not None
                                for link in output.inputs['Surface'].links
                                if link.from_node.type == 'BSDF_PRINCIPLED')
        for shader in shaders:
            counts['metallic'] += _repair_game_metallicity(material, shader)
            counts['flat_emission'] += _repair_flat_fbx_emission(material, shader)
            counts['opaque_alpha'] += _drop_redundant_alpha(tree, shader, opacity)
    print('Material repair on %s: preserved %d MMD graph(s), restored %d MMD output(s), '
          'corrected %d metal input(s), disabled %d flat FBX emission value(s), removed %d redundant alpha link(s).' %
          (mesh.name, counts['mmd_kept'], counts['mmd_restored'], counts['metallic'],
           counts['flat_emission'], counts['opaque_alpha']))
    return counts


def suppress_duplicate_shadow_materials(meshes):
    """Make verified duplicate FBX sheets transparent without deleting their geometry.

    FBX exports can bring a textureless game-engine hair-shadow pass into Blender
    as an opaque sheet, causing it to cover the identical textured hair. The
    caller must have verified coincidence. Only an unlinked Alpha value is
    changed, and a shared material gets a local override to protect other users.
    """
    affected = 0
    for mesh in meshes:
        for slot in mesh.material_slots:
            material = slot.material
            tree = material.node_tree if material and material.use_nodes else None
            if tree is None or any(node.type == 'TEX_IMAGE' and node.image for node in tree.nodes):
                continue
            output = tree.get_output_node('EEVEE')
            links = output.inputs['Surface'].links if output else ()
            shader = links[0].from_node if links else None
            if shader is None or shader.type != 'BSDF_PRINCIPLED':
                continue
            alpha = shader.inputs['Alpha']
            if alpha.is_linked or alpha.default_value == 0:
                continue
            if material.users > 1 or mesh.data.users > 1:
                shader_name = shader.name
                material = material.copy()
                slot.link = 'OBJECT'
                slot.material = material
                alpha = material.node_tree.nodes[shader_name].inputs['Alpha']
            material['cats_shadow_original_alpha'] = alpha.default_value
            alpha.default_value = 0.0
            material.surface_render_method = 'DITHERED'
            affected += 1
    print('Suppressed %d verified duplicate shadow material slot(s) without changing topology.' % affected)
    return affected


def separate_mmd_overlay_faces(mesh):
    """Split truly coincident PMX `+` layers and lift them off their base faces.

    PMX often stores its translucent decorative layer as a second polygon with
    the *same vertices* as the opaque polygon.  Eevee has no stable depth order
    for this arrangement.  Only full material pairs with identical face vertex
    sets are touched.  Blender's mesh split preserves UVs, weights and shape
    key layers; every shape key then receives the same small outward offset.
    """
    if mesh is None or mesh.type != 'MESH' or mesh.data is None:
        return 0
    data = mesh.data
    materials = data.materials
    if not any(is_mmd_material(mat) for mat in materials if mat):
        return 0

    faces_by_material = {}
    for poly in data.polygons:
        faces_by_material.setdefault(poly.material_index, []).append(poly)
    overlay_indices = set()
    for index, material in enumerate(materials):
        if material is None or not material.name.endswith('+'):
            continue
        base_index = materials.find(material.name[:-1])
        if base_index < 0 or not faces_by_material.get(index):
            continue
        base_faces = {tuple(sorted(poly.vertices)) for poly in faces_by_material.get(base_index, ())}
        if all(tuple(sorted(poly.vertices)) in base_faces for poly in faces_by_material[index]):
            overlay_indices.add(index)
    if not overlay_indices:
        return 0

    # Work on this object's own mesh if the data block is shared elsewhere.
    if data.users > 1:
        mesh.data = data.copy()
        data = mesh.data
    selected_faces = sum(len(faces_by_material[i]) for i in overlay_indices)
    set_active(mesh)
    if mesh.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    old_key_index = mesh.active_shape_key_index
    mesh.active_shape_key_index = 0
    for poly in data.polygons:
        poly.select = poly.material_index in overlay_indices
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.split()
    bpy.ops.object.mode_set(mode='OBJECT')

    # Re-read Blender collections after Edit Mode: the old polygon handles are invalid.
    overlay_vertices = {vertex for poly in data.polygons
                        if poly.material_index in overlay_indices for vertex in poly.vertices}
    dimension = max(max(corner[axis] for corner in mesh.bound_box)
                    - min(corner[axis] for corner in mesh.bound_box) for axis in range(3))
    gap = max(dimension * 0.00065, 0.00001)
    offsets = {index: data.vertices[index].normal.normalized() * gap for index in overlay_vertices}
    if data.shape_keys:
        # A PMX can have tens of thousands of overlay vertices and dozens of
        # shape keys. Per-coordinate RNA access here stalls Blender's UI for
        # seconds. Read/write each key in bulk and apply the same offset.
        import numpy as np
        indices = np.fromiter(offsets, dtype=np.intp, count=len(offsets))
        deltas = np.asarray([tuple(offset) for offset in offsets.values()], dtype=np.float32)
        coordinates = np.empty(len(data.vertices) * 3, dtype=np.float32)
        for key in data.shape_keys.key_blocks:
            key.data.foreach_get('co', coordinates)
            coordinates.reshape((-1, 3))[indices] += deltas
            key.data.foreach_set('co', coordinates)
    else:
        for index, offset in offsets.items():
            data.vertices[index].co += offset
    data.update()
    for poly in data.polygons:
        poly.select = False
    mesh.active_shape_key_index = old_key_index
    print('Separated %d coincident MMD overlay face(s) on %s.' % (selected_faces, mesh.name))
    return selected_faces


def mark_duplicate_shadow_surfaces(meshes):
    """Return duplicate textureless shadows so stale object tags cannot affect later repairs."""
    meshes = [mesh for mesh in meshes if mesh and mesh.type == 'MESH']

    def face_keys(mesh):
        """Compare faces in world space because duplicates may have different object origins."""
        coordinates = [tuple(round(v, 4) for v in mesh.matrix_world @ vert.co)
                       for vert in mesh.data.vertices]
        return {tuple(sorted(coordinates[index] for index in poly.vertices))
                for poly in mesh.data.polygons}

    marked = []
    known_faces = {}
    for candidate in meshes:
        if not candidate.data.polygons:
            continue
        names = candidate.name + ' ' + ' '.join(
            material.name for material in candidate.data.materials if material)
        if 'hairshadow' not in names.casefold().replace('_', '').replace(' ', ''):
            continue
        if any(node.type == 'TEX_IMAGE' and node.image is not None
               for material in candidate.data.materials if material and material.use_nodes
               for node in material.node_tree.nodes):
            continue
        candidate_faces = face_keys(candidate)
        if not candidate_faces:
            continue
        for other in meshes:
            if other == candidate or other in marked:
                continue
            if other not in known_faces:
                known_faces[other] = face_keys(other)
            if candidate_faces.issubset(known_faces[other]):
                marked.append(candidate)
                break
    return marked


def remove_marked_duplicate_shadows(meshes):
    """Remove only objects identified in this repair, leaving unrelated scene objects alone."""
    removed = len(meshes)
    for mesh in meshes:
        print('Removed duplicate untextured shadow mesh: %s' % mesh.name)
        bpy.data.objects.remove(mesh, do_unlink=True)
    if removed:
        refresh_view_layer()
    return removed


def remove_joined_duplicate_shadow_faces(mesh):
    """Repair scenes where an older Fix Model already joined HairShadow into hair."""
    if mesh is None or mesh.type != 'MESH':
        return 0
    data = mesh.data
    candidate_indices = set()
    for index, material in enumerate(data.materials):
        if material is None or 'hairshadow' not in material.name.casefold().replace('_', ''):
            continue
        if material.use_nodes and material.node_tree and any(
                node.type == 'TEX_IMAGE' and node.image is not None
                for node in material.node_tree.nodes):
            continue
        candidate_indices.add(index)
    if not candidate_indices:
        return 0

    coordinates = [tuple(round(v, 4) for v in mesh.matrix_world @ vertex.co)
                   for vertex in data.vertices]
    other_faces = {tuple(sorted(coordinates[index] for index in poly.vertices))
                   for poly in data.polygons if poly.material_index not in candidate_indices}
    candidates = [poly for poly in data.polygons if poly.material_index in candidate_indices]
    if not candidates or not all(
            tuple(sorted(coordinates[index] for index in poly.vertices)) in other_faces
            for poly in candidates):
        return 0

    if data.users > 1:
        mesh.data = data.copy()
        data = mesh.data
    count = len(candidates)
    set_active(mesh)
    if mesh.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    old_key_index = mesh.active_shape_key_index
    mesh.active_shape_key_index = 0
    for poly in data.polygons:
        poly.select = poly.material_index in candidate_indices
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.delete(type='FACE')
    bpy.ops.object.mode_set(mode='OBJECT')
    mesh.active_shape_key_index = old_key_index
    print('Removed %d coincident untextured HairShadow face(s) from %s.' % (count, mesh.name))
    return count


def rebuild_mmd_material_nodes(mesh):
    """Give MMD materials a predictable, visible texture shader.

    mmd_tools' node group is kept as source data, but the active output uses a
    direct image -> Principled -> Output path.  In particular the sphere/toon
    images must never be mistaken for the diffuse image.  Re-running the fix
    replaces only the shader/output created here.
    """
    rebuilt = 0
    seen = set()
    for slot in mesh.material_slots:
        material = slot.material
        if material is None or material.name in seen or not is_mmd_material(material):
            continue
        seen.add(material.name)
        tree = material.node_tree
        nodes, links = tree.nodes, tree.links
        base = next((n for n in nodes if n.type == 'TEX_IMAGE' and n.image is not None
                     and (n.name == 'mmd_base_tex' or n.label == 'MainTexture')), None)
        alpha_map = next((n for n in nodes if n.type == 'TEX_IMAGE' and n.image is not None
                          and n.name == 'mmd_alpha_tex'), None)
        old_shader = nodes.get('mmd_shader')
        diffuse = None
        if old_shader is not None:
            diffuse_input = old_shader.inputs.get('Diffuse Color')
            if diffuse_input is not None and hasattr(diffuse_input, 'default_value'):
                diffuse = tuple(diffuse_input.default_value)
        if diffuse is None:
            diffuse = tuple(material.diffuse_color)

        for node in list(nodes):
            if node.type == 'OUTPUT_MATERIAL' or node.get('cats_mmd_repair'):
                nodes.remove(node)

        shader = nodes.new('ShaderNodeBsdfPrincipled')
        shader.name = 'Cats MMD Principled'
        shader.label = 'Cats MMD Texture Shader'
        shader['cats_mmd_repair'] = True
        shader.location = (160, 240)
        shader.inputs['Metallic'].default_value = 0.0
        shader.inputs['Roughness'].default_value = 0.8
        shader.inputs['Base Color'].default_value = diffuse[:4] if len(diffuse) == 4 else (*diffuse[:3], 1.0)
        shader.inputs['Alpha'].default_value = 1.0
        if base is not None:
            links.new(base.outputs['Color'], shader.inputs['Base Color'])
        # Use a true cutout channel only; constant alpha from some PMX textures
        # makes the entire model unexpectedly translucent.
        # The mmd_alpha_tex node may be a generated opacity mask unrelated to
        # the visible base UVs.  Prefer the diffuse image's own alpha; use a
        # dedicated mask only for an otherwise untextured material.
        alpha_image = base if base is not None else alpha_map
        if alpha_image is not None and image_alpha_needs_transparency(alpha_image.image):
            links.new(alpha_image.outputs['Alpha'], shader.inputs['Alpha'])

        output = nodes.new('ShaderNodeOutputMaterial')
        output.name = 'Cats MMD Material Output'
        output.label = 'Cats MMD Material Output'
        output['cats_mmd_repair'] = True
        output.location = (460, 240)
        output.is_active_output = True
        links.new(shader.outputs['BSDF'], output.inputs['Surface'])
        rebuilt += 1
    return rebuilt


def rebuild_material_nodes(mesh, force=False, only=None):
    """Rebuild broken material graphs around a fresh Principled BSDF.

    The textures are kept and re-connected by their role (base colour, alpha, normal, metallic /
    roughness); the old shader nodes - including CATS' own shadeless "Cats Export Shader" - are
    replaced by a Principled BSDF with sane values. That is exactly what manually re-creating the
    node tree does, and it restores the look of almost every imported model.

    With ``force`` the graph is rebuilt even when it *looks* healthy - imported Principled nodes are
    unreliable in ways no heuristic catches (wrong metallic, engine-only values, dead node groups),
    and the rebuilt graph is what the textures actually describe.
    """
    rebuilt = 0
    for mat_slot in mesh.material_slots:
        material = mat_slot.material
        if material is None or not material.use_nodes or material.node_tree is None:
            continue
        if only is not None and material != only:
            continue
        if only is None and is_mmd_material(material):
            # The dedicated MMD pass uses mmd_base_tex and preserves its cutout.
            continue
        if not force and not material_looks_broken(material):
            continue
        tree = material.node_tree
        nodes, links = tree.nodes, tree.links
        if not any(n.type == 'TEX_IMAGE' and n.image is not None for n in nodes):
            # A textureless FBX hair-shadow layer can arrive as pure white metal.
            # There is no image to reconstruct, but its existing color is usable.
            output = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output), None)
            surface = output.inputs.get('Surface') if output else None
            shader = surface.links[0].from_node if surface and surface.is_linked else None
            if ('hairshadow' in material.name.casefold().replace('_', '')
                    and shader and shader.type == 'BSDF_PRINCIPLED'):
                metallic = shader.inputs.get('Metallic')
                if metallic and not metallic.is_linked and metallic.default_value >= 0.9:
                    metallic.default_value = 0.0
                    shader.inputs['Roughness'].default_value = 0.8
                    normal = shader.inputs.get('Normal')
                    if normal and normal.is_linked:
                        links.remove(normal.links[0])
                    material.metallic = 0.0
                    material.roughness = 0.8
                    rebuilt += 1
            continue

        # collect the textures by role before touching anything
        original_alpha = alpha_source_of(material)
        if original_alpha is not None and not image_alpha_needs_transparency(original_alpha.image):
            original_alpha = None  # an opaque alpha map is not transparency, just a mask channel
        diffuse = normal = packed = None
        for node in nodes:
            if node.type != 'TEX_IMAGE' or node.image is None:
                continue
            name = (node.image.name or '').lower()
            label = (node.label or '').lower()
            node_name = (node.name or '').lower()
            if 'mmd_base_tex' in node_name or 'maintexture' in label:
                diffuse = node
                continue
            if 'normal' in name or 'normal' in label or name.endswith('_n.png') or '_n.' in name:
                normal = normal or node
                continue
            if ('mask' in name or 'metal' in name or 'rough' in name or name.endswith('_m.png')
                    or '_m.' in name):
                packed = packed or node
                continue
            if diffuse is None:
                diffuse = node

        # every shader / output node goes, the texture nodes stay
        for node in [n for n in nodes if n.type in ('BSDF_PRINCIPLED', 'EMISSION', 'OUTPUT_MATERIAL',
                                                    'BSDF_DIFFUSE', 'BSDF_GLOSSY', 'MIX_SHADER',
                                                    'ADD_SHADER', 'BSDF_TRANSPARENT',
                                                    'BSDF_TOON', 'BSDF_HAIR')]:
            nodes.remove(node)

        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
        bsdf.label = 'Cats Export Shader'
        bsdf.location = (120, 0)
        inputs = bsdf.inputs
        inputs['Metallic'].default_value = 0.0
        inputs['Roughness'].default_value = 0.5
        if 'IOR' in inputs:
            inputs['IOR'].default_value = 1.45
        specular = Compat.principled_input(bsdf, 'Specular')
        if specular is not None:
            specular.default_value = 0.5
        if 'Alpha' in inputs:
            inputs['Alpha'].default_value = 1.0

        output = nodes.new('ShaderNodeOutputMaterial')
        output.label = 'Cats Export'
        output.location = (420, 0)
        links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])

        if diffuse is not None:
            links.new(diffuse.outputs['Color'], inputs['Base Color'])

            # Transparency has to survive the rebuild, but only a *real* cutout may drive it: an
            # opaque (or slightly faded, i.e. mask) diffuse alpha would make the whole model
            # transparent and washed out. A transparent channel on another texture (a dedicated
            # alpha map) is always kept.
            alpha_texture = original_alpha
            if alpha_texture is None and image_alpha_needs_transparency(diffuse.image):
                alpha_texture = diffuse
            if alpha_texture is not None and 'Alpha' in alpha_texture.outputs and 'Alpha' in inputs:
                links.new(alpha_texture.outputs['Alpha'], inputs['Alpha'])
        if normal is not None:
            normal_map = nodes.new('ShaderNodeNormalMap')
            normal_map.location = (-60, -320)
            links.new(normal.outputs['Color'], normal_map.inputs['Color'])
            links.new(normal_map.outputs['Normal'], inputs['Normal'])
        if packed is not None:
            separate = nodes.new('ShaderNodeSeparateColor')
            separate.location = (-60, -560)
            links.new(packed.outputs['Color'], separate.inputs['Color'])
            if 'Roughness' in inputs:
                links.new(separate.outputs['Green'], inputs['Roughness'])
            if 'Metallic' in inputs:
                links.new(separate.outputs['Blue'], inputs['Metallic'])
        rebuilt += 1
    return rebuilt


def make_materials_export_safe(mesh):
    """Leave exactly one clean ``Principled BSDF -> Material Output`` graph per material.

    Blender happily renders node groups, MMD shaders and several output nodes at once - other
    software does not. Unity, FBX pipelines and glTF viewers read the *active* output and expect the
    standard graph: base colour, alpha and normal textures linked straight into a Principled BSDF.
    A repaired model keeps CATS' "Cats Export" output and the exporter specific groups, so it looks
    perfect in Blender and arrives untextured or black in the next program. This is the pass that
    makes the result survive the export.
    """
    fixed = 0
    for mat_slot in mesh.material_slots:
        material = mat_slot.material
        if material is None or not material.use_nodes or material.node_tree is None:
            continue
        tree = material.node_tree
        outputs = [n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL']
        rebuild = False
        if not outputs:
            rebuild = True
        else:
            active = next((n for n in outputs if n.is_active_output), outputs[0])
            links = active.inputs['Surface'].links
            if not links or links[0].from_node.type != 'BSDF_PRINCIPLED':
                rebuild = True
        if rebuild and rebuild_material_nodes(mesh, force=True, only=material):
            fixed += 1
            outputs = [n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL']

        principled = next((n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        keep = None
        for node in outputs:
            links = node.inputs['Surface'].links
            if keep is None and links and links[0].from_node == principled:
                keep = node
        if keep is None:
            if principled is None:
                continue
            keep = tree.nodes.new('ShaderNodeOutputMaterial')
            keep.location = (420, 0)
            tree.links.new(principled.outputs['BSDF'], keep.inputs['Surface'])
        for node in outputs:
            if node != keep:
                tree.nodes.remove(node)
        try:
            keep.is_active_output = True
        except (AttributeError, TypeError):
            pass
    return fixed


def add_principled_shader(mesh):
    # This adds a principled shader and material output node in order for
    # Unity to automatically detect exported materials
    principled_shader_pos = (501, -500)
    output_shader_pos = (801, -500)
    principled_shader_label = 'Cats Export Shader'
    output_shader_label = 'Cats Export'

    for mat_slot in mesh.material_slots:
        if mat_slot.material and mat_slot.material.node_tree:
            if is_mmd_material(mat_slot.material):
                continue
            nodes = mat_slot.material.node_tree.nodes
            node_image = None
            node_image_count = 0

            # Check if the new nodes should be added and to which image node they should be attached to
            for node in nodes:
                # Cancel if the cats nodes are already found
                if node.type == 'BSDF_PRINCIPLED' and node.label == principled_shader_label:
                    node_image = None
                    break
                if node.type == 'OUTPUT_MATERIAL' and node.label == output_shader_label:
                    node_image = None
                    break

                # Skip if this node is not an image node
                if node.type != 'TEX_IMAGE':
                    continue
                node_image_count += 1

                # If an mmd_texture is found, link it to the principled shader later
                if node.name == 'mmd_base_tex' or node.label == 'MainTexture':
                    node_image = node
                    node_image_count = 0
                    break

                # This is an image node, so link it to the principled shader later
                node_image = node

            if not node_image or node_image_count > 1:
                continue

            # Create Principled BSDF node
            node_prinipled = nodes.new(type='ShaderNodeBsdfPrincipled')
            node_prinipled.label = 'Cats Export Shader'
            node_prinipled.location = principled_shader_pos
            Compat.principled_input(node_prinipled, 'Specular').default_value = 0
            node_prinipled.inputs['Roughness'].default_value = 0
            node_prinipled.inputs['Sheen Tint'].default_value = [0.0, 0.0, 0.0, 1.0]
            node_prinipled.inputs['Coat Roughness'].default_value = 0.0
            node_prinipled.inputs['IOR'].default_value = 0

            # Create Output node for correct image exports
            node_output = nodes.new(type='ShaderNodeOutputMaterial')
            node_output.label = 'Cats Export'
            node_output.location = output_shader_pos

            # Link nodes together
            mat_slot.material.node_tree.links.new(node_image.outputs['Color'], node_prinipled.inputs['Base Color'])
            mat_slot.material.node_tree.links.new(node_prinipled.outputs['BSDF'], node_output.inputs['Surface'])


def remove_toon_shader(mesh):
    for mat_slot in mesh.material_slots:
        if mat_slot.material and mat_slot.material.node_tree:
            nodes = mat_slot.material.node_tree.nodes
            for node in nodes:
                if node.name == 'mmd_toon_tex':
                    print('Toon tex removed from material', mat_slot.material.name)
                    nodes.remove(node)


def fix_mmd_shader(mesh):
    for mat_slot in mesh.material_slots:
        if mat_slot.material and mat_slot.material.node_tree:
            nodes = mat_slot.material.node_tree.nodes
            for node in nodes:
                if node.name == 'mmd_shader':
                    node.inputs['Reflect'].default_value = 1


def fix_vrm_shader(mesh):
    for mat_slot in mesh.material_slots:
        if mat_slot.material and mat_slot.material.node_tree:
            is_vrm_mat = False
            nodes = mat_slot.material.node_tree.nodes
            for node in nodes:
                if hasattr(node, 'node_tree') and 'MToon_unversioned' in node.node_tree.name:
                    node.location[0] = 200
                    node.inputs['ReceiveShadow_Texture_alpha'].default_value = -10000
                    node.inputs['ShadeTexture'].default_value = (1.0, 1.0, 1.0, 1.0)
                    node.inputs['Emission_Texture'].default_value = (0.0, 0.0, 0.0, 0.0)
                    node.inputs['SphereAddTexture'].default_value = (0.0, 0.0, 0.0, 0.0)

                    # Support typo in old vrm importer
                    node_input = node.inputs.get('NomalmapTexture')
                    if not node_input:
                        node_input = node.inputs.get('NormalmapTexture')
                    node_input.default_value = (1.0, 1.0, 1.0, 1.0)

                    is_vrm_mat = True
                    break
            if not is_vrm_mat:
                continue

            nodes_to_keep = ['DiffuseColor', 'MainTexture', 'Emission_Texture']
            if 'HAIR' in mat_slot.material.name:
                nodes_to_keep = ['DiffuseColor', 'MainTexture', 'Emission_Texture', 'SphereAddTexture']

            for node in nodes:
                # Delete all unneccessary nodes
                if 'RGB' in node.name \
                        or 'Value' in node.name \
                        or 'Image Texture' in node.name \
                        or 'UV Map' in node.name \
                        or 'Mapping' in node.name:
                    if node.label not in nodes_to_keep:
                        for output in node.outputs:
                            for link in output.links:
                                mat_slot.material.node_tree.links.remove(link)
                        continue


__all__ = ['alpha_source_of', 'fix_fbx_material_transparency', 'clean_material_names', 'update_material_list', 'unify_materials', 'material_looks_broken', 'is_mmd_material', 'repair_materials', 'suppress_duplicate_shadow_materials', 'separate_mmd_overlay_faces', 'mark_duplicate_shadow_surfaces', 'remove_marked_duplicate_shadows', 'remove_joined_duplicate_shadow_faces', 'rebuild_mmd_material_nodes', 'rebuild_material_nodes', 'make_materials_export_safe', 'add_principled_shader', 'remove_toon_shader', 'fix_mmd_shader', 'fix_vrm_shader']

def _wire_common(namespace):
    """Bind the completed common namespace after circular-safe import."""
    globals().update(namespace)
