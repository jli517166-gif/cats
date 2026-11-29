"""Require real morph controls, preserving existing drivers and unweighted facial animation inputs."""
import json
from pathlib import Path
import sys
import bpy

source, helpers, filename, output = sys.argv[sys.argv.index('--')+1:]
sys.path[:0] = [source,helpers]
assert bpy.ops.preferences.addon_enable(module='cats')=={'FINISHED'}
from verify_repair import activate,armature_for_scene,open_fixture
from cats.tools import common


def load():
    """Keep morph values and bindings independent between the plain and author-driven cases."""
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        common.switch('OBJECT')
    open_fixture(Path(filename))
    rig=armature_for_scene();activate(rig)
    return rig


def points(rig):
    """Demand visible skin changes rather than accepting only the creation of named slider properties."""
    bpy.context.view_layer.update()
    graph=bpy.context.evaluated_depsgraph_get();result=[]
    for obj in common.get_meshes_objects(armature_name=rig.name,check=False):
        evaluated=obj.evaluated_get(graph);mesh=evaluated.to_mesh()
        result.extend(evaluated.matrix_world@v.co for v in mesh.vertices)
        evaluated.to_mesh_clear()
    return result


rig=load()
assert bpy.ops.cats_armature.generate_controls()=={'FINISHED'}
manifest=json.loads(rig['cats_animation_controls'])
expressions=manifest.get('expressions')
assert expressions and expressions['channels'],'MORPH_ONLY_MOUTH_HAS_NO_CONTROLLER'
assert bpy.ops.cats_armature.select_animation_control('INVOKE_DEFAULT',source='@EXPRESSIONS')=={'FINISHED'}, 'Dedicated expression button opened a second search instead of selecting the panel'
assert rig.data.bones.active.name==expressions['controller']
controller=rig.pose.bones[expressions['controller']]
if 'side' in expressions:
    from mathutils import Vector
    offset=controller.bone.head_local-rig.data.bones[expressions['head']].head_local
    assert offset.dot(Vector(expressions['side'])) > abs(offset.dot(Vector(expressions['up'])))*2, 'Face panel follows the game head axes instead of anatomical side'
channels=expressions['channels'];maximum=0;tested=0
for channel in channels:
    key=bpy.data.shape_keys[channel['data']].key_blocks[channel['key']]
    before=points(rig);previous=controller[channel['property']]
    controller[channel['property']]=.65
    rig.update_tag();after=points(rig)
    assert abs(key.value-.65)<1e-6,('MORPH_CHANNEL_NOT_DRIVEN',channel)
    delta=max((a-b).length for a,b in zip(before,after))
    maximum=max(maximum,delta);tested+=int(delta>1e-7)
    controller[channel['property']]=previous
    rig.update_tag();points(rig)
assert tested>20 and maximum>.001,('NO_VISIBLE_MORPH_CHANGES',tested,maximum)
saved=str(Path(output).with_suffix('.blend'))
assert bpy.ops.wm.save_as_mainfile(filepath=saved,compress=True)=={'FINISHED'}
assert bpy.ops.wm.open_mainfile(filepath=saved,load_ui=False,use_scripts=False)=={'FINISHED'}
rig=armature_for_scene();activate(rig)
assert bpy.ops.cats_armature.remove_controls()=={'FINISHED'}
assert all(not data.animation_data or not data.animation_data.drivers for data in bpy.data.shape_keys)
rig=load()
common.switch('EDIT')
head=next(b for b in rig.data.edit_bones if b.name=='Bip001 Head')
anchor=rig.data.edit_bones.new('Unweighted_Mouth_Input')
anchor.head=head.head;anchor.tail=head.tail;anchor.parent=head;anchor.use_deform=False
common.switch('OBJECT')
anchor=rig.pose.bones['Unweighted_Mouth_Input'];anchor['mouth']=.25
data=next(obj.data.shape_keys for obj in common.get_meshes_objects(armature_name=rig.name,check=False)
          if obj.data.shape_keys and len(obj.data.shape_keys.key_blocks)>1)
key=data.key_blocks[1]
driver=key.driver_add('value').driver;driver.type='SUM'
variable=driver.variables.new();variable.type='SINGLE_PROP';variable.name='mouth'
variable.targets[0].id=rig;variable.targets[0].data_path=anchor.path_from_id()+'["mouth"]'
original_path=variable.targets[0].data_path
rig.update_tag();data.update_tag();points(rig)
print('AUTHOR_DRIVER_BASELINE',key.value,driver.is_valid,rig.path_resolve(original_path),flush=True)
assert abs(key.value-.25)<1e-6,'Fixture author driver was already invalid before generation'
assert bpy.ops.cats_armature.generate_controls()=={'FINISHED'}
manifest=json.loads(rig['cats_animation_controls'])
assert 'Unweighted_Mouth_Input' in manifest['fk'],'Unweighted facial input was dropped'
assert not any(c['data']==data.name and c['key']==key.name for c in manifest['expressions']['channels']), 'Author driver was replaced'
assert key.id_data.animation_data.drivers[0].driver.variables[0].targets[0].data_path==original_path
rig.pose.bones['Unweighted_Mouth_Input']['mouth']=.7
rig.update_tag();points(rig)
print('AUTHORED_EXPRESSION_VALUE',key.value,rig.pose.bones['Unweighted_Mouth_Input']['mouth'],
      [(c.data_path,c.driver.is_valid,[(v.targets[0].id.name,v.targets[0].data_path) for v in c.driver.variables])
       for c in data.animation_data.drivers][:2],original_path,flush=True)
assert abs(key.value-.7)<1e-6,'Original facial input stopped driving its expression'
assert bpy.ops.cats_armature.remove_controls()=={'FINISHED'}
assert len(data.animation_data.drivers)==1 and abs(key.value-.7)<1e-6
result={'morph_channels':len(channels),'visible_morph_channels_tested':tested,'max_vertex_delta':maximum,
        'existing_driver_preserved':True,'unweighted_facial_input_preserved':True,'save_reopen_remove':True}
Path(output).write_text(json.dumps(result,indent=2),encoding='utf8')
print('ANIMATION_EXPRESSIONS_OK',result,flush=True)
