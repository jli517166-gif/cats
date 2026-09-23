"""Toggle matrix with the REAL property names (discovered from the live scene)."""
import bpy
import builtins
import sys

_p = builtins.print


def print(*a, **k):
    k['flush'] = True
    _p('MARK', *a, **k)


target = sys.argv[sys.argv.index('--') + 1:][0]
for module in ('bl_ext.blender_org.vrm', 'bl_ext.user_default.mmd_tools'):
    try:
        bpy.ops.preferences.addon_enable(module=module)
    except Exception:
        pass
bpy.ops.preferences.addon_enable(module='cats')
from cats.tools import common as Common


def prepare():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.preferences.addon_enable(module='cats')
    bpy.ops.cats_importer.import_any_model(filepath=target)
    scene = bpy.context.scene
    armature = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    Common.unselect_all()
    Common.set_active(armature)
    scene.armature = armature.name
    scene.repair_model_scope = 'FULL'
    scene.repair_model_type = 'AUTO'
    bpy.ops.cats_armature.fix()
    return scene


def metrics():
    meshes = [o for o in bpy.data.objects if o.type == 'MESH']
    triangles = 0
    for mesh in meshes:
        mesh.data.calc_loop_triangles()
        triangles += len(mesh.data.loop_triangles)
    keys = sum(len(m.data.shape_keys.key_blocks) for m in meshes if m.data.shape_keys)
    groups = sum(len(m.vertex_groups) for m in meshes)
    return '%d obj / %d mesh / %d tris / %d groups / %d keys' % (
        len(bpy.data.objects), len(meshes), triangles, groups, keys)


def select_meshes():
    meshes = [o for o in bpy.data.objects if o.type == 'MESH']
    Common.unselect_all()
    for mesh in meshes:
        mesh.select_set(True)
    if meshes:
        bpy.context.view_layer.objects.active = meshes[0]


def case(label, settings, operator):
    scene = prepare()
    for name, value in settings.items():
        if not hasattr(scene, name):
            print('   %-38s !! 属性不存在 %s' % (label, name))
            return
        try:
            setattr(scene, name, value)
        except Exception as error:
            print('   %-38s !! 设置 %s=%s 失败: %s' % (label, name, value, error))
            return
    select_meshes()
    before = metrics()
    try:
        result = bpy.ops.cats_manual.join_meshes() if operator == 'join' else eval('bpy.ops.%s()' % operator)
    except Exception as error:
        print('   %-38s FAILED %s: %s' % (label, type(error).__name__, error))
        return
    print('   %-38s %-14s %s -> %s' % (label, str(result), before, metrics()))


print('=== 合并网格：keep_merged_bones / merge_visible_meshes_only')
case('join keep_merged_bones=False', {'keep_merged_bones': False}, 'join')
case('join keep_merged_bones=True', {'keep_merged_bones': True}, 'join')
case('join merge_visible_meshes_only=True', {'merge_visible_meshes_only': True}, 'join')
case('join keep_twist_bones=True', {'keep_twist_bones': True}, 'join')
case('join keep_end_bones=True', {'keep_end_bones': True}, 'join')

print('=== 减面：decimation_mode × decimate_fingers × 动画权重')
for mode in ('SMART', 'SAFE', 'HALF', 'FULL'):
    case('decimate mode=%s' % mode, {'decimation_mode': mode}, 'cats_decimation.auto_decimate')
case('decimate SMART + fingers', {'decimation_mode': 'SMART', 'decimate_fingers': True},
     'cats_decimation.auto_decimate')
case('decimate SMART + anim weight', {'decimation_mode': 'SMART', 'decimation_animation_weighting': True},
     'cats_decimation.auto_decimate')
case('decimate + remove_doubles off', {'decimation_mode': 'SMART', 'decimation_remove_doubles': False},
     'cats_decimation.auto_decimate')

print('=== 预设与清理')
case('preset good', {}, 'cats_decimation.preset_good')
case('preset exact/quest', {}, 'cats_decimation.preset_quest')
case('remove zero weight bones (on)', {'remove_zero_weight': True}, 'cats_manual.remove_zero_weight_bones')
case('remove zero weight groups', {}, 'cats_manual.remove_zero_weight_groups')
case('remove doubles', {}, 'cats_manual.remove_doubles')
case('eye tracking', {}, 'cats_eyes.create_eye_tracking')
case('viseme', {}, 'cats_viseme.create')
case('root bone', {}, 'cats_root.create_root')
case('shape key to basis', {}, 'cats_shapekey.shape_key_to_basis')
case('combine materials', {}, 'cats_material.combine_mats')
case('translate all', {}, 'cats_translate.all')
case('copy protection off', {}, 'cats_copyprotection.disable')
case('pose to rest', {}, 'cats_manual.pose_to_rest')
print('=== TOGGLE MATRIX DONE')
