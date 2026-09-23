"""Capture exact model counts before and after Fix Model for refactor parity."""
import json
import os
import sys
import time

import bpy


mode, target, output = sys.argv[sys.argv.index('--') + 1:]


def signature(tag):
    meshes = [obj for obj in bpy.data.objects if obj.type == 'MESH']
    armatures = [obj for obj in bpy.data.objects if obj.type == 'ARMATURE']
    return {
        'tag': tag,
        'objects': len(bpy.data.objects),
        'armatures': len(armatures),
        'bones': sum(len(obj.data.bones) for obj in armatures),
        'meshes': len(meshes),
        'vertices': sum(len(obj.data.vertices) for obj in meshes),
        'materials': len(bpy.data.materials),
        'material_slots': sum(len(obj.material_slots) for obj in meshes),
        'shape_keys': sum(len(obj.data.shape_keys.key_blocks)
                          for obj in meshes if obj.data.shape_keys),
    }


bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.preferences.addon_enable(module='cats')
if mode == 'open':
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(target))
    bpy.ops.preferences.addon_enable(module='cats')
else:
    result = bpy.ops.cats_importer.import_any_model(filepath=os.path.abspath(target))
    if 'FINISHED' not in result:
        raise RuntimeError('import failed: %r' % (result,))

from cats.tools import common as Common

before = signature('before')
armatures = [obj for obj in bpy.data.objects if obj.type == 'ARMATURE']
if not armatures:
    raise RuntimeError('no armature after loading %s' % target)
armature = max(armatures, key=lambda obj: len(obj.data.bones))
Common.unselect_all()
Common.set_active(armature)
scene = bpy.context.scene
scene.armature = armature.name
scene.repair_model_scope = 'FULL'
scene.repair_model_type = 'AUTO'
scene.repair_preserve_ik = False
scene.repair_preserve_fk = False
scene.repair_preserve_constraints = False
started = time.perf_counter()
fix_result = sorted(bpy.ops.cats_armature.fix())
elapsed = time.perf_counter() - started
after = signature('after')

payload = {
    'mode': mode,
    'target': os.path.abspath(target),
    'fix_result': fix_result,
    'fix_seconds': round(elapsed, 6),
    'before': before,
    'after': after,
}
with open(output, 'w', encoding='utf-8') as handle:
    json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
print('MODEL_SIGNATURE=%s' % json.dumps(payload, ensure_ascii=False, sort_keys=True), flush=True)
