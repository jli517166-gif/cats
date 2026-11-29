"""Expose existing relative shape keys through a removable facial controller without replacing authored animation."""
import json
import re
import bpy
from mathutils import Vector
from . import common as Common, compat as Compat

CONTROLLER = 'CATS_Expressions'


def category(name):
    """Group display labels only; every real shape channel remains bound even when its name is unfamiliar."""
    if re.search(r'mth|mouth|lip|jaw|viseme|vrc\.v_|口|唇|嘴|^(あ|い|う|え|お|ワ|ん)$', name, re.IGNORECASE):
        return 'MOUTH'
    if re.search(r'eye|blink|wink|目|まばたき', name, re.IGNORECASE):
        return 'EYES'
    if re.search(r'brow|ebr|眉', name, re.IGNORECASE):
        return 'BROWS'
    return 'OTHER'


def plan(rig, named):
    """Use actual shape-key channels, because mouth animation is often stored as morphs instead of mouth bones."""
    if 'Head' not in named:
        return None
    channels, seen, skipped = [], set(), 0
    for obj in Common.get_meshes_objects(armature_name=rig.name, check=False):
        data = obj.data.shape_keys
        if data is None or data in seen:
            continue
        seen.add(data)
        animation = data.animation_data
        if not data.use_relative or data.library or (animation and (animation.action or animation.nla_tracks)):
            skipped += max(0, len(data.key_blocks)-1)
            continue
        driven = {curve.data_path for curve in Compat.iter_drivers(data)}
        for key in data.key_blocks:
            if key == data.reference_key:
                continue
            if key.path_from_id('value') in driven:
                skipped += 1
                continue
            channels.append({'data': data.name, 'key': key.name, 'mesh': obj.name,
                'property': 'expr_%04d' % len(channels), 'label': key.name,
                'category': category(key.name),
                'value': key.value, 'min': key.slider_min, 'max': key.slider_max})
    print('Animation expressions: planned %d original morph channel(s); kept %d authored/absolute channel(s) untouched.' % (len(channels), skipped))
    result = {'controller': CONTROLLER, 'head': named['Head'].name,
              'channels': channels, 'skipped': skipped}
    if all(role in named for role in ('Hips','Neck','Left arm','Right arm')):
        up = named['Neck'].head_local - named['Hips'].head_local
        side = named['Left arm'].head_local - named['Right arm'].head_local
        if min(up.length,side.length)>1e-5 and abs(up.normalized().dot(side.normalized()))<.3:
            up.normalize()
            side = (side-up*side.dot(up)).normalized()
            result['up'],result['side'] = list(up),list(side)
    return result if channels else None


def build(bones, expressions, new_bone, scale):
    """Place the panel in anatomical side/up space because imported head axes can otherwise put it above the scalp."""
    if not expressions:
        return
    head = bones[expressions['head']]
    frame = head.matrix.copy()
    if 'up' in expressions:
        up,side = Vector(expressions['up']),Vector(expressions['side'])
        normal = up.cross(side).normalized()
        for axis in range(3):
            frame[axis][0],frame[axis][1],frame[axis][2] = side[axis],normal[axis],up[axis]
        frame.translation += side*scale*6 + up*scale*2
    else:
        frame.translation += frame.to_quaternion() @ Vector((scale*6, scale*3, 0))
    new_bone(bones, expressions['controller'], frame, scale*2, head.name)


def bind(rig, expressions, shape, scale):
    """Proxy only unanimated keys and retain their initial values so adding a face panel does not change expression."""
    if not expressions:
        return
    owner = rig.pose.bones[expressions['controller']]
    owner.custom_shape = shape('FACE')
    owner.use_custom_shape_bone_size = False
    owner.custom_shape_scale_xyz = (scale*2,)*3
    owner.color.palette = 'THEME02'
    owner.lock_location = owner.lock_rotation = owner.lock_scale = (True, True, True)
    for channel in expressions['channels']:
        prop = channel['property']
        owner[prop] = channel['value']
        owner.id_properties_ui(prop).update(min=channel['min'], max=channel['max'], description=channel['label'])
        key = bpy.data.shape_keys[channel['data']].key_blocks[channel['key']]
        driver = key.driver_add('value').driver
        driver.type = 'SUM'
        variable = driver.variables.new()
        variable.name, variable.type = 'expression', 'SINGLE_PROP'
        variable.targets[0].id = rig
        variable.targets[0].data_path = owner.path_from_id() + '[%s]' % json.dumps(prop)
    print('Animation expressions: bound %d removable morph driver(s); added 0 shape keys and changed 0 shape coordinates.' % len(expressions['channels']))


def validate_removal(rig, expressions):
    """Refuse to remove a user-replaced expression driver rather than deleting the user's new binding with the panel."""
    if not expressions:
        return
    for channel in expressions['channels']:
        data = bpy.data.shape_keys.get(channel['data'])
        key = data.key_blocks.get(channel['key']) if data else None
        if key is None:
            raise ValueError('Generated expression channel is missing: ' + channel['label'])
        curve = next((c for c in Compat.iter_drivers(data) if c.data_path == key.path_from_id('value')), None)
        expected = rig.pose.bones[expressions['controller']].path_from_id() + '[%s]' % json.dumps(channel['property'])
        variables = curve.driver.variables if curve else ()
        if (curve is None or curve.driver.type != 'SUM' or len(variables) != 1
                or variables[0].type != 'SINGLE_PROP' or variables[0].targets[0].id != rig
                or variables[0].targets[0].data_path != expected):
            raise ValueError('Expression driver was edited; kept user binding: ' + channel['label'])


def unbind(rig, expressions):
    """Keep the current visible facial expression when deleting only the generator-owned proxy layer."""
    if not expressions:
        return
    bpy.context.view_layer.update()
    for channel in expressions['channels']:
        key = bpy.data.shape_keys[channel['data']].key_blocks[channel['key']]
        value = key.value
        key.driver_remove('value')
        key.value = value
    print('Animation expressions: removed %d owned driver(s); retained all original shape keys and current values.' % len(expressions['channels']))
