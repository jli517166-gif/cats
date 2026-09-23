"""Measure import, first repair and repeat repair with shape-key timing."""
import json
import hashlib
import os
import sys
import time

import bpy


target, output = sys.argv[sys.argv.index('--') + 1:]
target = os.path.abspath(target)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.preferences.addon_enable(module='cats')
started = time.perf_counter()
import_result = sorted(bpy.ops.cats_importer.import_any_model(filepath=target))
import_seconds = time.perf_counter() - started

from cats.tools import common as Common


def counts():
    armatures = [obj for obj in bpy.data.objects if obj.type == 'ARMATURE']
    meshes = [obj for obj in bpy.data.objects if obj.type == 'MESH']
    shape_key_names = [key.name for obj in meshes if obj.data.shape_keys
                       for key in obj.data.shape_keys.key_blocks]
    return {
        'bones': sum(len(obj.data.bones) for obj in armatures),
        'vertices': sum(len(obj.data.vertices) for obj in meshes),
        'materials': len(bpy.data.materials),
        'shape_keys': sum(len(obj.data.shape_keys.key_blocks)
                          for obj in meshes if obj.data.shape_keys),
        'shape_key_order_sha256': hashlib.sha256(
            '\0'.join(shape_key_names).encode('utf-8')).hexdigest(),
    }


armatures = [obj for obj in bpy.data.objects if obj.type == 'ARMATURE']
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

phase = 'setup'
sort_events = []
original_sort = Common.sort_shape_keys
save_events = []
original_save = Common.save_shapekey_order


def timed_sort(mesh_name, shape_key_order=None):
    mesh = bpy.data.objects.get(mesh_name)
    key_names = ([key.name for key in mesh.data.shape_keys.key_blocks]
                 if mesh and mesh.data.shape_keys else [])
    basis_name = key_names[0] if key_names else ''
    target_order = [
        basis_name, 'vrc.blink_left', 'vrc.blink_right', 'vrc.lowerlid_left',
        'vrc.lowerlid_right', 'vrc.v_aa', 'vrc.v_ch', 'vrc.v_dd', 'vrc.v_e',
        'vrc.v_ff', 'vrc.v_ih', 'vrc.v_kk', 'vrc.v_nn', 'vrc.v_oh',
        'vrc.v_ou', 'vrc.v_pp', 'vrc.v_rr', 'vrc.v_sil', 'vrc.v_ss',
        'vrc.v_th', 'Basis Original',
    ]
    for name in shape_key_order or ():
        if name not in target_order and name != basis_name:
            target_order.append(name)
    for name in key_names:
        if name not in target_order:
            target_order.append(name)
    key_name_set = set(key_names)
    existing_order = [name for name in target_order if name in key_name_set]
    first_difference = next((index for index, names in enumerate(zip(key_names, existing_order))
                             if names[0] != names[1]), None)
    index_by_name = {name: index for index, name in enumerate(key_names)}
    indices = [index_by_name[name] for name in existing_order]
    needed_steps = sum(indices[i] > indices[j]
                       for i in range(len(indices)) for j in range(i + 1, len(indices)))
    started_sort = time.perf_counter()
    result = original_sort(mesh_name, shape_key_order)
    elapsed_sort = time.perf_counter() - started_sort
    key_count = len(mesh.data.shape_keys.key_blocks) if mesh and mesh.data.shape_keys else 0
    sort_events.append({
        'phase': phase,
        'mesh': mesh_name,
        'shape_keys': key_count,
        'seconds': round(elapsed_sort, 6),
        'requested_order': len(shape_key_order or ()),
        'already_ordered': key_names == existing_order,
        'first_difference': first_difference,
        'needed_steps': needed_steps,
    })
    return result


Common.sort_shape_keys = timed_sort


def timed_save(mesh_name, force=False):
    started_save = time.perf_counter()
    result = original_save(mesh_name, force=force)
    save_events.append({
        'phase': phase,
        'mesh': mesh_name,
        'force': force,
        'seconds': round(time.perf_counter() - started_save, 6),
    })
    return result


Common.save_shapekey_order = timed_save
import_counts = counts()
repairs = []
for current_phase in ('first', 'repeat'):
    phase = current_phase
    started = time.perf_counter()
    result = sorted(bpy.ops.cats_armature.fix())
    elapsed = time.perf_counter() - started
    repairs.append({
        'phase': current_phase,
        'result': result,
        'seconds': round(elapsed, 6),
        'counts': counts(),
    })

payload = {
    'target': target,
    'import_result': import_result,
    'import_seconds': round(import_seconds, 6),
    'import_counts': import_counts,
    'repairs': repairs,
    'sort_events': sort_events,
    'save_events': save_events,
}
with open(output, 'w', encoding='utf-8') as handle:
    json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
print('PERFORMANCE_PROBE=%s' % json.dumps(payload, ensure_ascii=False, sort_keys=True), flush=True)
