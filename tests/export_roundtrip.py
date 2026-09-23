"""Export the repaired model to glTF and inspect what OTHER software receives."""
import bpy, sys, builtins, os, json

_p = builtins.print


def print(*a, **k):
    k['flush'] = True
    _p('MARK', *a, **k)


target = sys.argv[sys.argv.index('--') + 1:][0]
export_path = sys.argv[sys.argv.index('--') + 2:][0]

for module in ('bl_ext.blender_org.vrm', 'bl_ext.user_default.mmd_tools'):
    try:
        bpy.ops.preferences.addon_enable(module=module)
    except Exception:
        pass
bpy.ops.preferences.addon_enable(module='cats')
from cats.tools import common as Common
if os.path.splitext(target)[1].lower() == '.blend':
    bpy.ops.wm.open_mainfile(filepath=target)
    bpy.ops.preferences.addon_enable(module='cats')
else:
    bpy.ops.cats_importer.import_any_model(filepath=target)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
scene = bpy.context.scene
Common.unselect_all()
Common.set_active(arm)
scene.armature = arm.name
scene.repair_model_scope = 'FULL'
scene.repair_model_type = 'AUTO'
scene.repair_preserve_ik = False
scene.repair_preserve_fk = False
scene.repair_preserve_constraints = False
print('fix ->', bpy.ops.cats_armature.fix())

print('--- in Blender after the fix')
for material in bpy.data.materials:
    if not material.use_nodes:
        continue
    tree = material.node_tree
    outputs = [n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL']
    active = next((n for n in outputs if n.is_active_output), None)
    source = active.inputs['Surface'].links[0].from_node.type if active and active.inputs['Surface'].links else None
    bsdf = next((n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    base = 'tex' if bsdf and bsdf.inputs['Base Color'].is_linked else ('flat' if bsdf else 'none')
    alpha = 'tex' if bsdf and bsdf.inputs['Alpha'].is_linked else ('1.0' if bsdf else 'none')
    print('    %-34s outputs=%d active_src=%-16s base=%-5s alpha=%s' % (
        material.name, len(outputs), source, base, alpha))

if os.path.exists(export_path):
    os.remove(export_path)
bpy.ops.export_scene.gltf(filepath=export_path, export_format='GLB', use_selection=False)
print('exported: %s (%d bytes)' % (export_path, os.path.getsize(export_path)))

# what did the exporter actually write?
import struct
with open(export_path, 'rb') as fh:
    data = fh.read()
length = struct.unpack_from('<I', data, 8)[0]
chunk_length, chunk_type = struct.unpack_from('<II', data, 12)
gltf = json.loads(data[20:20 + chunk_length].decode('utf-8'))
print('--- what other software sees (glTF)')
print('    images=%d materials=%d meshes=%d' % (
    len(gltf.get('images', [])), len(gltf.get('materials', [])), len(gltf.get('meshes', []))))
for material in gltf.get('materials', []):
    pbr = material.get('pbrMetallicRoughness', {})
    base = pbr.get('baseColorTexture')
    alpha_mode = material.get('alphaMode', 'OPAQUE')
    normal = material.get('normalTexture')
    metallic = pbr.get('metallicFactor', 1.0)
    rough = pbr.get('roughnessFactor', 1.0)
    print('    %-34s baseColorTex=%s alphaMode=%-7s normalTex=%s metallic=%.2f roughness=%.2f' % (
        material.get('name'), 'yes' if base else 'NO', alpha_mode,
        'yes' if normal else 'no', metallic, rough))
