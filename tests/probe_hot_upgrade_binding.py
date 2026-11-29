"""Upgrade the real previous add-on in place and exercise rigid binding, catching cached helper code after a hot update."""
import importlib
import json
from pathlib import Path
import shutil
import sys
import bpy

candidate,previous,helpers,output = map(Path,sys.argv[sys.argv.index('--')+1:])
fixture = output.parent/('hot-upgrade-'+output.stem)
fixture.mkdir(exist_ok=False)
shutil.copytree(previous/'cats',fixture/'cats')
sys.path[:0] = [str(fixture),str(helpers)]
assert bpy.ops.preferences.addon_enable(module='cats') == {'FINISHED'}
import cats
assert cats.bl_info['version'] == (5,0,27)
from verify_repair import activate,armature_for_scene,open_fixture
open_fixture(None)
rig = armature_for_scene()
activate(rig)
data = bpy.data.meshes.new('RigidMaskProp')
data.from_pydata([(.1,0,0),(.12,0,0),(.1,.03,0)],[],[(0,1,2)])
prop = bpy.data.objects.new('RigidMaskProp',data)
bpy.context.collection.objects.link(prop)
prop.parent,prop.parent_type,prop.parent_bone = rig,'BONE','Head'
# A group can be a modifier mask, not an active skin. Hot upgrade must not
# accidentally activate it by adding an Armature modifier on this rigid prop.
prop.vertex_groups.new(name='Head').add([0,1,2],1,'REPLACE')
bpy.context.view_layer.update()
cats.unregister()
shutil.copytree(candidate/'cats',fixture/'cats',dirs_exist_ok=True)
importlib.invalidate_caches()
importlib.reload(cats)
cats.register()
assert cats.bl_info['version'] == (5,0,28)
assert 'prepare' in dir(bpy.ops.cats_animation)
bpy.context.scene.repair_model_scope = 'ARMATURE'
assert bpy.ops.cats_armature.fix() == {'FINISHED'}
modifiers = [m.type for m in prop.modifiers]
result = {'parent_type':prop.parent_type,'target':prop.parent_bone,'modifiers':modifiers,
          'version':cats.bl_info['version']}
output.write_text(json.dumps(result,indent=2),encoding='utf8')
assert prop.parent_type == 'BONE' and prop.parent_bone == 'Head'
assert 'ARMATURE' not in modifiers, 'Hot update executed stale binding helpers and activated an unused weight group'
print('HOT_UPGRADE_BINDING_OK',result,flush=True)
