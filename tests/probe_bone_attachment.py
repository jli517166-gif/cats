"""Exercise a real bone-parented mesh through every mode so static pose preservation cannot hide detached accessories."""
import json
from pathlib import Path
import sys

import bpy
from mathutils import Vector

source, helpers, output = sys.argv[sys.argv.index('--')+1:]
sys.path[:0] = [source, helpers]
from verify_repair import activate, armature_for_scene, open_fixture
for module in ('bl_ext.user_default.mmd_tools', 'bl_ext.blender_org.vrm', 'cats'):
    assert bpy.ops.preferences.addon_enable(module=module) == {'FINISHED'}
from cats.tools import common
OUT = Path(output)
open_fixture(None)
rig = armature_for_scene()
activate(rig)
data = bpy.data.meshes.new('HeadAccessory')
data.from_pydata([(.02,0,0), (.04,0,0), (.02,.03,0)], [], [(0,1,2)])
prop = bpy.data.objects.new('HeadAccessory', data)
bpy.context.collection.objects.link(prop)
prop.parent, prop.parent_type, prop.parent_bone = rig, 'BONE', 'Head'
prop.location = (.1, 0, .05)
bpy.context.view_layer.update()
points = [prop.matrix_world@v.co for v in prop.data.vertices]


def geometry():
    """Sample evaluated world positions after repair/join because object names alone cannot track joined accessories."""
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    result = {}
    for obj in bpy.context.scene.objects:
        if obj.type != 'MESH':
            continue
        evaluated = obj.evaluated_get(graph)
        mesh = evaluated.to_mesh()
        result.update({(obj.name, v.index):evaluated.matrix_world@v.co for v in mesh.vertices})
        evaluated.to_mesh_clear()
    return result


def movement():
    """Match the original neutral accessory vertices, then rotate Head and measure their actual response."""
    neutral = geometry()
    matches = [min(neutral, key=lambda k:(neutral[k]-point).length) for point in points]
    neutral_error = max((neutral[k]-p).length for k,p in zip(matches, points))
    # Generated rigs intentionally drive the source bone. Exercise the user
    # facing FK handle rather than a source channel overridden by its constraint.
    manifest = json.loads(rig['cats_animation_controls']) if 'cats_animation_controls' in rig else None
    head_name = manifest['fk'].get('Head', 'Head') if manifest else 'Head'
    head = rig.pose.bones.get(head_name)
    if head is None:
        return {'error':'Head missing'}
    head.rotation_mode = 'XYZ'
    head.rotation_euler.z = .3
    moved = geometry()
    deltas = [list(moved[k]-neutral[k]) for k in matches]
    head.rotation_euler.z = 0
    return {'neutral_error':neutral_error, 'displacement':max(Vector(d).length for d in deltas),
            'deltas':deltas}


baseline = movement()
assert baseline['displacement'] > .01
fixture = OUT.with_suffix('.fixture.blend')
assert bpy.ops.wm.save_as_mainfile(filepath=str(fixture), copy=True) == {'FINISHED'}
scopes = [i.identifier for i in bpy.context.scene.bl_rna.properties['repair_model_scope'].enum_items]
cases = []
for scope, preserve in [(s,False) for s in scopes]+[(s,True) for s in ('FULL','ARMATURE','WEIGHTS','CUSTOM')]:
    assert bpy.ops.wm.open_mainfile(filepath=str(fixture), load_ui=False, use_scripts=False) == {'FINISHED'}
    rig = armature_for_scene()
    activate(rig)
    scene = bpy.context.scene
    scene.repair_model_scope, scene.repair_model_type = scope, 'AUTO'
    for name in ('repair_preserve_ik', 'repair_preserve_fk', 'repair_preserve_constraints'):
        setattr(scene, name, preserve)
    for name in ('repair_separate_mmd_overlays', 'repair_remove_duplicate_shadows', 'repair_apply_geometry_modifiers'):
        setattr(scene, name, False)
    status = sorted(bpy.ops.cats_armature.fix())
    result = movement()
    objects = {o.name:{'parent_type':o.parent_type, 'bone':o.parent_bone,
               'groups':len(o.vertex_groups)} for o in bpy.context.scene.objects if o.type=='MESH'}
    result.update(tag=scope+('_KEEP' if preserve else ''), status=status, objects=objects)
    result['follows_head'] = result.get('neutral_error',1) < 1e-5 and result.get('displacement',0) > .01
    cases.append(result)
    OUT.write_text(json.dumps({'baseline':baseline,'cases':cases}, ensure_ascii=False, indent=2), encoding='utf8')
    print('ATTACHMENT_CHECK', result['tag'], result['follows_head'], result.get('neutral_error'),result.get('displacement'),flush=True)

assert all(c['follows_head'] for c in cases), 'Bone-parented accessory lost head follow: '+str([c['tag'] for c in cases if not c['follows_head']])
