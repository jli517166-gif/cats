"""Compare against the original import so pre-controller simplification cannot hide lost animation channels."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import bpy
from mathutils import Matrix

source, helpers, filename, output = sys.argv[sys.argv.index('--')+1:]
sys.path[:0] = [source, helpers]
assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
from verify_repair import activate, armature_for_scene, open_fixture
from cats.tools import common


def skin(rig):
    """Hash original named weights, retaining independence from vertex-group index changes."""
    digest, weighted, points = hashlib.sha256(), set(), []
    graph = bpy.context.evaluated_depsgraph_get()
    geometry = []
    for mesh in common.get_meshes_objects(armature_name=rig.name, check=False):
        names = {g.index:g.name for g in mesh.vertex_groups}
        geometry.append((mesh.name, len(mesh.data.vertices), len(mesh.data.polygons)))
        for vertex in mesh.data.vertices:
            for name, weight in sorted((names[g.group],g.weight) for g in vertex.groups if g.weight>0):
                digest.update(name.encode('utf8'))
                digest.update(struct.pack('<If',vertex.index,weight))
                weighted.add(name)
        evaluated = mesh.evaluated_get(graph)
        data = evaluated.to_mesh()
        points.extend(evaluated.matrix_world@v.co for v in data.vertices)
        evaluated.to_mesh_clear()
    return digest.hexdigest(), weighted, geometry, points


def matrices(rig):
    """Evaluate each branch at its actual skinning transform rather than checking only bone presence."""
    bpy.context.view_layer.update()
    evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return {p.name:p.matrix.copy() for p in evaluated.pose.bones}


open_fixture(Path(filename))
rig = armature_for_scene()
activate(rig)
before_matrices = matrices(rig)
before_hash, weighted, geometry, points = skin(rig)
original = {b.name:(b.matrix_local.copy(),b.parent.name if b.parent else None,b.use_deform)
            for b in rig.data.bones}
required = {n for n in weighted if n in rig.data.bones and rig.data.bones[n].use_deform}
extreme_cases = {}
for keyword in ('hair','skirt','sleeve','mouth','teeth','tail','fadai'):
    name=next((n for n in original if n in required and keyword in n.casefold()),None)
    if name and name not in extreme_cases:
        pose=rig.pose.bones[name];basis=pose.matrix_basis.copy()
        pose.matrix_basis=basis@Matrix.Rotation(.8,4,'X')
        actual=matrices(rig)
        extreme_cases[name]=(actual[name].copy(),skin(rig)[3])
        pose.matrix_basis=basis;matrices(rig)
bpy.context.scene.repair_model_type = 'AUTO'
bpy.context.scene.repair_model_scope = 'ANIMATION'
assert bpy.ops.cats_armature.fix() == {'FINISHED'}
manifest = json.loads(rig['cats_animation_controls'])
after_hash, _, after_geometry, after_points = skin(rig)
lost = sorted(required-set(rig.data.bones.keys()))
missing = sorted(required-set(manifest['fk']))
failures = []
if lost: failures.append(('ORIGINAL_WEIGHTED_ANIMATION_BONES_DELETED',len(lost),lost[:24]))
if missing: failures.append(('ORIGINAL_ANIMATION_CHANNELS_WITHOUT_CONTROLS',len(missing)))
if before_hash != after_hash: failures.append(('ORIGINAL_NAMED_WEIGHTS_MERGED',))
assert geometry == after_geometry
result={'original_weighted_deform_bones':len(required),'lost_bones':lost,'missing_controls':missing,
        'weight_hash_equal':before_hash==after_hash,'failures':failures}
Path(output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
assert not failures,failures
for name in required:
    rest,parent,deform=original[name]
    bone=rig.data.bones[name]
    assert bone.use_deform==deform and (bone.parent.name if bone.parent else None)==parent,('ANIMATION_BRANCH_REPARENTED',name)
    assert max(abs(a-b) for ra,rb in zip(rest,bone.matrix_local) for a,b in zip(ra,rb))<1e-5,('BIND_FRAME_CHANGED',name)
assert max((a-b).length for a,b in zip(points,after_points))<1e-5
extension_names = sorted(required-set(manifest['primary']))
assert set(manifest['structure']['weighted'])==required
assert set(manifest['structure']['base'])==set(manifest['primary'])
motion_count = 0
extreme_errors={}
for name,(goal,expected_points) in extreme_cases.items():
    pose=rig.pose.bones[manifest['fk'][name]];basis=pose.matrix_basis.copy()
    pose.matrix=goal
    matrices(rig)
    actual_points=skin(rig)[3]
    error=max((a-b).length for a,b in zip(expected_points,actual_points))
    assert error<1e-4,('ORIGINAL_EXTENSION_EXTREME_DEFORMATION_CHANGED',name,error)
    bbox_error=max(abs(f(p[axis] for p in expected_points)-f(p[axis] for p in actual_points))
                   for f in (min,max) for axis in range(3))
    assert bbox_error<1e-4,('EXTENSION_BOUNDING_BOX_CHANGED',name,bbox_error)
    extreme_errors[name]={'vertex_error':error,'bbox_error':bbox_error}
    pose.matrix_basis=basis;matrices(rig)
for name in extension_names:
    before=matrices(rig)
    pose=rig.pose.bones[manifest['fk'][name]]
    basis=pose.matrix_basis.copy()
    pose.matrix_basis=basis@Matrix.Rotation(.15,4,'X')
    after=matrices(rig)
    assert before[name].to_quaternion().rotation_difference(after[name].to_quaternion()).angle>.12,('ANIMATION_EXTENSION_NOT_DRIVEN',name)
    pose.matrix_basis=basis
    matrices(rig)
    motion_count+=1
for name in extension_names[:3]:
    assert bpy.ops.cats_armature.select_animation_control(source=name)=={'FINISHED'}
    assert rig.data.bones.active.name==manifest['fk'][name]
    assert all(c.is_visible for c in rig.data.bones[manifest['fk'][name]].collections)
assert bpy.ops.cats_armature.select_animation_control(source='@EXPRESSIONS')=={'FINISHED'}
assert rig.data.bones.active.name==manifest['expressions']['controller']
saved=str(Path(output).with_suffix('.blend'))
assert bpy.ops.wm.save_as_mainfile(filepath=saved,compress=True)=={'FINISHED'}
assert bpy.ops.wm.open_mainfile(filepath=saved,load_ui=False,use_scripts=False)=={'FINISHED'}
rig=armature_for_scene();activate(rig)
assert all(c.is_valid for p in rig.pose.bones for c in p.constraints)
assert bpy.ops.cats_armature.remove_controls()=={'FINISHED'}
assert required <= set(rig.data.bones.keys()) and skin(rig)[0]==before_hash
result.update(extension_controls_tested=motion_count,reopened_and_removed=True,original_extreme_deformation=extreme_errors)
Path(output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print('ORIGINAL_EXTENSIONS_PRESERVED',result,flush=True)
