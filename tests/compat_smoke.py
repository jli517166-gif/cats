"""Runtime checks for the CATS Blender compatibility boundary."""
import bpy


bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.preferences.addon_enable(module='cats')

from cats.tools import compat


material = bpy.data.materials.new('CompatMaterial')
material.use_nodes = True
assert compat.set_material_blend_mode(material, 'CLIP')
if hasattr(material, 'surface_render_method'):
    assert material.surface_render_method == 'DITHERED'

principled = next(node for node in material.node_tree.nodes
                  if node.type == 'BSDF_PRINCIPLED')
specular = compat.principled_input(principled, 'Specular')
emission = compat.principled_input(principled, 'Emission')
assert specular is not None and specular.name in {'Specular', 'Specular IOR Level'}
assert emission is not None and emission.name in {'Emission', 'Emission Color'}

bpy.ops.mesh.primitive_cube_add()
mesh = bpy.context.active_object
mesh.shape_key_add(name='Basis')
mesh.shape_key_add(name='First')
mesh.shape_key_add(name='Second')
mesh.active_shape_key_index = 2
assert 'FINISHED' in compat.move_active_shape_key('TOP')
assert [key.name for key in mesh.data.shape_keys.key_blocks] == ['Basis', 'Second', 'First']

armature_data = bpy.data.armatures.new('CompatArmature')
armature = bpy.data.objects.new('CompatArmature', armature_data)
bpy.context.collection.objects.link(armature)
bpy.context.view_layer.objects.active = armature
bpy.ops.object.mode_set(mode='EDIT')
bone = armature_data.edit_bones.new('Driven')
bone.head = (0, 0, 0)
bone.tail = (0, 0, 1)
bpy.ops.object.mode_set(mode='POSE')
pose_bone = armature.pose.bones['Driven']
pose_bone.driver_add('location', 0)
assert len(compat.iter_pose_bone_drivers(pose_bone)) == 1
assert len(compat.iter_drivers(armature)) == 1

print('COMPAT_SMOKE=PASS blend=%s specular=%s emission=%s shape_keys=%s drivers=1' % (
    getattr(material, 'surface_render_method', getattr(material, 'blend_method', 'unknown')),
    specular.name,
    emission.name,
    ','.join(key.name for key in mesh.data.shape_keys.key_blocks)), flush=True)
