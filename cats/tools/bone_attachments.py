"""Keep rigid object attachments valid through bone rename, fusion and deletion without guessing by nearest position."""
from contextlib import contextmanager
from uuid import uuid4
import bpy
from . import armature_bones as Bones, common as Common, mmd_physics


@contextmanager
def conversion_state(rig):
    """Use temporary source identities only while converting so renamed bones and duplicate joint pivots remain distinguishable."""
    objects = [o for o in bpy.data.objects if o.parent == rig and o.parent_type == 'BONE'
               and not mmd_physics.is_physics_object(o)]
    if not objects:
        yield None
        return
    key = '_cats_attachment_'+uuid4().hex
    try:
        graph = {}
        for index,b in enumerate(rig.data.bones):
            b[key] = index
        weighted = {name for mesh in Common.get_meshes_objects(armature_name=rig.name,check=False)
                    for name in Common.get_used_vertex_group_names(mesh)}
        for b in rig.data.bones:
            graph[b[key]] = {'parent':b.parent[key] if b.parent else None,'children':[c[key] for c in b.children],
                             'head':b.head_local.copy(),'weighted':b.use_deform and b.name in weighted}
        bpy.context.view_layer.update()
        evaluated = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
        attachments = []
        for obj in objects:
            bone = rig.data.bones.get(obj.parent_bone)
            if bone is None:
                raise ValueError('Bone attachment target does not exist: %s -> %s' % (obj.name,obj.parent_bone))
            neutral = rig.matrix_world @ bone.matrix_local @ evaluated.pose.bones[bone.name].matrix.inverted() @ rig.matrix_world.inverted() @ obj.matrix_world
            attachments.append((obj.session_uid,bone[key],neutral))
        yield {'key':key,'graph':graph,'objects':attachments}
    finally:
        bones = rig.data.edit_bones if rig.mode == 'EDIT' else rig.data.bones
        for bone in bones:
            if key in bone:
                del bone[key]


def _replacement(source,graph,live):
    """Prefer the identical survivor, then a proven same-pivot deform descendant or original ancestor; never spatially guess another branch."""
    current = source
    while current is not None:
        if current in live:
            return live[current]
        queue = list(graph[current]['children'])
        candidates = []
        while queue:
            index = queue.pop()
            info = graph[index]
            if index in live and info['weighted'] and (info['head']-graph[current]['head']).length < 1e-5:
                candidates.append(live[index])
            queue.extend(info['children'])
        primary = [b for b in candidates if b.name in Bones.dont_delete_these_bones]
        if len(primary) == 1:
            return primary[0]
        if len(candidates) == 1:
            return candidates[0]
        current = graph[current]['parent']
    return None


def restore(rig,state):
    """Restore bone parenting after conversion because empty skin modifiers cannot replace a rigid attachment's motion."""
    if state is None:
        return 0
    mode = rig.mode
    if mode == 'EDIT':
        Common.switch('OBJECT')
    key = state['key']
    live = {b[key]:b for b in rig.data.bones if key in b}
    objects = {o.session_uid:o for o in bpy.data.objects}
    changed,kept,removed = 0,0,0
    for uid,source,neutral in state['objects']:
        obj = objects.get(uid)
        if obj is None:
            removed += 1
            continue
        target = _replacement(source,state['graph'],live)
        if target is None:
            raise ValueError('No proven surviving bone for attachment %s' % obj.name)
        kept += 1
        if obj.parent == rig and obj.parent_type == 'BONE' and obj.parent_bone == target.name:
            continue
        obj.parent,obj.parent_type,obj.parent_bone = rig,'BONE',target.name
        obj.matrix_world = neutral
        changed += 1
    bpy.context.view_layer.update()
    if mode == 'EDIT':
        Common.switch(mode)
    print('Re-attached %d object bone attachment(s), kept %d valid, removed by requested cleanup %d.' % (changed,kept-changed,removed))
    return changed
