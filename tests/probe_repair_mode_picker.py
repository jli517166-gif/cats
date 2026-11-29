"""Exercise the repair mode picker and prove that the surface-only mode stays local."""

import importlib
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import bpy


def check_picker(addon):
    """Check the saved identifiers and ensure every mode is accessible exactly once."""
    menu = importlib.import_module(addon + '.ui.repair_modes')
    scene = bpy.context.scene
    enum = scene.bl_rna.properties['repair_model_scope'].enum_items
    assert [item.identifier for item in enum] == [
        'FULL', 'SAFE', 'SIMPLE', 'ARMATURE', 'WEIGHTS', 'MATERIALS', 'CLEANUP',
        'CUSTOM', 'AXES', 'VRCHAT', 'VRM', 'ANIMATION', 'TARGETED', 'NAMES', 'SURFACE', 'DISPLAY_AXES',
    ]
    assert scene.repair_model_scope == 'TARGETED'

    choices = []
    layout = SimpleNamespace(
        label=lambda **kwargs: None, separator=lambda: None,
        prop_enum=lambda scene, prop, identifier: choices.append(identifier),
    )
    menu.RepairModeMenu.draw(SimpleNamespace(layout=layout), bpy.context)
    assert choices[0] == 'TARGETED'
    assert sorted(choices) == sorted(item.identifier for item in enum if item.identifier != 'ANIMATION')
    assert 'prepare' in dir(bpy.ops.cats_animation)
    for scope in choices:
        scene.repair_model_scope = scope
        assert menu.repair_effects(scene)
    scene.repair_model_scope = 'SIMPLE'
    scene.repair_simple_join_meshes = False
    assert 'drop_controls' in menu.repair_effects(scene) and 'merge_meshes' not in menu.repair_effects(scene)
    scene.repair_simple_join_meshes = True
    assert 'merge_meshes' in menu.repair_effects(scene)
    scene.repair_model_scope = 'ANIMATION'
    assert {'simple_animation', 'generate_controls'}.issubset(menu.repair_effects(scene))
    assert 'keep_source_rig' not in menu.repair_effects(scene)
    scene.repair_model_scope = 'FULL'
    assert {'convert_rig', 'merge_meshes'}.issubset(menu.repair_effects(scene))
    scene.repair_preserve_ik = True
    assert 'protect_controls' in menu.repair_effects(scene)
    assert not {'convert_rig', 'merge_meshes'}.intersection(menu.repair_effects(scene))
    scene.repair_preserve_ik = False
    scene.repair_model_scope = 'MATERIALS'
    assert 'keep_rig' in menu.repair_effects(scene) and 'possible_axes' not in menu.repair_effects(scene)
    scene.repair_model_scope = 'SURFACE'
    assert set(menu.repair_effects(scene)) == {'surface', 'keep_rig', 'keep_physics'}
    scene.repair_model_scope = 'DISPLAY_AXES'
    assert menu.repair_effects(scene) == ['display_axes']
    scene.repair_model_scope = 'VRM'
    assert not scene.repair_clear_vrm_physics and 'vrm_physics' not in menu.repair_effects(scene)
    scene.repair_clear_vrm_physics = True
    assert 'vrm_physics' in menu.repair_effects(scene)
    print('MODE_PICKER_OK', bpy.app.version_string, len(choices), 'preservation overrides and join warnings')


def check_surface(addon, pmx):
    """Use a real PMX to prove UV and material correction leaves bones, weights and physics intact."""
    physics = importlib.import_module(addon + '.tools.mmd_physics')
    common = importlib.import_module(addon + '.tools.common')
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    assert bpy.ops.mmd_tools.import_model(files=[{'name': pmx.name}], directory=str(pmx.parent),
                                         scale=0.08, types={'MESH', 'ARMATURE', 'MORPHS', 'PHYSICS'}) == {'FINISHED'}
    rig, = (obj for obj in bpy.context.view_layer.objects if obj.type == 'ARMATURE')
    bpy.context.scene.armature = rig.name
    bpy.context.view_layer.objects.active = rig
    mesh, = [mesh for mesh in common.get_meshes_objects(armature_name=rig.name, check=False)
             if not physics.is_physics_object(mesh)]

    # The repair intentionally skips shared mesh data. Use an isolated test mesh
    # so this fixture exercises writing the UV as well as protecting PMX objects.
    if mesh.data.users > 1:
        mesh.data = mesh.data.copy()
    uv_layer = mesh.data.uv_layers[0]
    other_uv = uv_layer.uv[0].vector[1]
    uv_layer.uv[0].vector[0] = float('nan')
    assert math.isnan(uv_layer.uv[0].vector[0])
    material = bpy.data.materials.new('Public regression diffuse')
    material.use_nodes = True
    tree = material.node_tree
    shader = next(node for node in tree.nodes if node.type == 'BSDF_PRINCIPLED')
    texture = tree.nodes.new('ShaderNodeTexImage')
    texture.image = bpy.data.images.new('TestAvatar_D.png', width=1, height=1)
    tree.links.new(texture.outputs['Color'], shader.inputs['Base Color'])
    shader.inputs['Metallic'].default_value = 1.0
    mesh.data.materials.append(material)

    scene = bpy.context.scene
    scene.repair_model_scope = 'SURFACE'
    scene.repair_apply_geometry_modifiers = True
    scene.repair_remove_duplicate_shadows = True
    scene.repair_separate_mmd_overlays = True

    def identity():
        """Capture original rig and PMX data independently from material changes."""
        return ([tuple(row) for row in rig.matrix_world],
                [(bone.name, bone.parent.name if bone.parent else '',
                  tuple(tuple(row) for row in bone.matrix_local)) for bone in rig.data.bones],
                [(bone.name, c.name, c.type) for bone in rig.pose.bones for c in bone.constraints],
                len(mesh.data.vertices), len(mesh.data.polygons),
                [tuple((weight.group, weight.weight) for weight in vertex.groups) for vertex in mesh.data.vertices],
                [[obj.name for obj in group] for group in physics.model_physics(rig)])

    before = identity()
    assert all(before[-1])
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}
    assert before == identity()
    assert tuple(uv_layer.uv[0].vector) == (0.0, other_uv)
    assert shader.inputs['Metallic'].default_value == 0.0
    print('SURFACE_ONLY_OK', bpy.app.version_string, len(before[1]), len(before[2]), before[3:5],
          list(map(len, before[-1])), '1 UV and 1 material input corrected')


def main():
    """Run against extracted packages as well as the candidate checkout."""
    source, path, *modules = sys.argv[sys.argv.index('--') + 1:]
    addon = modules[0] if modules else 'cats'
    sys.path.insert(0, source)
    assert bpy.ops.preferences.addon_enable(module='bl_ext.user_default.mmd_tools') == {'FINISHED'}
    assert bpy.ops.preferences.addon_enable(module=addon) == {'FINISHED'}
    assert importlib.import_module(addon).bl_info['version'] == (5, 0, 28)
    check_picker(addon)
    check_surface(addon, Path(path))


if __name__ == '__main__':
    main()
