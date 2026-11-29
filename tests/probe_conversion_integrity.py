"""Regression tests for structural conversion, native VRM mappings and target-mode input validation."""
import json
from pathlib import Path
import sys

import bpy

source, helpers, case, filename, output = sys.argv[sys.argv.index('--')+1:]
sys.path[:0] = [source, helpers]
from verify_repair import activate, armature_for_scene, open_fixture
for module in ('bl_ext.user_default.mmd_tools', 'bl_ext.blender_org.vrm', 'cats'):
    assert bpy.ops.preferences.addon_enable(module=module) == {'FINISHED'}
from cats.tools import common, vrm_setup
open_fixture(None if filename == 'synthetic' else Path(filename))
rig = armature_for_scene()
activate(rig)
scene = bpy.context.scene
result = {'case':case}
if case == 'maintenance':
    from cats.tools.armature import maintain_conversion_hierarchy
    bpy.ops.object.mode_set(mode='EDIT')
    rig.data.edit_bones['Head'].parent = rig.data.edit_bones['Left wrist']
    bpy.ops.object.mode_set(mode='OBJECT')
    before = {b.name:(b.matrix_local.copy(),b.tail_local.copy()) for b in rig.data.bones}
    maintain_conversion_hierarchy(rig,{})
    assert rig.data.bones['Head'].parent.name == 'Neck'
    error = max(max(max(abs(v-b.matrix_local[i][j]) for i,row in enumerate(matrix) for j,v in enumerate(row)),
                    (tail-b.tail_local).length) for b in rig.data.bones for matrix,tail in [before[b.name]])
    assert error < 1e-6, 'Necessary parent maintenance changed bind geometry: '+str(error)
elif case == 'hierarchy':
    scene.repair_model_scope = 'WEIGHTS'
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}
    bones = rig.data.bones
    pairs = [('Hips','Spine'),('Left ankle','Left toe'),('Right ankle','Right toe'),
             ('Chest','Right shoulder'),('Right shoulder','Right arm')]
    result['errors'] = [[p,c] for p,c in pairs if bones[p] not in bones[c].parent_recursive]
    Path(output).write_text(json.dumps(result,indent=2),encoding='utf8')
    assert not result['errors'], 'Conversion left invalid anatomical ancestor links: '+str(result['errors'])
elif case == 'vrm':
    before = vrm_setup.humanoid_errors(rig)
    scene.repair_model_scope = 'FULL'
    assert bpy.ops.cats_armature.fix() == {'FINISHED'}
    result.update(before=before, errors=vrm_setup.humanoid_errors(rig))
    Path(output).write_text(json.dumps(result,indent=2),encoding='utf8')
    assert not result['errors'], 'Native VRM mapping invalid after conversion: '+str(result['errors'])
elif case == 'target':
    bpy.ops.object.mode_set(mode='EDIT')
    rig.data.edit_bones['Head'].parent = rig.data.edit_bones['Left wrist']
    bpy.ops.object.mode_set(mode='OBJECT')
    scene.repair_model_scope = 'VRCHAT'
    status = bpy.ops.cats_armature.fix()
    result['status'] = sorted(status)
    Path(output).write_text(json.dumps(result,indent=2),encoding='utf8')
    assert status == {'CANCELLED'}, 'VRChat accepted Head attached to the wrist'
elif case == 'animation':
    scene.repair_model_scope = 'FULL'
    scene.repair_generate_animation_controls = False
    parents = {b.name:b.parent.name if b.parent else None for b in rig.data.bones}
    assert 'prepare' in dir(bpy.ops.cats_animation), 'No independent animation binding entry'
    assert bpy.ops.cats_animation.prepare() == {'FINISHED'}
    assert scene.repair_model_scope == 'FULL', 'Animation entry changed the repair preset'
    assert 'cats_animation_controls' in rig
    assert parents == {b.name:b.parent.name if b.parent else None for b in rig.data.bones if b.name in parents}
    manifest = json.loads(rig['cats_animation_controls'])
    assert len(manifest['limbs']) == 4
    result['controllers'] = len(manifest['created'])
    Path(output).write_text(json.dumps(result,indent=2),encoding='utf8')
elif case == 'legacy_generate':
    scene.repair_model_scope = 'FULL'
    scene.repair_generate_animation_controls = False
    assert bpy.ops.cats_armature.generate_controls() == {'FINISHED'}
    assert 'cats_animation_controls' in rig, 'The explicit generation command must generate even if automatic generation is disabled'
    assert scene.repair_model_scope == 'FULL'
else:
    raise ValueError('Unknown integrity case: '+case)
print('CONVERSION_INTEGRITY_OK',case,flush=True)
