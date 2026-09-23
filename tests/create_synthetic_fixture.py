"""Create the deterministic Blender scene used by the headless matrix."""
import os
import sys

import bpy


argv = sys.argv[sys.argv.index('--') + 1:]
output = os.path.abspath(argv[0])
os.makedirs(os.path.dirname(output), exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.preferences.addon_enable(module='cats')

bones = [
    ('Hips', None, (0, 0, 1.0), (0, 0, 1.1)),
    ('Spine', 'Hips', (0, 0, 1.1), (0, 0, 1.25)),
    ('Chest', 'Spine', (0, 0, 1.25), (0, 0, 1.35)),
    ('UpperChest', 'Chest', (0, 0, 1.35), (0, 0, 1.42)),
    ('Neck', 'UpperChest', (0, 0, 1.42), (0, 0, 1.5)),
    ('Head', 'Neck', (0, 0, 1.5), (0, 0, 1.7)),
    ('Eye_L', 'Head', (0.03, 0.07, 1.6), (0.03, 0.09, 1.6)),
    ('Eye_R', 'Head', (-0.03, 0.07, 1.6), (-0.03, 0.09, 1.6)),
    ('Left shoulder', 'UpperChest', (0.02, 0, 1.38), (0.12, 0, 1.38)),
    ('Left arm', 'Left shoulder', (0.12, 0, 1.38), (0.30, 0, 1.30)),
    ('Left elbow', 'Left arm', (0.30, 0, 1.30), (0.45, 0, 1.25)),
    ('Left wrist', 'Left elbow', (0.45, 0, 1.25), (0.55, 0, 1.20)),
    ('Right shoulder', 'UpperChest', (-0.02, 0, 1.38), (-0.12, 0, 1.38)),
    ('Right arm', 'Right shoulder', (-0.12, 0, 1.38), (-0.30, 0, 1.30)),
    ('Right elbow', 'Right arm', (-0.30, 0, 1.30), (-0.45, 0, 1.25)),
    ('Right wrist', 'Right elbow', (-0.45, 0, 1.25), (-0.55, 0, 1.20)),
    ('Left leg', 'Hips', (0.05, 0, 1.0), (0.05, 0, 0.6)),
    ('Left knee', 'Left leg', (0.05, 0, 0.6), (0.05, 0, 0.25)),
    ('Left ankle', 'Left knee', (0.05, 0, 0.25), (0.05, 0.05, 0.05)),
    ('Right leg', 'Hips', (-0.05, 0, 1.0), (-0.05, 0, 0.6)),
    ('Right knee', 'Right leg', (-0.05, 0, 0.6), (-0.05, 0, 0.25)),
    ('Right ankle', 'Right knee', (-0.05, 0, 0.25), (-0.05, 0.05, 0.05)),
    ('HairA_01', 'Head', (0.00, -0.05, 1.68), (0.00, -0.06, 1.62)),
    ('HairA_02', 'HairA_01', (0.00, -0.06, 1.62), (0.00, -0.07, 1.56)),
    ('HairB_01', 'Head', (0.06, -0.05, 1.68), (0.06, -0.06, 1.62)),
    ('HairB_02', 'HairB_01', (0.06, -0.06, 1.62), (0.06, -0.07, 1.56)),
]

armature_data = bpy.data.armatures.new('Armature')
armature = bpy.data.objects.new('Armature', armature_data)
bpy.context.collection.objects.link(armature)
bpy.context.view_layer.objects.active = armature
bpy.ops.object.mode_set(mode='EDIT')
for name, parent, head, tail in bones:
    bone = armature_data.edit_bones.new(name)
    bone.head = head
    bone.tail = tail
    if parent:
        bone.parent = armature_data.edit_bones[parent]
bpy.ops.object.mode_set(mode='OBJECT')

bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=0.6, location=(0, 0, 1.0))
mesh = bpy.context.active_object
mesh.name = 'Body'
mesh.data.name = 'BodyMesh'
mesh.parent = armature
mesh.modifiers.new('Armature', 'ARMATURE').object = armature

bpy.ops.mesh.primitive_cube_add(size=0.2, location=(0.4, 0, 1.2))
accessory = bpy.context.active_object
accessory.name = 'Accessory'
accessory.parent = armature
accessory.modifiers.new('Armature', 'ARMATURE').object = armature

bpy.ops.mesh.primitive_cube_add(size=0.3, location=(-0.4, 0, 1.2))
bpy.context.active_object.name = 'LooseMesh'
second_data = bpy.data.armatures.new('Armature2')
second = bpy.data.objects.new('Armature2', second_data)
bpy.context.collection.objects.link(second)

for name, _, _, _ in bones:
    mesh.vertex_groups.new(name=name)
mesh.vertex_groups['Eye_L'].add(list(range(0, 30)), 1.0, 'REPLACE')
mesh.vertex_groups['Eye_R'].add(list(range(30, 60)), 1.0, 'REPLACE')
vertex_count = len(mesh.data.vertices)
step = max(1, vertex_count // (len(bones) + 1))
for index, (name, _, _, _) in enumerate(bones):
    start = (index * step) % vertex_count
    end = min(start + step, vertex_count)
    if end > start:
        mesh.vertex_groups[name].add(list(range(start, end)), 1.0, 'REPLACE')

material = bpy.data.materials.new('BodyMat')
material.use_nodes = True
mesh.data.materials.append(material)
accessory_material = bpy.data.materials.new('AccMat')
accessory_material.use_nodes = True
accessory.data.materials.append(accessory_material)

for index, shape in enumerate(('Wink_L', 'Wink_R', 'Lowlid_L', 'Lowlid_R', 'Mouth_A', 'Mouth_O', 'Mouth_Ch', 'Smile')):
    key = mesh.shape_key_add(name=shape, from_mix=False)
    offset = (index + 1) * 0.002
    for vertex_index in range(index * 10, index * 10 + 10):
        if vertex_index < len(key.data):
            key.data[vertex_index].co.x += offset
            key.data[vertex_index].co.y += offset
mesh.active_shape_key_index = 0

scene = bpy.context.scene
scene.armature = armature.name
scene.head = 'Head'
scene.eye_left = 'Eye_L'
scene.eye_right = 'Eye_R'
scene.mesh_name_eye = 'Body'
scene.mesh_name_viseme = 'Body'
scene.merge_mesh = 'Body'
scene.wink_left = 'Wink_L'
scene.wink_right = 'Wink_R'
scene.lowerlid_left = 'Lowlid_L'
scene.lowerlid_right = 'Lowlid_R'
scene.mouth_a = 'Mouth_A'
scene.mouth_o = 'Mouth_O'
scene.mouth_ch = 'Mouth_Ch'
scene.disable_eye_blinking = False
scene.disable_eye_movement = False

bpy.ops.wm.save_as_mainfile(filepath=output)
print('SYNTHETIC_FIXTURE=%s' % output, flush=True)
