"""Stress test: the heaviest models, back to back, with timing and memory."""
import bpy
import builtins
import os
import sys
import time

_p = builtins.print


def print(*a, **k):
    k['flush'] = True
    _p('MARK', *a, **k)


targets = sys.argv[sys.argv.index('--') + 1:]
for module in ('bl_ext.blender_org.vrm', 'bl_ext.user_default.mmd_tools'):
    try:
        bpy.ops.preferences.addon_enable(module=module)
    except Exception:
        pass
bpy.ops.preferences.addon_enable(module='cats')
from cats.tools import common as Common

for target in targets:
    if not os.path.exists(target):
        print('MISSING %s' % target)
        continue
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.preferences.addon_enable(module='cats')
    started = time.time()
    try:
        bpy.ops.cats_importer.import_any_model(filepath=target)
    except Exception as error:
        print('%-34s IMPORT FAILED %s: %s' % (os.path.basename(target), type(error).__name__, error))
        continue
    imported = time.time() - started
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    if not arms:
        print('%-34s no armature (objects=%d)' % (os.path.basename(target), len(bpy.data.objects)))
        continue
    armature = max(arms, key=lambda o: len(o.data.bones))
    meshes = [o for o in bpy.data.objects if o.type == 'MESH']
    keys = sum(len(m.data.shape_keys.key_blocks) for m in meshes if m.data.shape_keys)
    print('--- %s: objects=%d meshes=%d bones=%d shapekeys=%d import=%.1fs' % (
        os.path.basename(target)[:40], len(bpy.data.objects), len(meshes),
        len(armature.data.bones), keys, imported))

    scene = bpy.context.scene
    Common.unselect_all()
    Common.set_active(armature)
    scene.armature = armature.name
    scene.repair_model_scope = 'FULL'
    scene.repair_model_type = 'AUTO'
    scene.repair_preserve_ik = False
    scene.repair_preserve_fk = False
    scene.repair_preserve_constraints = False
    started = time.time()
    try:
        result = bpy.ops.cats_armature.fix()
    except Exception as error:
        print('    FIX FAILED after %.1fs: %s: %s' % (time.time() - started, type(error).__name__, error))
        continue
    elapsed = time.time() - started
    print('    fix %s in %.1fs -> objects=%d bones=%d meshes=%d' % (
        result, elapsed, len(bpy.data.objects),
        len([o for o in bpy.data.objects if o.type == 'ARMATURE'][0].data.bones), len(
            [o for o in bpy.data.objects if o.type == 'MESH'])))

    # second pass on the same, already repaired file (repeat use)
    started = time.time()
    try:
        result = bpy.ops.cats_armature.fix()
        print('    second fix %s in %.1fs (repeat use)' % (result, time.time() - started))
    except Exception as error:
        print('    second fix FAILED: %s: %s' % (type(error).__name__, error))

    # stress: every manual operator on the repaired model, back to back
    bpy.ops.cats_manual.start_pose_mode()
    bpy.ops.cats_armature.fix()
    bpy.ops.cats_manual.stop_pose_mode()
    print('    pose mode + re-fix ok')

print('=== STRESS DONE')
