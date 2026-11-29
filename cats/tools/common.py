# MIT License

# Copyright (c) 2017 GiveMeAllYourCats

# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the 'Software'), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:

# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.

# THE SOFTWARE IS PROVIDED 'AS IS', WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

# Code author: GiveMeAllYourCats
# Repo: https://github.com/michaeldegroot/cats-blender-plugin
# Edits by: GiveMeAllYourCats, Hotox

import re
import bpy
import time
import bmesh
import platform

from math import degrees
from mathutils import Matrix, Vector
from datetime import datetime
from html.parser import HTMLParser
from html.entities import name2codepoint

from . import common as Common
from . import compat as Compat
# REMOVED: from . import supporter as Supporter
from . import decimation as Decimation
from . import translate as Translate
from . import armature_bones as Bones
# from . import settings as Settings
from .register import register_wrap
from .translations import t

from mmd_tools_local import utils
from mmd_tools_local.panels import tool as mmd_tool
from mmd_tools_local.panels import util_tools as mmd_util_tools
from mmd_tools_local.panels import view_prop as mmd_view_prop

# TODO:
#  - Add check if hips bone really needs to be rotated
#  - Reset Pivot
#  - Manual bone selection button for root bones
#  - Checkbox for eye blinking/moving
#  - Translate progress bar


def version_2_79_or_older():
    return Compat.version_before((2, 80))


def refresh_view_layer():
    """Force the view layer to drop slots of objects that were removed from the data-base.

    Blender 5.x keeps stale ``None`` entries in ``ViewLayer.objects`` after
    ``bpy.data.objects.remove(..., do_unlink=True)`` until the view layer is updated.
    """
    if version_2_79_or_older():
        return
    try:
        bpy.context.view_layer.update()
    except (AttributeError, RuntimeError):
        pass


def get_objects():
    if version_2_79_or_older():
        return bpy.context.scene.objects

    objects = bpy.context.view_layer.objects
    # Never hand out a collection containing stale None slots (Blender 5.x behaviour),
    # otherwise every caller that iterates the result crashes with AttributeError.
    for obj in objects:
        if obj is None:
            refresh_view_layer()
            objects = bpy.context.view_layer.objects
            break
    return objects


class SavedData:
    __object_properties = {}
    __active_object = None

    def __init__(self):
        # initialize as instance attributes rather than class attributes
        self.__object_properties = {}
        self.__active_object = None

        for obj in get_objects():
            mode = obj.mode
            selected = is_selected(obj)
            hidden = is_hidden(obj)
            pose = None
            if obj.type == 'ARMATURE':
                pose = obj.data.pose_position
            self.__object_properties[obj.name] = [mode, selected, hidden, pose]

            active = get_active()
            if active:
                self.__active_object = active.name

    def load(self, ignore=None, load_mode=True, load_select=True, load_hide=True, load_active=True, hide_only=False):
        if not ignore:
            ignore = []
        if hide_only:
            load_mode = False
            load_select = False
            load_active = False

        for obj_name, values in self.__object_properties.items():
            # print(obj_name, ignore)
            if obj_name in ignore:
                continue

            obj = get_objects().get(obj_name)
            if not obj:
                continue

            mode, selected, hidden, pose = values
            # print(obj_name, mode, selected, hidden)
            print(obj_name, pose)

            if load_mode and obj.mode != mode:
                set_active(obj, skip_sel=True)
                switch(mode, check_mode=False)
                if pose:
                    obj.data.pose_position = pose

            if load_select:
                select(obj, selected)
            if load_hide:
                hide(obj, hidden)

        # Set the active object
        if load_active and self.__active_object and get_objects().get(self.__active_object):
            if self.__active_object not in ignore and self.__active_object != get_active():
                set_active(get_objects().get(self.__active_object), skip_sel=True)


def get_armature(armature_name=None):
    if not armature_name:
        armature_name = bpy.context.scene.armature
    for obj in get_objects():
        if obj.type == 'ARMATURE':
            if (armature_name and obj.name == armature_name) or not armature_name:
                return obj
    return None


def get_armature_objects():
    armatures = []
    for obj in get_objects():
        if obj.type == 'ARMATURE':
            armatures.append(obj)
    return armatures


def get_top_parent(child):
    if child.parent:
        return get_top_parent(child.parent)
    return child


def unhide_all_unnecessary():
    # TODO: Documentation? What does "unnecessary" mean?
    try:
        bpy.ops.object.hide_view_clear()
    except RuntimeError:
        pass

    for collection in bpy.data.collections:
        collection.hide_select = False
        collection.hide_viewport = False


def unhide_all():
    for obj in get_objects():
        hide(obj, False)
        set_unselectable(obj, False)

    if not version_2_79_or_older():
        unhide_all_unnecessary()


def unhide_children(parent):
    for child in parent.children:
        hide(child, False)
        set_unselectable(child, False)
        unhide_children(child)


def unhide_all_of(obj_to_unhide=None):
    if not obj_to_unhide:
        return

    top_parent = get_top_parent(obj_to_unhide)
    hide(top_parent, False)
    set_unselectable(top_parent, False)
    unhide_children(top_parent)


def unselect_all():
    for obj in get_objects():
        select(obj, False)


def is_in_view_layer(obj):
    """True when the object can be selected / activated in the current view layer.

    Object.select_set() and view_layer.objects.active raise a RuntimeError for objects that
    are not part of the active view layer (excluded collection, other scene, ...). CATS walks
    whole hierarchies, so it has to tolerate that instead of aborting with a traceback.
    """
    if obj is None:
        return False
    if version_2_79_or_older():
        return True
    try:
        return obj.name in bpy.context.view_layer.objects
    except Exception:
        return False


def set_active(obj, skip_sel=False):
    if obj is None:
        return
    if not skip_sel:
        select(obj)
    if version_2_79_or_older():
        bpy.context.scene.objects.active = obj
    else:
        try:
            bpy.context.view_layer.objects.active = obj
        except RuntimeError:
            pass


def get_active():
    if version_2_79_or_older():
        return bpy.context.scene.objects.active
    return bpy.context.view_layer.objects.active


def select(obj, sel=True):
    if obj is None:
        return
    if sel:
        hide(obj, False)
    if version_2_79_or_older():
        obj.select = sel
    else:
        try:
            obj.select_set(sel)
        except RuntimeError:
            # not in the active view layer - nothing to select
            pass


def is_selected(obj):
    if obj is None:
        return False
    if version_2_79_or_older():
        return obj.select
    try:
        return obj.select_get()
    except RuntimeError:
        return False


def hide(obj, val=True):
    if obj is None:
        return
    if hasattr(obj, 'hide'):
        obj.hide = val
    if not version_2_79_or_older():
        try:
            obj.hide_set(val)
        except RuntimeError:
            pass


def is_hidden(obj):
    if version_2_79_or_older():
        return obj.hide
    return obj.hide_get()


def set_unselectable(obj, val=True):
    obj.hide_select = val


def switch(new_mode, check_mode=True):
    if check_mode and get_active() and get_active().mode == new_mode:
        return
    if bpy.ops.object.mode_set.poll():
        bpy.ops.object.mode_set(mode=new_mode, toggle=False)


def set_default_stage_old():
    switch('OBJECT')
    unhide_all()
    unselect_all()
    armature = get_armature()
    set_active(armature)
    return armature


def set_default_stage():
    """

    Selects the armature, unhides everything and sets the modes of every object to object mode

    :return: the armature
    """

    unhide_all()
    unselect_all()

    for obj in get_objects():
        set_active(obj)
        switch('OBJECT')
        if obj.type == 'ARMATURE':
            # obj.data.pose_position = 'REST'
            pass

        select(obj, False)

    armature = get_armature()
    if armature:
        set_active(armature)
        if version_2_79_or_older():
            armature.layers[0] = True

    # Fix broken armatures
    if not bpy.context.scene.armature and armature:
        bpy.context.scene.armature = armature.name

    return armature


def apply_modifier(mod, as_shapekey=False):
    if as_shapekey and hasattr(bpy.ops.object, 'modifier_apply_as_shapekey'):
        bpy.ops.object.modifier_apply_as_shapekey(keep_modifier=False, modifier=mod.name)
        return

    properties = bpy.ops.object.modifier_apply.get_rna_type().properties.keys()
    if 'apply_as' in properties:
        bpy.ops.object.modifier_apply(apply_as='SHAPE' if as_shapekey else 'DATA', modifier=mod.name)
    else:
        bpy.ops.object.modifier_apply(modifier=mod.name)




def remove_empty():
    """Remove a plain armature container without losing the coordinate frame it supplied."""
    armature = set_default_stage()
    parent = armature.parent
    if not parent or parent.type != 'EMPTY':
        return
    if (len(parent.children) != 1 or parent.parent or parent.animation_data or parent.constraints
            or armature.animation_data or armature.constraints):
        print('Kept 1 shared, nested or animated armature container.')
        return
    world = armature.matrix_world.copy()
    baked = Matrix.LocRotScale(*world.decompose())
    if any(abs(a - b) > 1e-5 for row_a, row_b in zip(world, baked) for a, b in zip(row_a, row_b)):
        print('Kept 1 armature container carrying a non-decomposable world transform.')
        return
    armature.parent = None
    armature.matrix_world = world
    unselect_all()
    set_active(parent)
    bpy.ops.object.delete()
    unselect_all()
    print('Removed 1 armature container; preserved its rig world transform.')












def get_meshes(self, context):
    # Modes:
    # 0 = With Armature only
    # 1 = Without armature only
    # 2 = All meshes

    choices = []

    for mesh in get_meshes_objects(mode=0, check=False):
        choices.append((mesh.name, mesh.name, mesh.name))

    bpy.types.Object.Enum = sorted(choices, key=lambda x: tuple(x[0].lower()))
    return bpy.types.Object.Enum


def get_top_meshes(self, context):
    choices = []

    for mesh in get_meshes_objects(mode=1, check=False):
        choices.append((mesh.name, mesh.name, mesh.name))

    bpy.types.Object.Enum = sorted(choices, key=lambda x: tuple(x[0].lower()))
    return bpy.types.Object.Enum


def get_all_meshes(self, context):
    choices = []

    for mesh in get_meshes_objects(mode=2, check=False):
        choices.append((mesh.name, mesh.name, mesh.name))

    bpy.types.Object.Enum = sorted(choices, key=lambda x: tuple(x[0].lower()))
    return bpy.types.Object.Enum


def get_armature_list(self, context):
    choices = []

    for armature in get_armature_objects():
        # Set name displayed in list
        name = armature.data.name
        if name.startswith('Armature ('):
            name = armature.name + ' (' + name.replace('Armature (', '')[:-1] + ')'

        # 1. Will be returned by context.scene
        # 2. Will be shown in lists
        # 3. will be shown in the hover description (below description)
        choices.append((armature.name, name, armature.name))

    if len(choices) == 0:
        choices.append(('None', 'None', 'None'))

    bpy.types.Object.Enum = sorted(choices, key=lambda x: tuple(x[0].lower()))
    return bpy.types.Object.Enum


def get_armature_merge_list(self, context):
    choices = []
    current_armature = context.scene.merge_armature_into

    for armature in get_armature_objects():
        if armature.name != current_armature:
            # Set name displayed in list
            name = armature.data.name
            if name.startswith('Armature ('):
                name = armature.name + ' (' + name.replace('Armature (', '')[:-1] + ')'

            # 1. Will be returned by context.scene
            # 2. Will be shown in lists
            # 3. will be shown in the hover description (below description)
            choices.append((armature.name, name, armature.name))

    if len(choices) == 0:
        choices.append(('None', 'None', 'None'))

    bpy.types.Object.Enum = sorted(choices, key=lambda x: tuple(x[0].lower()))
    return bpy.types.Object.Enum


def get_meshes_decimation(self, context):
    choices = []

    for object in bpy.context.scene.objects:
        if object.type == 'MESH':
            if object.parent and object.parent.type == 'ARMATURE' and object.parent.name == bpy.context.scene.armature:
                if object.name in Decimation.ignore_meshes:
                    continue
                # 1. Will be returned by context.scene
                # 2. Will be shown in lists
                # 3. will be shown in the hover description (below description)
                choices.append((object.name, object.name, object.name))

    bpy.types.Object.Enum = sorted(choices, key=lambda x: tuple(x[0].lower()))
    return bpy.types.Object.Enum










# names - The first object will be the first one in the list. So the first one has to be the one that exists in the most models


def get_shapekeys_mouth_ah(self, context):
    return get_shapekeys(context, ['MTH A', 'Ah', 'A'], True, False, False, False)


def get_shapekeys_mouth_oh(self, context):
    return get_shapekeys(context, ['MTH U', 'Oh', 'O', 'Your'], True, False, False, False)


def get_shapekeys_mouth_ch(self, context):
    return get_shapekeys(context, ['MTH I', 'Glue', 'Ch', 'I', 'There'], True, False, False, False)


def get_shapekeys_eye_blink_l(self, context):
    return get_shapekeys(context, ['EYE Close L', 'Wink 2', 'Wink', 'Wink left', 'Wink Left', 'Blink (Left)', 'Blink', 'Basis'], False, False, False, False)


def get_shapekeys_eye_blink_r(self, context):
    return get_shapekeys(context, ['EYE Close R', 'Wink 2 right', 'Wink 2 Right', 'Wink right 2', 'Wink Right 2', 'Wink right', 'Wink Right', 'Blink (Right)', 'Basis'], False, False, False, False)


def get_shapekeys_eye_low_l(self, context):
    return get_shapekeys(context, ['Basis'], False, False, False, False)


def get_shapekeys_eye_low_r(self, context):
    return get_shapekeys(context, ['Basis'], False, False, False, False)


def get_shapekeys_decimation(self, context):
    return get_shapekeys(context,
                         ['MTH A', 'Ah', 'A', 'MTH U', 'Oh', 'O', 'Your', 'MTH I', 'Glue', 'Ch', 'I', 'There', 'Wink 2', 'Wink', 'Wink left', 'Wink Left', 'Blink (Left)', 'Wink 2 right',
                          'EYE Close R', 'EYE Close L', 'Wink 2 Right', 'Wink right 2', 'Wink Right 2', 'Wink right', 'Wink Right', 'Blink (Right)', 'Blink'], False, True, True, False)


def get_shapekeys_decimation_list(self, context):
    return get_shapekeys(context,
                         ['MTH A', 'Ah', 'A', 'MTH U', 'Oh', 'O', 'Your', 'MTH I', 'Glue', 'Ch', 'I', 'There', 'Wink 2', 'Wink', 'Wink left', 'Wink Left', 'Blink (Left)', 'Wink 2 right',
                          'EYE Close R', 'EYE Close L', 'Wink 2 Right', 'Wink right 2', 'Wink Right 2', 'Wink right', 'Wink Right', 'Blink (Right)', 'Blink'], False, True, True, True)


# names - The first object will be the first one in the list. So the first one has to be the one that exists in the most models
# no_basis - If this is true the Basis will not be available in the list
def get_shapekeys(context, names, is_mouth, no_basis, decimation, return_list):
    choices = []
    choices_simple = []
    meshes_list = get_meshes_objects(check=False)

    if decimation:
        meshes = meshes_list
    elif meshes_list:
        if is_mouth:
            meshes = [get_objects().get(context.scene.mesh_name_viseme)]
        else:
            meshes = [get_objects().get(context.scene.mesh_name_eye)]
    else:
        bpy.types.Object.Enum = choices
        return bpy.types.Object.Enum

    for mesh in meshes:
        if not mesh or not has_shapekeys(mesh):
            bpy.types.Object.Enum = choices
            return bpy.types.Object.Enum

        for shapekey in mesh.data.shape_keys.key_blocks:
            name = shapekey.name
            if name in choices_simple:
                continue
            if no_basis and name == 'Basis':
                continue
            if decimation and name in Decimation.ignore_shapes:
                continue
            # 1. Will be returned by context.scene
            # 2. Will be shown in lists
            # 3. will be shown in the hover description (below description)
            choices.append((name, name, name))
            choices_simple.append(name)

    choices.sort(key=lambda x: tuple(x[0].lower()))

    choices2 = []
    for name in names:
        if name in choices_simple and len(choices) > 1 and choices[0][0] != name:
            if decimation and name in Decimation.ignore_shapes:
                continue
            choices2.append((name, name, name))

    for choice in choices:
        choices2.append(choice)

    bpy.types.Object.Enum = choices2

    if return_list:
        shape_list = []
        for choice in choices2:
            shape_list.append(choice[0])
        return shape_list

    return bpy.types.Object.Enum






def is_bound_to_armature(mesh, armature_name):
    """True when *mesh* is deformed by the given armature through an Armature modifier."""
    if mesh is None or mesh.type != 'MESH' or not armature_name:
        return False
    for mod in mesh.modifiers:
        if mod.type == 'ARMATURE' and mod.object is not None and mod.object.name == armature_name:
            return True
    return False


def get_meshes_objects(armature_name=None, mode=0, check=True, visible_only=False):
    # Modes:
    # 0 = With armatures only
    # 1 = Top level only
    # 2 = All meshes
    # 3 = Selected only

    if not armature_name:
        armature = get_armature()
        if armature:
            armature_name = armature.name

    meshes = []
    for ob in get_objects():
        if ob.type == 'MESH':
            if mode == 0 or mode == 5:
                if ob.parent and (
                        (ob.parent.type == 'ARMATURE' and ob.parent.name == armature_name)
                        or (ob.parent.parent and ob.parent.parent.type == 'ARMATURE'
                            and ob.parent.parent.name == armature_name)):
                    meshes.append(ob)
                elif is_bound_to_armature(ob, armature_name):
                    # Many models (Rigify rigs, downloaded .blend files) keep their meshes
                    # unparented and only bind them with an Armature modifier. They are part of
                    # the model all the same - they weight vertices to the bones, so leaving them
                    # out made the weight steps treat their vertex groups as unused and delete the
                    # bones behind them (thousands of vertices ended up without any bone).
                    meshes.append(ob)

            elif mode == 1:
                if not ob.parent:
                    meshes.append(ob)

            elif mode == 2:
                meshes.append(ob)

            elif mode == 3:
                if is_selected(ob):
                    meshes.append(ob)

    if visible_only:
        for mesh in meshes:
            if is_hidden(mesh):
                meshes.remove(mesh)

    # Check for broken meshes and delete them
    if check:
        current_active = get_active()
        to_remove = []
        for mesh in meshes:
            selected = is_selected(mesh)
            # print(mesh.name, mesh.users)
            set_active(mesh)

            if not get_active():
                to_remove.append(mesh)

            if not selected:
                select(mesh, False)

        for mesh in to_remove:
            print('DELETED CORRUPTED MESH:', mesh.name, mesh.users)
            meshes.remove(mesh)
            delete(mesh)

        if current_active:
            set_active(current_active)

    return meshes


def join_meshes(armature_name=None, mode=0, apply_transformations=True, repair_shape_keys=True,
                check_meshes=True, exclude_meshes=()):
    # Modes:
    # 0 - Join all meshes
    # 1 - Join selected only
    print("Join_meshes")

    if not armature_name:
        armature_name = bpy.context.scene.armature

    # Get meshes to join
    meshes_to_join = [mesh for mesh in get_meshes_objects(
        armature_name=armature_name, mode=3 if mode == 1 else 0, check=check_meshes)
        if mesh not in exclude_meshes]
    if not meshes_to_join:
        reset_context_scenes()
        return None
    saved_order_is_current = (
        len(meshes_to_join) == 1
        and shapekey_order_matches_saved(meshes_to_join[0].name))

    set_default_stage()
    unselect_all()

    if apply_transformations:
        apply_transforms(armature_name=armature_name)

    unselect_all()
    # Apply existing decimation modifiers and select the meshes for joining
    for mesh in meshes_to_join:
        print(mesh)
        set_active(mesh)

        # Apply decimation modifiers
        for mod in mesh.modifiers:
            if mod.type == 'DECIMATE':
                if mod.decimate_type == 'COLLAPSE' and mod.ratio == 1:
                    mesh.modifiers.remove(mod)
                    continue
                if mod.decimate_type == 'UNSUBDIV' and mod.iterations == 0:
                    mesh.modifiers.remove(mod)
                    continue

                if has_shapekeys(mesh):
                    bpy.ops.object.shape_key_remove(all=True)
                apply_modifier(mod)
            elif mod.type == 'SUBSURF':
                mesh.modifiers.remove(mod)
            elif mod.type == 'MIRROR':
                if not has_shapekeys(mesh):
                    apply_modifier(mod)

        # Standardize UV maps name
        if version_2_79_or_older():
            if mesh.data.uv_textures:
                mesh.data.uv_textures[0].name = 'UVMap'
            for mat_slot in mesh.material_slots:
                if mat_slot and mat_slot.material:
                    for tex_slot in mat_slot.material.texture_slots:
                        if tex_slot and tex_slot.texture and tex_slot.texture_coords == 'UV':
                            tex_slot.uv_layer = 'UVMap'
        else:
            if mesh.data.uv_layers:
                mesh.data.uv_layers[0].name = 'UVMap'
    # Get the name of the active mesh in order to check if it was deleted later
    active_mesh_name = get_active().name

    # Join the meshes
    if bpy.ops.object.join.poll():
        bpy.ops.object.join()
    else:
        print('NO MESH COMBINED!')
    # Delete meshes that somehow weren't deleted. Both pre and post join mesh deletion methods are needed!
    for mesh in get_meshes_objects(armature_name=armature_name, check=check_meshes):
        if mesh.name == active_mesh_name:
            set_active(mesh)
        elif mesh.name in meshes_to_join:
            delete(mesh)
            print('DELETED', mesh.name, mesh.users)
    # Rename result to Body and correct modifiers
    mesh = get_active()
    if mesh:
        # If its the only mesh in the armature left, rename it to Body
        if len(get_meshes_objects(armature_name=armature_name, check=check_meshes)) == 1:
            mesh.name = 'Body'
        mesh.parent_type = 'OBJECT'
        repair_mesh(mesh, armature_name)

        if repair_shape_keys and not saved_order_is_current:
            repair_shapekey_order(mesh.name)# 浼间箮鏈夐棶棰橈紝瀵艰嚧鍗℃
    reset_context_scenes()
    # Update the material list of the Material Combiner
    update_material_list()

    return mesh








































# image name -> does its alpha carry transparency (textures are read once, not once per material)
_ALPHA_TRANSPARENCY_CACHE = {}














# Names that belong to helper bones (twist bones, skin fixes, IK/FK controls, dummies). When a
# standard limb name is missing, the chain is walked upwards and these are skipped - the model's
# real limb bone sits above/below them.
HELPER_BONE_PATTERN = re.compile(
    r'(twist|fix|dummy|shadow|helper|adj|ctrl|control|ik_|_ik|fk_|_fk|pole|skn_|ctr_|q_|j_|seg|'
    r'キャンセル|捩|補助|錘|ダミー|シャドウ)', re.IGNORECASE)

LIMB_CHAINS = (
    ('Left wrist', ('Left elbow', 'Left arm')),
    ('Right wrist', ('Right elbow', 'Right arm')),
    ('Left ankle', ('Left knee', 'Left leg')),
    ('Right ankle', ('Right knee', 'Right leg')),
)


















# 3ds Max Biped rigs (FBX rips of game models) name their bones "Bip001 L UpperArm",
# "Bip002 L Calf", ... The repair only knows MMD names, so such a rig kept its Biped names and its
# bone orientation was never fixed. Mapping the keywords covers every BipXXX rig at once.
BIPED_SIDES = {'l': 'Left', 'left': 'Left', 'r': 'Right', 'right': 'Right'}
BIPED_KEYWORDS = {
    'pelvis': 'Hips',
    'hips': 'Hips',
    'spine': 'Spine',
    'spine1': 'Chest',
    'spine2': 'Upper Chest',
    'spine3': 'Upper Chest',
    'neck': 'Neck',
    'neck1': 'Neck',
    'head': 'Head',
    'head1': 'Head',
    'clavicle': 'shoulder',
    'upperarm': 'arm',
    'forearm': 'elbow',
    'hand': 'wrist',
    'thigh': 'leg',
    'calf': 'knee',
    'foot': 'ankle',
    'toe': 'toe',
    'toe0': 'toe',
}
BIPED_FINGERS = {
    'finger0': 'Thumb',
    'finger1': 'IndexFinger',
    'finger2': 'MiddleFinger',
    'finger3': 'RingFinger',
    'finger4': 'LittleFinger',
}
BIPED_RE = re.compile(r'^bip\s*\d+[\s_]*(.*)$', re.IGNORECASE)










def apply_transforms(armature_name=None):
    """Isolate shared data before baking transforms because linked users have independent transforms."""
    if not armature_name:
        armature_name = bpy.context.scene.armature
    armature = get_armature(armature_name=armature_name)
    unselect_all()
    set_active(armature)
    switch('OBJECT')
    objects = [armature, *get_meshes_objects(armature_name=armature_name)]
    isolated = 0
    for obj in objects:
        unselect_all()
        set_active(obj)
        original = obj.data
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True, isolate_users=True)
        isolated += obj.data != original
    print('Applied transforms to %d object(s); isolated %d shared data-block(s).' % (len(objects), isolated))


def apply_all_transforms():

    def apply_transforms_with_children(parent):
        if not is_in_view_layer(parent):
            return
        unselect_all()
        set_active(parent)
        switch('OBJECT')
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        for child in parent.children:
            apply_transforms_with_children(child)

    for obj in get_objects():
        if not obj.parent:
            apply_transforms_with_children(obj)


def reset_transforms(armature_name=None):
    if not armature_name:
        armature_name = bpy.context.scene.armature
    armature = get_armature(armature_name=armature_name)

    # Reset transforms on armature
    for i in range(0, 3):
        armature.location[i] = 0
        armature.rotation_euler[i] = 0
        armature.scale[i] = 1

    # Apply transforms of meshes
    for mesh in get_meshes_objects(armature_name=armature_name):
        for i in range(0, 3):
            mesh.location[i] = 0
            mesh.rotation_euler[i] = 0
            mesh.scale[i] = 1


def separate_by_materials(context, mesh):
    prepare_separation(mesh)

    utils.separateByMaterials(mesh)

    for ob in context.selected_objects:
        if ob.type == 'MESH':
            hide(ob, False)
            clean_shapekeys(ob)

    utils.clearUnusedMeshes()

    # Update the material list of the Material Combiner
    update_material_list()


def separate_by_loose_parts(context, mesh):
    prepare_separation(mesh)

    # Correctly put mesh together. This is done to prevent extremely small pieces.
    # This essentially does nothing but merges the extremely small parts together.
    remove_doubles(mesh, 0, save_shapes=True)

    utils.separateByMaterials(mesh)

    meshes = []
    for ob in context.selected_objects:
        if ob.type == 'MESH':
            hide(ob, False)
            meshes.append(ob)

    wm = bpy.context.window_manager
    current_step = 0
    wm.progress_begin(current_step, len(meshes))

    for mesh in meshes:
        unselect_all()
        set_active(mesh)
        bpy.ops.mesh.separate(type='LOOSE')

        meshes2 = []
        for ob in context.selected_objects:
            if ob.type == 'MESH':
                meshes2.append(ob)

        ## This crashes blender, but would be better
        # unselect_all()
        # for mesh2 in meshes2:
        #     if len(mesh2.data.vertices) <= 3:
        #         select(mesh2)
        #     elif bpy.ops.object.join.poll():
        #         bpy.ops.object.join()
        #         unselect_all()

        for mesh2 in meshes2:
            clean_shapekeys(mesh2)

        current_step += 1
        wm.progress_update(current_step)

    wm.progress_end()

    utils.clearUnusedMeshes()

    # Update the material list of the Material Combiner
    update_material_list()


def separate_by_shape_keys(context, mesh):
    prepare_separation(mesh)

    switch('EDIT')
    bpy.ops.mesh.select_mode(type="VERT")
    bpy.ops.mesh.select_all(action='DESELECT')

    # Work on the edit mesh: writing Mesh.vertices[i].select from object mode is not
    # reliably picked up when entering edit mode again, which made the following INVERT
    # end up with an empty selection ("Nothing selected" from bpy.ops.mesh.separate).
    import bmesh

    if not has_shapekeys(mesh):
        switch('OBJECT')
        return False

    moved = set()
    for kb in mesh.data.shape_keys.key_blocks:
        for i, (v0, v1) in enumerate(zip(kb.relative_key.data, kb.data)):
            if v0.co != v1.co:
                moved.add(i)

    bm = bmesh.from_edit_mesh(mesh.data)
    for vert in bm.verts:
        vert.select = vert.index in moved
    bm.select_flush(True)
    bmesh.update_edit_mesh(mesh.data)

    if not moved or len(moved) == len(bm.verts):
        switch('OBJECT')
        return False

    bpy.ops.mesh.select_all(action='INVERT')
    if not any(vert.select for vert in bmesh.from_edit_mesh(mesh.data).verts):
        switch('OBJECT')
        return False

    bpy.ops.mesh.separate(type='SELECTED')

    for ob in context.selected_objects:
        if ob.type == 'MESH':
            if ob != get_active():
                print('not active', ob.name)
                active_tmp = get_active()
                ob.name = ob.name.replace('.001', '') + '.no_shapes'
                set_active(ob)
                bpy.ops.object.shape_key_remove(all=True)
                set_active(active_tmp)
                select(ob, False)
            else:
                print('active', ob.name)
                clean_shapekeys(ob)
                switch('OBJECT')

    utils.clearUnusedMeshes()

    # Update the material list of the Material Combiner
    update_material_list()
    return True


def separate_by_cats_protection(context, mesh):
    prepare_separation(mesh)

    switch('EDIT')
    bpy.ops.mesh.select_mode(type="VERT")
    bpy.ops.mesh.select_all(action='DESELECT')

    # Same reasoning as separate_by_shape_keys: select on the edit mesh so the selection
    # really survives the mode switches.
    import bmesh

    if not has_shapekeys(mesh):
        switch('OBJECT')
        return False

    moved = set()
    for kb in mesh.data.shape_keys.key_blocks:
        if kb.name == 'Basis Original':
            for i, (v0, v1) in enumerate(zip(kb.relative_key.data, kb.data)):
                if v0.co != v1.co:
                    moved.add(i)

    bm = bmesh.from_edit_mesh(mesh.data)
    for vert in bm.verts:
        vert.select = vert.index in moved
    bm.select_flush(True)
    bmesh.update_edit_mesh(mesh.data)

    if not moved or len(moved) == len(bm.verts):
        switch('OBJECT')
        return False

    bpy.ops.mesh.select_all(action='INVERT')
    if not any(vert.select for vert in bmesh.from_edit_mesh(mesh.data).verts):
        switch('OBJECT')
        return False

    bpy.ops.mesh.separate(type='SELECTED')

    for ob in context.selected_objects:
        if ob.type == 'MESH':
            if ob != get_active():
                print('not active', ob.name)
                active_tmp = get_active()
                ob.name = ob.name.replace('.001', '') + '.no_shapes'
                set_active(ob)
                bpy.ops.object.shape_key_remove(all=True)
                set_active(active_tmp)
                select(ob, False)
            else:
                print('active', ob.name)
                clean_shapekeys(ob)
                switch('OBJECT')

    utils.clearUnusedMeshes()

    # Update the material list of the Material Combiner
    update_material_list()
    return True


def prepare_separation(mesh):
    set_default_stage()
    unselect_all()

    # Remove Rigidbodies and joints
    if bpy.context.scene.remove_rigidbodies_joints:
        for obj in get_objects():
            if 'rigidbodies' in obj.name or 'joints' in obj.name:
                delete_hierarchy(obj)

    save_shapekey_order(mesh.name)
    set_active(mesh)

    for mod in mesh.modifiers:
        if mod.type == 'DECIMATE':
            mesh.modifiers.remove(mod)
        else:
            mod.show_expanded = False

    clean_material_names(mesh)


def clean_shapekeys(mesh, protected_names=()):
    """Keep externally referenced keys because even an empty one is part of the expression map."""
    # Remove empty shapekeys
    if has_shapekeys(mesh):
        for kb in mesh.data.shape_keys.key_blocks:
            if kb.name not in protected_names and can_remove_shapekey(kb):
                mesh.shape_key_remove(kb)
        if len(mesh.data.shape_keys.key_blocks) == 1 and mesh.data.shape_keys.key_blocks[0].name not in protected_names:
            mesh.shape_key_remove(mesh.data.shape_keys.key_blocks[0])


def can_remove_shapekey(key_block):
    if 'mmd_' in key_block.name:
        return True
    if key_block.relative_key == key_block:
        return False  # Basis
    for v0, v1 in zip(key_block.relative_key.data, key_block.data):
        if v0.co != v1.co:
            return False
    return True


def separate_by_verts():
    for obj in bpy.context.selected_objects:
        if obj.type == 'MESH' and len(obj.vertex_groups) > 0:
            Common.set_active(obj)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='VERT')
        for vgroup in obj.vertex_groups:
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.object.vertex_group_set_active(group=vgroup.name)
            bpy.ops.object.vertex_group_select()
            bpy.ops.mesh.separate(type='SELECTED')
        bpy.ops.object.mode_set(mode='OBJECT')


def _set_scene_bone_prop(prop_name, bone_names):
    """Point one of the scene bone drop-downs at the first of *bone_names* that really exists.

    ``get_bones_*`` always returns every bone of the armature (the requested names first), so
    blindly taking its first entry made the eye/head drop-downs point at an unrelated bone - for
    example ``_dummy_LS.L`` on an unfixed MMD model - which then made the eye tracking operator
    fail with a confusing error message.
    """
    armature = get_armature()
    if not armature:
        return None
    for bone_name in bone_names:
        if bone_name in armature.data.bones:
            try:
                setattr(bpy.context.scene, prop_name, bone_name)
            except (TypeError, ValueError):
                return None
            return bone_name
    return None


def reset_context_scenes():
    _set_scene_bone_prop('head', ['Head'])
    _set_scene_bone_prop('eye_left', ['Eye_L', 'EyeReturn_L'])
    _set_scene_bone_prop('eye_right', ['Eye_R', 'EyeReturn_R'])

    meshes = get_meshes(None, bpy.context)
    if len(meshes) > 0:
        mesh = meshes[0][0]
        if not bpy.context.scene.mesh_name_eye:
            bpy.context.scene.mesh_name_eye = mesh
        if not bpy.context.scene.mesh_name_viseme:
            bpy.context.scene.mesh_name_viseme = mesh
        if not bpy.context.scene.merge_mesh:
            bpy.context.scene.merge_mesh = mesh


def _idprop_to_dict(value):
    """Return a *copy* of an ID property group as a plain python dict.

    Keeping a live IDPropertyGroup reference around while ``id['KEY'] = ...`` is
    assigned back to the same ID frees the old group, so every later read through the
    stale python reference is a use-after-free (hard crash in Blender 5.x).
    """
    if not value:
        return {}
    to_dict = getattr(value, 'to_dict', None)
    if callable(to_dict):
        try:
            return to_dict()
        except (TypeError, ValueError):
            pass
    try:
        return dict(value)
    except (TypeError, ValueError):
        return {}


def save_shapekey_order(mesh_name, force=False):
    mesh = get_objects()[mesh_name]
    armature = get_armature()

    if not armature:
        return

    # Get current custom data
    custom_data = _idprop_to_dict(armature.get('CUSTOM'))

    # Create shapekey order
    shape_key_order = []
    if has_shapekeys(mesh):
        for index, shapekey in enumerate(mesh.data.shape_keys.key_blocks):
            shape_key_order.append(shapekey.name)

    # Check if there is already a shapekey order
    if custom_data.get('shape_key_order') and not force:
        # print('SHAPEKEY ORDER ALREADY EXISTS!')
        # print(custom_data['shape_key_order'])
        old_len = len(custom_data.get('shape_key_order'))

        if type(shape_key_order) is str:
            old_len = len(shape_key_order.split(',,,'))

        if len(shape_key_order) <= old_len:
            # print('ABORT')
            return

    # Save order to custom data
    # print('SAVE NEW ORDER')
    custom_data['shape_key_order'] = shape_key_order

    # Save custom data in armature
    armature['CUSTOM'] = custom_data

    # print(armature.get('CUSTOM').get('shape_key_order'))


def repair_shapekey_order(mesh_name):
    armature = get_armature()
    if not armature:
        return

    # Get current custom data (plain dict copy - see _idprop_to_dict)
    custom_data = _idprop_to_dict(armature.get('CUSTOM'))

    # Extract shape keys from string
    shape_key_order = custom_data.get('shape_key_order')
    if not shape_key_order:
        shape_key_order = []
    elif type(shape_key_order) is str:
        shape_key_order = [shape_name for shape_name in shape_key_order.split(',,,')]

    custom_data['shape_key_order'] = list(shape_key_order)
    armature['CUSTOM'] = custom_data

    sort_shape_keys(mesh_name, custom_data['shape_key_order'])
    print("repair_shapekey_order is over!")


def shapekey_order_matches_saved(mesh_name):
    """Return whether a mesh already has the armature's saved key order."""
    mesh = get_objects().get(mesh_name)
    armature = get_armature()
    if not mesh or not armature or not has_shapekeys(mesh):
        return False
    custom_data = _idprop_to_dict(armature.get('CUSTOM'))
    saved_order = custom_data.get('shape_key_order')
    if isinstance(saved_order, str):
        saved_order = saved_order.split(',,,')
    if not saved_order:
        return False
    current_order = [key.name for key in mesh.data.shape_keys.key_blocks]
    return current_order == list(saved_order)


def update_shapekey_orders():
    for armature in get_armature_objects():
        shape_key_order_translated = []

        # Get current custom data
        custom_data = _idprop_to_dict(armature.get('CUSTOM'))
        if not custom_data:
            continue
        order = custom_data.get('shape_key_order')
        if not order:
            continue

        if type(order) is str:
            shape_key_order_temp = order.split(',,,')
            order = []
            for shape_name in shape_key_order_temp:
                order.append(shape_name)

        # Get shape keys and translate them
        for shape_name in order:
            shape_key_order_translated.append(Translate.translate(shape_name, add_space=True, translating_shapes=True)[0])

        # print(armature.name, shape_key_order_translated)
        custom_data['shape_key_order'] = shape_key_order_translated
        armature['CUSTOM'] = custom_data


def sort_shape_keys(mesh_name, shape_key_order=None):
    key_order = []
    mesh = get_objects().get(mesh_name)
    if not mesh or not has_shapekeys(mesh):
        return
    set_active(mesh)
    key_blocks = mesh.data.shape_keys.key_blocks
    # Blender keeps the first (reference) key in place, even if it is not named Basis.
    basis_name = key_blocks[0].name
    order = [
        basis_name,
        'vrc.blink_left',
        'vrc.blink_right',
        'vrc.lowerlid_left',
        'vrc.lowerlid_right',
        'vrc.v_aa',
        'vrc.v_ch',
        'vrc.v_dd',
        'vrc.v_e',
        'vrc.v_ff',
        'vrc.v_ih',
        'vrc.v_kk',
        'vrc.v_nn',
        'vrc.v_oh',
        'vrc.v_ou',
        'vrc.v_pp',
        'vrc.v_rr',
        'vrc.v_sil',
        'vrc.v_ss',
        'vrc.v_th',
        'Basis Original'
    ]
    for key in key_blocks:
        key_order.append(key.name)
    # Keep the caller's explicit category order ahead of the remaining keys.
    for shape in shape_key_order or ():
        if shape not in order and shape != basis_name:
            order.append(shape)
    if key_order != []:
        for shape in key_order:
            if shape not in order:
                order.append(shape)

    # 2. 绛涢€夊嚭缃戞牸涓疄闄呭瓨鍦ㄧ殑閿?
    existing_order = []
    for name in order:
        if name in key_blocks:
            existing_order.append(name)

    # Repaired models normally enter this function with every key already in
    # the requested order. Avoid RNA collection searches, progress updates and
    # active-index writes for hundreds of keys when there is nothing to move.
    if key_order == existing_order:
        mesh.active_shape_key_index = 0
        return

    # shape_key_move only swaps adjacent keys. Count the required swaps before
    # mutating anything, so the limit cannot leave a half-sorted stack.
    max_steps = 3000
    indices = [key_blocks.find(name) for name in existing_order]
    needed_steps = sum(indices[i] > indices[j]
                       for i in range(len(indices)) for j in range(i + 1, len(indices)))
    if needed_steps > max_steps:
        print('Shape key order unchanged: %d moves exceed the %d-step budget.'
              % (needed_steps, max_steps))
        return

    wm = bpy.context.window_manager
    wm.progress_begin(0, len(existing_order))
    try:
        for target_index, target_name in enumerate(existing_order):
            current_index = key_blocks.find(target_name)
            mesh.active_shape_key_index = current_index
            Compat.move_active_shape_key_to(mesh, target_index)
            wm.progress_update(target_index + 1)
    finally:
        wm.progress_end()

    # 4. 閲嶇疆娲诲姩绱㈠紩
    mesh.active_shape_key_index = 0

def sort_shape_keys_Older(mesh_name, shape_key_order=None):
    mesh = get_objects()[mesh_name]
    if not has_shapekeys(mesh):
        return
    set_active(mesh)
    if not shape_key_order:
        shape_key_order = []

    order = [
        'Basis',
        'vrc.blink_left',
        'vrc.blink_right',
        'vrc.lowerlid_left',
        'vrc.lowerlid_right',
        'vrc.v_aa',
        'vrc.v_ch',
        'vrc.v_dd',
        'vrc.v_e',
        'vrc.v_ff',
        'vrc.v_ih',
        'vrc.v_kk',
        'vrc.v_nn',
        'vrc.v_oh',
        'vrc.v_ou',
        'vrc.v_pp',
        'vrc.v_rr',
        'vrc.v_sil',
        'vrc.v_ss',
        'vrc.v_th',
        'Basis Original'
    ]
    for shape in shape_key_order:
        if shape not in order:
            order.append(shape)
    wm = bpy.context.window_manager
    current_step = 0
    wm.progress_begin(current_step, len(order))

    i = 0
    for name in order:
        if name == 'Basis' and 'Basis' not in mesh.data.shape_keys.key_blocks:
            i += 1
            current_step += 1
            wm.progress_update(current_step)
            continue
        for index, shapekey in enumerate(mesh.data.shape_keys.key_blocks):
            if shapekey.name == name:

                mesh.active_shape_key_index = index
                new_index = i
                index_diff = (index - new_index)

                if new_index >= len(mesh.data.shape_keys.key_blocks):
                    Compat.move_active_shape_key('BOTTOM')
                    break

                position_correct = False
                if 0 <= index_diff <= (new_index - 1):
                    while position_correct is False:
                        if mesh.active_shape_key_index != new_index:
                            Compat.move_active_shape_key('UP')
                        else:
                            position_correct = True
                else:
                    if mesh.active_shape_key_index > new_index:
                        Compat.move_active_shape_key('TOP')

                    position_correct = False
                    while position_correct is False:
                        if mesh.active_shape_key_index != new_index:
                            Compat.move_active_shape_key('DOWN')
                        else:
                            position_correct = True

                i += 1
                break

        current_step += 1
        wm.progress_update(current_step)
    mesh.active_shape_key_index = 0

    wm.progress_end()








def delete_hierarchy(parent):
    unselect_all()
    to_delete = []

    def get_child_names(obj):
        for child in obj.children:
            to_delete.append(child)
            if child.children:
                get_child_names(child)

    get_child_names(parent)
    to_delete.append(parent)

    objs = bpy.data.objects
    for obj in to_delete:
        objs.remove(objs[obj.name], do_unlink=True)
    # No refresh_view_layer() here on purpose: the view layer may keep a stale None slot for
    # a removed object and get_objects() cleans that up lazily. Forcing a depsgraph update
    # after every single removal makes bulk deletions (thousands of rigid body objects)
    # take hours.


def delete(obj):
    if obj.parent:
        for child in obj.children:
            child.parent = obj.parent

    objs = bpy.data.objects
    objs.remove(objs[obj.name], do_unlink=True)
    # see delete_hierarchy(): the stale view layer slot is cleaned up lazily by get_objects()


def days_between(d1, d2, time_format):
    d1 = datetime.strptime(d1, time_format)
    d2 = datetime.strptime(d2, time_format)
    return abs((d2 - d1).days)






def remove_unused_objects():
    default_scene_objects = []
    for obj in get_objects():
        if (obj.type == 'CAMERA' and obj.name == 'Camera') \
                or (obj.type == 'LAMP' and obj.name == 'Lamp') \
                or (obj.type == 'LIGHT' and obj.name == 'Light') \
                or (obj.type == 'MESH' and obj.name == 'Cube'):
            default_scene_objects.append(obj)

    if len(default_scene_objects) == 3:
        for obj in default_scene_objects:
            delete_hierarchy(obj)


def remove_no_user_objects():
    # print('\nREMOVE OBJECTS')
    for block in get_objects():
        # print(block.name, block.users)
        if block.users == 0:
            print('Removing obj ', block.name)
            delete(block)
    # print('\nREMOVE MESHES')
    for block in bpy.data.meshes:
        # print(block.name, block.users)
        if block.users == 0:
            print('Removing mesh ', block.name)
            bpy.data.meshes.remove(block)
    # print('\nREMOVE MATERIALS')
    for block in bpy.data.materials:
        # print(block.name, block.users)
        if block.users == 0:
            print('Removing material ', block.name)
            bpy.data.materials.remove(block)

    # print('\nREMOVE MATS')
    # for block in bpy.data.materials:
    #     print(block.name, block.users)
    #     if block.users == 0:
    #         bpy.data.materials.remove(block)








dpi_scale = 3
error = []
override = False


def show_error(scale, error_list, override_header=False):
    global override, dpi_scale, error
    override = override_header
    dpi_scale = scale

    if type(error_list) is str:
        error_list = error_list.split('\n')

    error = error_list

    header = t('ShowError.label')
    if override:
        header = error_list[0]

    ShowError.bl_label = header
    try:
        bpy.utils.register_class(ShowError)
    except ValueError:
        bpy.utils.unregister_class(ShowError)
        bpy.utils.register_class(ShowError)

    bpy.ops.cats_common.show_error('INVOKE_DEFAULT')

    print('')
    print('Report: Error')
    for line in error:
        print('    ' + line)


@register_wrap
class ShowError(bpy.types.Operator):
    bl_idname = 'cats_common.show_error'
    bl_label = t('ShowError.label')

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        dpi_value = Common.get_user_preferences().system.dpi
        return context.window_manager.invoke_props_dialog(self, width=dpi_value * dpi_scale)

    def draw(self, context):
        if not error or len(error) == 0:
            return

        if override and len(error) == 1:
            return

        layout = self.layout
        col = layout.column(align=True)

        first_line = False
        for i, line in enumerate(error):
            if i == 0 and override:
                continue
            if line == '':
                col.separator()
            else:
                row = col.row(align=True)
                row.scale_y = 0.85
                if not first_line:
                    row.label(text=line, icon='ERROR')
                    first_line = True
                else:
                    row.label(text=line)


def remove_doubles(mesh, threshold, save_shapes=True):
    if not mesh:
        return 0

    # If the mesh has no shapekeys, don't remove doubles
    if not has_shapekeys(mesh) or len(mesh.data.shape_keys.key_blocks) == 1:
        return 0

    pre_tris = len(mesh.data.polygons)

    set_active(mesh)
    switch('EDIT')
    bpy.ops.mesh.select_mode(type="VERT")
    bpy.ops.mesh.select_all(action='DESELECT')

    if save_shapes and has_shapekeys(mesh):
        switch('OBJECT')
        for kb in mesh.data.shape_keys.key_blocks:
            i = 0
            for v0, v1 in zip(kb.relative_key.data, kb.data):
                if v0.co != v1.co:
                    mesh.data.vertices[i].select = True
                i += 1
        switch('EDIT')
        bpy.ops.mesh.select_all(action='INVERT')
    else:
        bpy.ops.mesh.select_all(action='SELECT')

    bpy.ops.mesh.remove_doubles(threshold=threshold)
    bpy.ops.mesh.select_all(action='DESELECT')
    switch('OBJECT')

    return pre_tris - len(mesh.data.polygons)


def get_tricount(obj):
    # Triangulates with Bmesh to avoid messing with the original geometry
    bmesh_mesh = bmesh.new()
    bmesh_mesh.from_mesh(obj.data)

    bmesh.ops.triangulate(bmesh_mesh, faces=bmesh_mesh.faces[:])
    return len(bmesh_mesh.faces)
















def get_user_preferences():
    return bpy.context.user_preferences if hasattr(bpy.context, 'user_preferences') else bpy.context.preferences


def has_shapekeys(mesh):
    if not mesh or not hasattr(mesh, 'data'):
        return False
    if not hasattr(mesh.data, 'shape_keys'):
        return False
    if not mesh.data.shape_keys:
        return False
    return hasattr(mesh.data.shape_keys, 'key_blocks')


def matmul(a, b):
    if version_2_79_or_older():
        return a * b
    return a @ b


def ui_refresh():
    # A way to refresh the ui
    refreshed = False
    while not refreshed:
        if hasattr(bpy.data, 'window_managers'):
            for windowManager in bpy.data.window_managers:
                for window in windowManager.windows:
                    for area in window.screen.areas:
                        area.tag_redraw()
            refreshed = True
            # print('Refreshed UI')
        else:
            time.sleep(0.5)






























                    # if not node.image or not node.image.filepath:
                    #     print('Toon tex removed: Empty, from material', mat_slot.material.name)
                    #     nodes.remove(node)
                    #     continue
                    #
                    # image_filepath = bpy.path.abspath(node.image.filepath)
                    # if not os.path.isfile(image_filepath):
                    #     print('Toon tex removed:', node.image.name, 'from material', mat_slot.material.name)
                    #     nodes.remove(node)





                # if hasattr(node, 'node_tree') and 'matcap_vector' in node.node_tree.name:
                #     for output in node.outputs:
                #         for link in output.links:
                #             mat_slot.material.node_tree.links.remove(link)
                #     continue












def toggle_mmd_tabs_update(self, context):
    toggle_mmd_tabs()


def toggle_mmd_tabs(shutdown_plugin=False):
    mmd_cls = [
        mmd_tool.MMDToolsObjectPanel,
        mmd_tool.MMDDisplayItemsPanel,
        mmd_tool.MMDMorphToolsPanel,
        mmd_tool.MMDRigidbodySelectorPanel,
        mmd_tool.MMDJointSelectorPanel,
        mmd_util_tools.MMDMaterialSorter,
        mmd_util_tools.MMDMeshSorter,
    ]
    mmd_cls_shading = [
        mmd_view_prop.MMDViewPanel,
        mmd_view_prop.MMDSDEFPanel,
    ]

    if not version_2_79_or_older():
        mmd_cls = mmd_cls + mmd_cls_shading

    # If the plugin is shutting down, load the mmd_tools tabs before that, to avoid issues when unregistering mmd_tools
    if bpy.context.scene.show_mmd_tabs or shutdown_plugin:
        for cls in mmd_cls:
            try:
                bpy.utils.register_class(cls)
            except:
                pass
    else:
        for cls in reversed(mmd_cls):
            try:
                bpy.utils.unregister_class(cls)
            except:
                pass

        from . import settings as Settings
        Settings.update_settings_data()



"""
HTML <-> text conversions.
http://stackoverflow.com/questions/328356/extracting-text-from-html-file-using-python
"""


class _HTMLToText(HTMLParser):
    def __init__(self):
        HTMLParser.__init__(self)
        self._buf = []
        self.hide_output = False

    def handle_starttag(self, tag, attrs):
        if tag in ('p', 'br') and not self.hide_output:
            self._buf.append('\n')
        elif tag in ('script', 'style'):
            self.hide_output = True

    def handle_startendtag(self, tag, attrs):
        if tag == 'br':
            self._buf.append('\n')

    def handle_endtag(self, tag):
        if tag == 'p':
            self._buf.append('\n')
        elif tag in ('script', 'style'):
            self.hide_output = False

    def handle_data(self, text):
        if text and not self.hide_output:
            self._buf.append(re.sub(r'\s+', ' ', text))

    def handle_entityref(self, name):
        if name in name2codepoint and not self.hide_output:
            c = chr(name2codepoint[name])
            self._buf.append(c)

    def handle_charref(self, name):
        if not self.hide_output:
            n = int(name[1:], 16) if name.startswith('x') else int(name)
            self._buf.append(chr(n))

    def get_text(self):
        return re.sub(r' +', ' ', ''.join(self._buf))


def html_to_text(html):
    """
    Given a piece of HTML, return the plain text it contains.
    This handles entities and char refs, but not javascript and stylesheets.
    """
    parser = _HTMLToText()
    try:
        parser.feed(html)
        parser.close()
    except:  # HTMLParseError: No good replacement?
        pass
    return parser.get_text()


""" === THIS CODE COULD BE USEFUL === """

# def addvertex(meshname, shapekey_name):
#     mesh = get_objects()[meshname].data
#     bm = bmesh.new()
#     bm.from_mesh(mesh)
#     bm.verts.ensure_lookup_table()
#
#     print(" ")
#     if shapekey_name in bm.verts.layers.shape.keys():
#         val = bm.verts.layers.shape.get(shapekey_name)
#         print("%s = %s" % (shapekey_name, val))
#         sk = mesh.shape_keys.key_blocks[shapekey_name]
#         print("v=%f, f=%f" % (sk.value, sk.frame))
#         for i in range(len(bm.verts)):
#             v = bm.verts[i]
#             delta = v[val] - v.co
#             if (delta.length > 0):
#                 print("v[%d]+%s" % (i, delta))
#
#     print(" ")

# === THIS CODE COULD BE USEFUL ===

# Check which shape keys will be deleted on export by Blender
# def checkshapekeys():
#     for ob in get_objects():
#         if ob.type == 'MESH':
#             mesh = ob
#     bm = bmesh.new()
#     bm.from_mesh(mesh.data)
#     bm.verts.ensure_lookup_table()
#
#     deleted_shapes = []
#     for key in bm.verts.layers.shape.keys():
#         if key == 'Basis':
#             continue
#         val = bm.verts.layers.shape.get(key)
#         delete = True
#         for vert in bm.verts:
#             delta = vert[val] - vert.co
#             if delta.length > 0:
#                 delete = False
#                 break
#         if delete:
#             deleted_shapes.append(key)
#
#     return deleted_shapes

# # Repair vrc shape keys old
# def repair_shapekeys():
#     for ob in get_objects():
#         if ob.type == 'MESH':
#             mesh = ob
#             bm = bmesh.new()
#             bm.from_mesh(mesh.data)
#             bm.verts.ensure_lookup_table()
#
#             for key in bm.verts.layers.shape.keys():
#                 if not key.startswith('vrc'):
#                     continue
#
#                 value = bm.verts.layers.shape.get(key)
#                 for vert in bm.verts:
#                     shapekey = vert
#                     shapekey_coords = mesh.matrix_world * shapekey[value]
#                     shapekey_coords[2] -= 0.00001
#                     shapekey[value] = mesh.matrix_world.inverted() * shapekey_coords
#                     break
#
#             bm.to_mesh(mesh.data)

# === THIS CODE COULD BE USEFUL ===

def _load_common_domain(name):
    """Reload helper code during hot updates and repair module metadata overwritten by the older namespace wiring."""
    import importlib
    from importlib.util import spec_from_file_location
    from pathlib import Path
    qualified = __package__ + '.' + name
    module = importlib.import_module(qualified)
    module.__name__ = qualified
    module.__package__ = __package__
    module.__spec__ = spec_from_file_location(qualified,Path(__file__).with_name(name+'.py'))
    return importlib.reload(module)


# Refresh domain helpers before re-exporting them, including existing live
# modules whose previous wiring replaced __name__, __file__ and __spec__.
_common_images = _load_common_domain('common_images')
_common_naming = _load_common_domain('common_naming')
_common_bones = _load_common_domain('common_bones')
_common_weights = _load_common_domain('common_weights')
_common_materials = _load_common_domain('common_materials')

_COMMON_DOMAIN_MODULES = (_common_images, _common_naming, _common_bones, _common_weights, _common_materials,)
for _domain_module in _COMMON_DOMAIN_MODULES:
    for _domain_name in _domain_module.__all__:
        globals()[_domain_name] = getattr(_domain_module, _domain_name)
_common_namespace = {name:value for name,value in globals().items() if not name.startswith('__')}
for _domain_module in _COMMON_DOMAIN_MODULES:
    _domain_module._wire_common(_common_namespace)
del _domain_module, _domain_name, _common_namespace
