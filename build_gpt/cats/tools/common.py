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
from mathutils import Vector
from datetime import datetime
from html.parser import HTMLParser
from html.entities import name2codepoint

from . import common as Common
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
    return bpy.app.version < (2, 80)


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

    # Remove rigidbody collections, as they cause issues if they are not in the view_layer
    if not version_2_79_or_older() and bpy.context.scene.remove_rigidbodies_joints:
        # MMD models can carry thousands of rigid body / joint objects (this file had ~9200).
        # They are removed in bulk and the view layer is refreshed once at the end - deleting
        # them one by one with a depsgraph update each time took hours.
        for collection in list(bpy.data.collections):
            if 'rigidbody' not in collection.name.lower():
                continue
            objects = bpy.data.objects
            for obj in list(collection.objects):
                existing = objects.get(obj.name)
                if existing is not None:
                    objects.remove(existing, do_unlink=True)
            try:
                bpy.data.collections.remove(collection)
            except (RuntimeError, ReferenceError):
                pass
        refresh_view_layer()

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


def remove_bone(find_bone):
    armature = get_armature()
    switch('EDIT')
    for bone in armature.data.edit_bones:
        if bone.name == find_bone:
            armature.data.edit_bones.remove(bone)


def remove_empty():
    armature = set_default_stage()
    if armature.parent and armature.parent.type == 'EMPTY':
        unselect_all()
        set_active(armature.parent)
        # use_global was removed in Blender 4.1+
        bpy.ops.object.delete()
        unselect_all()


def get_bone_angle(p1, p2):
    try:
        ret = degrees((p1.head - p1.tail).angle(p2.head - p2.tail))
    except ValueError:
        ret = 0

    return ret


def remove_unused_vertex_groups(ignore_main_bones=False):
    remove_count = 0
    unselect_all()
    for mesh in get_meshes_objects(mode=2):
        mesh.update_from_editmode()

        vgroup_used = {i: False for i, k in enumerate(mesh.vertex_groups)}

        for v in mesh.data.vertices:
            for g in v.groups:
                if g.weight > 0.0:
                    vgroup_used[g.group] = True

        for i, used in sorted(vgroup_used.items(), reverse=True):
            if not used:
                if ignore_main_bones and mesh.vertex_groups[i].name in Bones.dont_delete_these_main_bones:
                    continue
                mesh.vertex_groups.remove(mesh.vertex_groups[i])
                remove_count += 1
    return remove_count


def remove_unused_vertex_groups_of_mesh(mesh):
    remove_count = 0
    unselect_all()
    mesh.update_from_editmode()

    vgroup_used = {i: False for i, k in enumerate(mesh.vertex_groups)}

    for v in mesh.data.vertices:
        for g in v.groups:
            if g.weight > 0.0:
                vgroup_used[g.group] = True

    for i, used in sorted(vgroup_used.items(), reverse=True):
        if not used:
            mesh.vertex_groups.remove(mesh.vertex_groups[i])
            remove_count += 1
    return remove_count


def find_center_vector_of_vertex_group(mesh, vertex_group):
    data = mesh.data
    verts = data.vertices
    verts_in_group = []

    for vert in verts:
        i = vert.index
        try:
            if mesh.vertex_groups[vertex_group].weight(i) > 0:
                verts_in_group.append(vert)
        except RuntimeError:
            # vertex is not in the group
            pass

    # Find the average vector point of the vertex cluster
    divide_by = len(verts_in_group)
    total = Vector()

    if divide_by == 0:
        return False

    for vert in verts_in_group:
        total += vert.co

    average = total / divide_by

    return average


def vertex_group_exists(mesh_name, bone_name):
    mesh = get_objects().get(mesh_name)
    if not mesh or mesh.type != 'MESH':
        return False

    group = mesh.vertex_groups.get(bone_name)
    if group is None:
        return False

    data = mesh.data
    verts = data.vertices

    for vert in verts:
        i = vert.index
        try:
            group.weight(i)
            return True
        except:
            pass

    return False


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


def get_bones_head(self, context):
    return get_bones(names=['Head'])


def get_bones_eye_l(self, context):
    return get_bones(names=['Eye_L', 'EyeReturn_L'])


def get_bones_eye_r(self, context):
    return get_bones(names=['Eye_R', 'EyeReturn_R'])


def get_bones_merge(self, context):
    return get_bones(armature_name=bpy.context.scene.merge_armature_into)


# names - The first object will be the first one in the list. So the first one has to be the one that exists in the most models
def get_bones(names=None, armature_name=None, check_list=False):
    if not names:
        names = []
    if not armature_name:
        armature_name = bpy.context.scene.armature

    choices = []
    armature = get_armature(armature_name=armature_name)

    if not armature:
        bpy.types.Object.Enum = choices
        return bpy.types.Object.Enum

    # print("")
    # print("START DEBUG UNICODE")
    # print("")
    for bone in armature.data.bones:
        # print(bone.name)
        try:
            # 1. Will be returned by context.scene
            # 2. Will be shown in lists
            # 3. will be shown in the hover description (below description)
            choices.append((bone.name, bone.name, bone.name))
        except UnicodeDecodeError:
            print("ERROR", bone.name)

    choices.sort(key=lambda x: tuple(x[0].lower()))

    choices2 = []
    for name in names:
        if name in armature.data.bones and choices[0][0] != name:
            choices2.append((name, name, name))

    if not check_list:
        for choice in choices:
            choices2.append(choice)

    bpy.types.Object.Enum = choices2

    return bpy.types.Object.Enum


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


def fix_armature_names(armature_name=None):
    if not armature_name:
        armature_name = bpy.context.scene.armature
    base_armature = get_armature(armature_name=bpy.context.scene.merge_armature_into)
    merge_armature = get_armature(armature_name=bpy.context.scene.merge_armature)

    # Armature should be named correctly (has to be at the end because of multiple armatures)
    armature = get_armature(armature_name=armature_name)
    armature.name = 'Armature'
    if not armature.data.name.startswith('Armature'):
        Translate.update_dictionary(armature.data.name)
        armature.data.name = 'Armature (' + Translate.translate(armature.data.name, add_space=True)[0] + ')'

    # Reset the armature lists
    try:
        bpy.context.scene.armature = armature.name
    except TypeError:
        pass

    try:
        if base_armature:
            bpy.context.scene.merge_armature_into = base_armature.name
    except TypeError:
        pass

    try:
        if merge_armature:
            bpy.context.scene.merge_armature = merge_armature.name
    except TypeError:
        pass


def get_texture_sizes(self, context):
    bpy.types.Object.Enum = [
        ("1024", "1024 (low)", "1024"),
        ("2048", "2048 (medium)", "2048"),
        ("4096", "4096 (high)", "4096")
    ]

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


def join_meshes(armature_name=None, mode=0, apply_transformations=True, repair_shape_keys=True):
    # Modes:
    # 0 - Join all meshes
    # 1 - Join selected only
    print("Join_meshes")

    if not armature_name:
        armature_name = bpy.context.scene.armature

    # Get meshes to join
    meshes_to_join = [mesh for mesh in get_meshes_objects(
        armature_name=armature_name, mode=3 if mode == 1 else 0)
        if not mesh.get('cats_duplicate_shadow_surface')]
    if not meshes_to_join:
        reset_context_scenes()
        return None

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
    for mesh in get_meshes_objects(armature_name=armature_name):
        if mesh.name == active_mesh_name:
            set_active(mesh)
        elif mesh.name in meshes_to_join:
            delete(mesh)
            print('DELETED', mesh.name, mesh.users)
    # Rename result to Body and correct modifiers
    mesh = get_active()
    if mesh:
        # If its the only mesh in the armature left, rename it to Body
        if len(get_meshes_objects(armature_name=armature_name)) == 1:
            mesh.name = 'Body'
        mesh.parent_type = 'OBJECT'
        repair_mesh(mesh, armature_name)

        if repair_shape_keys:
            repair_shapekey_order(mesh.name)# 浼间箮鏈夐棶棰橈紝瀵艰嚧鍗℃
    reset_context_scenes()
    # Update the material list of the Material Combiner
    update_material_list()

    return mesh


def repair_mesh(mesh, armature_name):
    mesh.parent_type = 'OBJECT'
    armature = get_armature(armature_name=armature_name)
    if armature:
        matrix_world = mesh.matrix_world.copy()
        mesh.parent = armature
        mesh.matrix_world = matrix_world
    # Remove duplicate armature modifiers
    mod_count = 0
    for mod in list(mesh.modifiers):
        mod.show_expanded = False
        if mod.type == 'ARMATURE':
            mod_count += 1
            if mod_count > 1:
                mesh.modifiers.remove(mod)
                continue
            mod.object = armature
            mod.show_viewport = True
    # Add armature mod if there is none
    if mod_count == 0:
        mod = mesh.modifiers.new("Armature", 'ARMATURE')
        mod.object = armature
    print("repair_mesh is over!")


def _mesh_weight_map(mesh, group):
    weights = {}
    if not mesh or not group:
        return weights

    for vertex in mesh.data.vertices:
        try:
            weight = group.weight(vertex.index)
        except RuntimeError:
            continue
        if weight > 0.0:
            weights[vertex.index] = min(max(weight, 0.0), 1.0)
    return weights


def _merge_vertex_group_into(mesh, source_group, target_group):
    if not mesh or not source_group or not target_group or source_group.index == target_group.index:
        return 0

    changed = 0
    source_weights = _mesh_weight_map(mesh, source_group)
    for vertex_index, source_weight in source_weights.items():
        try:
            target_weight = target_group.weight(vertex_index)
        except RuntimeError:
            target_weight = 0.0
        target_group.add([vertex_index], min(source_weight + target_weight, 1.0), 'REPLACE')
        changed += 1

    mesh.vertex_groups.remove(source_group)
    return changed


def _merge_duplicate_bone_vertex_groups(mesh, bone_names):
    if not mesh or not bone_names:
        return 0

    changed = 0
    exact_names = set(bone_names)
    case_map = {name.casefold(): name for name in bone_names}
    for group in list(mesh.vertex_groups):
        if group.name in exact_names:
            continue

        target_name = case_map.get(group.name.casefold())
        if not target_name or target_name == group.name:
            continue

        target_group = mesh.vertex_groups.get(target_name)
        if target_group:
            changed += _merge_vertex_group_into(mesh, group, target_group)
        else:
            group.name = target_name
            changed += 1

    return changed


def _normalize_deform_vertex_weights(mesh, deform_group_names):
    if not mesh or not deform_group_names:
        return 0

    deform_groups = [group for group in mesh.vertex_groups if group.name in deform_group_names]
    if not deform_groups:
        return 0

    changed = 0
    deform_indices = {group.index for group in deform_groups}
    index_to_group = {group.index: group for group in deform_groups}
    normalized = []

    for vertex in mesh.data.vertices:
        current = []
        total = 0.0
        for assignment in vertex.groups:
            if assignment.group not in deform_indices:
                continue
            weight = min(max(assignment.weight, 0.0), 1.0)
            if weight <= 0.0:
                continue
            current.append((assignment.group, weight))
            total += weight

        if total <= 0.0:
            continue

        if abs(total - 1.0) <= 0.0005 and all(abs(weight - min(max(weight, 0.0), 1.0)) <= 0.0005 for _, weight in current):
            continue

        for group_index, weight in current:
            normalized.append((index_to_group[group_index], vertex.index, weight / total))

    for group, vertex_index, weight in normalized:
        group.add([vertex_index], weight, 'REPLACE')
        changed += 1

    return changed


def repair_armature_binding(armature=None, normalize_weights=True):
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return {'meshes': 0, 'weight_updates': 0, 'group_updates': 0, 'deform_bones': 0}

    armature_name = armature.name
    bone_names = {bone.name for bone in armature.data.bones}
    weighted_bone_names = set()
    stats = {'meshes': 0, 'weight_updates': 0, 'group_updates': 0, 'deform_bones': 0}

    switch('OBJECT')
    meshes = []
    for mesh in get_meshes_objects(armature_name=armature_name, mode=0, check=False):
        if mesh not in meshes:
            meshes.append(mesh)
    for mesh in get_meshes_objects(mode=2, check=False):
        if mesh in meshes:
            continue
        if any(mod.type == 'ARMATURE' and mod.object == armature for mod in mesh.modifiers):
            meshes.append(mesh)

    for mesh in meshes:
        if not mesh or mesh.type != 'MESH':
            continue

        stats['meshes'] += 1
        mesh.update_from_editmode()
        repair_mesh(mesh, armature_name)
        stats['group_updates'] += _merge_duplicate_bone_vertex_groups(mesh, bone_names)
        mesh.data.update()

        mesh_bone_groups = {group.name for group in mesh.vertex_groups if group.name in bone_names}
        for vertex in mesh.data.vertices:
            for assignment in vertex.groups:
                if assignment.weight <= 0.0:
                    continue
                if assignment.group < len(mesh.vertex_groups):
                    group_name = mesh.vertex_groups[assignment.group].name
                    if group_name in mesh_bone_groups:
                        weighted_bone_names.add(group_name)

        if normalize_weights:
            stats['weight_updates'] += _normalize_deform_vertex_weights(mesh, mesh_bone_groups)
            mesh.data.update()

    if weighted_bone_names:
        switch('OBJECT')
        for bone in armature.data.bones:
            if bone.name in weighted_bone_names and not bone.use_deform:
                bone.use_deform = True
                stats['deform_bones'] += 1

    print('repair_armature_binding:', stats)
    return stats


def _fold_fullwidth_ascii(text):
    folded = []
    for char in str(text):
        code = ord(char)
        if code == 0x3000:
            folded.append(' ')
        elif 0xFF01 <= code <= 0xFF5E:
            folded.append(chr(code - 0xFEE0))
        else:
            folded.append(char)
    return ''.join(folded)


def _control_bone_key(name):
    key = _fold_fullwidth_ascii(name).casefold()
    key = re.sub(r'[\s\-.|:]+', '_', key)
    return key.strip('_')


def is_ik_fk_control_bone_name(name, preserve_ik=True, preserve_fk=True, preserve_controls=True):
    key = _control_bone_key(name)
    compact = key.replace('_', '')
    if not compact:
        return False

    ik_tokens = ('ik', 'legik')
    fk_tokens = ('fk',)
    control_tokens = (
        'ctrl', 'ctl', 'control', 'controller', 'dummy',
        'target', 'pole', 'parentnode', 'controlnode', 'root', 'center',
        'centre', 'groove', 'waistcancel', 'handdummy',
        '全ての親', '全親', '親', '操作', '補助', 'グルーブ',
    )
    if preserve_ik and any(token in key or token in compact for token in ik_tokens):
        return True
    if preserve_fk and any(token in key or token in compact for token in fk_tokens):
        return True
    if preserve_controls and any(token in key or token in compact for token in control_tokens):
        return True
    return False


def _constraint_target_bones(constraint, armature):
    names = set()
    target = getattr(constraint, 'target', None)
    if target and target.type == 'ARMATURE' and target != armature:
        return names

    for attr in ('subtarget', 'pole_subtarget'):
        value = getattr(constraint, attr, '')
        if value:
            names.add(value)
    return names


def _pose_constraint_is_ik_fk_related(
        pose_bone,
        constraint,
        armature,
        protected_names=None,
        preserve_ik=True,
        preserve_fk=True,
        preserve_constraints=True):
    if protected_names is None:
        protected_names = set()

    if preserve_constraints:
        return True
    if preserve_ik and constraint.type == 'IK':
        return True
    if is_ik_fk_control_bone_name(pose_bone.name, preserve_ik, preserve_fk, preserve_fk):
        return True
    if is_ik_fk_control_bone_name(constraint.name, preserve_ik, preserve_fk, preserve_fk):
        return True

    for target_name in _constraint_target_bones(constraint, armature):
        if target_name in protected_names:
            return True
        if is_ik_fk_control_bone_name(target_name, preserve_ik, preserve_fk, preserve_fk):
            return True
    return False


def _armature_bone_names(armature):
    if not armature:
        return []
    bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    return [name for name in (_safe_bone_name(bone) for bone in bones) if name]


def _safe_bone_name(bone):
    """Bone name as a str, or None when Blender cannot decode it.

    MMD models can contain bone names stored as raw Shift-JIS bytes; reading ``Bone.name`` then
    raises ``UnicodeDecodeError``. Such a bone can never be a controller, so it is simply skipped
    instead of letting the whole repair abort.
    """
    try:
        return bone.name
    except UnicodeDecodeError:
        return None


def get_ik_fk_control_bone_names(armature=None, preserve_ik=True, preserve_fk=True, preserve_constraints=True):
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return set()

    protected = {
        name for name in _armature_bone_names(armature)
        if is_ik_fk_control_bone_name(name, preserve_ik, preserve_fk, preserve_fk)
    }

    if armature.pose:
        for pose_bone in armature.pose.bones:
            if is_ik_fk_control_bone_name(pose_bone.name, preserve_ik, preserve_fk, preserve_fk):
                protected.add(pose_bone.name)
            for constraint in pose_bone.constraints:
                target_names = _constraint_target_bones(constraint, armature)
                is_ik_constraint = preserve_ik and constraint.type == 'IK'
                has_named_control = (
                    is_ik_fk_control_bone_name(constraint.name, preserve_ik, preserve_fk, preserve_fk)
                    or any(is_ik_fk_control_bone_name(target_name, preserve_ik, preserve_fk, preserve_fk)
                           for target_name in target_names)
                )
                if preserve_constraints or is_ik_constraint or has_named_control:
                    protected.add(pose_bone.name)
                    protected.update(target_names)
                if is_ik_constraint:
                    continue
                if is_ik_fk_control_bone_name(constraint.name, preserve_ik, preserve_fk, preserve_fk):
                    continue
                for target_name in target_names:
                    if is_ik_fk_control_bone_name(target_name, preserve_ik, preserve_fk, preserve_fk):
                        protected.add(target_name)

    return protected


def snapshot_bone_parenting(armature=None, bone_names=None):
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return {}

    wanted = set(bone_names) if bone_names is not None else None
    bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    parents = {}
    for bone in bones:
        name = _safe_bone_name(bone)
        if name is None:
            continue
        if wanted is not None and name not in wanted:
            continue
        parents[name] = _safe_bone_name(bone.parent) if bone.parent else None
    return parents


def snapshot_bone_hierarchy(armature=None):
    """Remember ``{bone name: (parent name or None, rest head)}`` before the repair starts."""
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return {}
    bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    snapshot = {}
    for bone in bones:
        name = _safe_bone_name(bone)
        if name is None:
            continue
        snapshot[name] = (_safe_bone_name(bone.parent) if bone.parent else None,
                          bone.head_local.copy())
    return snapshot


def restore_orphan_bone_parents(armature=None, snapshot=None, tolerance=None):
    """Re-attach bones whose parent was deleted to the surviving bone of the same joint.

    MMD rigs duplicate their skeleton: next to ``ひざ`` (knee) there is ``ひざD``, ``_dummy_ひざD``
    and ``_shadow_ひざD``. The repair deletes those twins, and their children (accessory bones such
    as a leg tie, a shoelace or a bag) then hang off whatever survived closest in the hierarchy -
    usually one joint too high, so the accessory stops following the knee or the ankle.

    Every original bone is followed by its **rest position** (the repair renames bones, so names are
    useless here) and the original parent chain is walked upwards until a bone that survived the
    repair is found. That survivor is the joint the deleted parent represented.

    Example for ``LegD2_L`` (a leg helper): its parent ``足D.L`` was deleted, but ``足.L`` sat on
    exactly the same spot and became ``Left leg`` - so the helper is re-attached to ``Left leg``
    instead of the ``Hips`` fallback.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE' or not snapshot:
        return 0

    set_active(armature)
    switch('EDIT')
    edit_bones = armature.data.edit_bones

    weights = {}
    for mesh in get_meshes_objects(armature_name=armature.name):
        for group_name in get_used_vertex_group_names(mesh):
            weights[group_name] = weights.get(group_name, 0) + 1

    # original name -> (parent name, rest head); and the reverse lookup by rest position, because
    # a bone that was renamed can only be recognised by where it sits
    by_position = [(info[1], name) for name, info in snapshot.items()]

    def original_of(bone):
        name = _safe_bone_name(bone)
        if name is not None and name in snapshot and (snapshot[name][1] - bone.head).length <= 1e-5:
            return name
        for head, original_name in by_position:
            if (bone.head - head).length <= 1e-5:
                return original_name
        return None

    def successor_of(original_name, exclude):
        """Bone that took over the role of *original_name* (it sits on the same rest position)."""
        info = snapshot.get(original_name)
        if info is None:
            return None
        joint = info[1]
        found = []
        for bone in edit_bones:
            name = _safe_bone_name(bone)
            if name is None or name in exclude or name in orphans:
                continue
            if (bone.head - joint).length > 1e-5:
                continue
            found.append((weights.get(name, 0), name))
        if not found:
            return None
        found.sort(key=lambda item: (-item[0], item[1]))
        return found[0][1]

    orphans = set()
    assignments = {}
    standard_bones = set(Bones.dont_delete_these_bones)
    for bone in list(edit_bones):
        name = _safe_bone_name(bone)
        if name is None or name in standard_bones:
            # The standard chain (Hips/Spine/Chest/arms/legs/fingers) is parented by
            # repair_standard_hierarchy() and must not be second-guessed here.
            continue
        original_name = original_of(bone)
        if original_name is None:
            continue
        original_parent = snapshot[original_name][0]
        if original_parent is None:
            continue

        # walk up the *original* hierarchy until a bone that survived the repair shows up
        ancestor = original_parent
        for _ in range(8):
            if ancestor is None:
                break
            successor = successor_of(ancestor, exclude=(name,))
            if successor and successor != name:
                current_parent = _safe_bone_name(bone.parent) if bone.parent else None
                if current_parent != successor:
                    assignments[name] = successor
                break
            ancestor = snapshot.get(ancestor, (None, None))[0]

    # bones that adopt a new parent must not adopt one that is orphaned as well (keeps siblings from
    # reparenting each other) and may never become their own descendant
    for name, target_name in assignments.items():
        bone = edit_bones.get(name)
        target = edit_bones.get(target_name)
        if bone is None or target is None or target == bone:
            continue
        descendants = set()
        stack = list(bone.children)
        while stack:
            child = stack.pop()
            child_name = _safe_bone_name(child)
            if child_name is None or child_name in descendants:
                continue
            descendants.add(child_name)
            stack.extend(child.children)
        if target_name in descendants:
            continue
        if target in descendants:
            continue
        ancestor = target
        cycle = False
        while ancestor is not None:
            if ancestor == bone:
                cycle = True
                break
            ancestor = ancestor.parent
        if cycle:
            continue
        bone.parent = target
        orphans.add(name)

    switch('OBJECT')
    if orphans:
        print('Re-attached %d bone(s) to the joint their deleted helper parent stood for.' % len(orphans))
    return len(orphans)


def _position_is_taken(edit_bones, position, tolerance=1e-5):
    for bone in edit_bones:
        if (bone.head - position).length <= tolerance:
            return True
    return False


def find_bone_at_position(armature=None, position=None, tolerance=1e-5):
    """Name of the bone that currently sits on *position* (bones never move during a repair, so
    this follows a bone that was renamed)."""
    if not armature or position is None:
        return None
    bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    best, best_distance = None, None
    for bone in bones:
        name = _safe_bone_name(bone)
        if name is None:
            continue
        distance = (bone.head - position).length
        if best_distance is None or distance < best_distance:
            best, best_distance = name, distance
    if best_distance is not None and best_distance <= tolerance:
        return best
    return None


# image name -> does its alpha carry transparency (textures are read once, not once per material)
_ALPHA_TRANSPARENCY_CACHE = {}


def image_alpha_needs_transparency(image, cutout_ratio=0.01, opaque_floor=0.9):
    """True only when the texture really carries transparency.

    Imported materials use the alpha channel for two very different things:

    * transparency - hair cards, lashes, cloth, stockings: the channel has real holes (a noticeable
      share of pixels below 0.5) or clearly transparent areas (anything below 0.9);
    * a gloss / specular / ambient occlusion mask - a smooth channel that only *dips* a little
      (measured on real rips: holes 0.0%, minimum 0.996, std 0.001). Feeding that into alpha makes
      the part look washed out and "shiny through" instead of glossy.

    Only the first case may drive alpha; the second is a mask and stays unconnected. The answer is
    cached per image, because a repair reads every texture and 2k buffers are expensive.
    """
    if image is None or image.size[0] == 0 or image.size[1] == 0:
        return False
    key = image.name
    if key in _ALPHA_TRANSPARENCY_CACHE:
        return _ALPHA_TRANSPARENCY_CACHE[key]
    result = False
    try:
        import numpy
        buffer = numpy.empty(len(image.pixels), dtype=numpy.float32)
        image.pixels.foreach_get(buffer)
        alpha = buffer[3::4]
        if alpha.size:
            holes = float((alpha < 0.5).mean())
            result = holes >= cutout_ratio or float(alpha.min()) < opaque_floor
    except (ImportError, RuntimeError, ValueError, AttributeError):
        result = True
    _ALPHA_TRANSPARENCY_CACHE[key] = result
    return result


def image_alpha_is_opaque(image, cutout_ratio=0.01):
    """Kept for the callers that only need "is there a cutout at all"."""
    return not image_alpha_needs_transparency(image, cutout_ratio=cutout_ratio)


def alpha_source_of(material):
    """The texture node that drives the material's alpha, if any (Principled or MMD setup)."""
    if material is None or not material.use_nodes or material.node_tree is None:
        return None
    for node in material.node_tree.nodes:
        if node.type != 'BSDF_PRINCIPLED':
            continue
        socket = node.inputs.get('Alpha')
        if socket is not None and socket.is_linked:
            source = socket.links[0].from_node
            if source.type == 'TEX_IMAGE':
                return source
    # MMD materials drive their transparency with the material alpha / base texture
    for node in material.node_tree.nodes:
        if node.type == 'TEX_IMAGE' and node.image is not None:
            if node.name in ('mmd_base_tex',) or (node.label or '') == 'MainTexture':
                return node
    return None


def fix_fbx_material_transparency(mesh):
    """Make game-rip materials opaque again.

    FBX rips (ZZZ, Genshin, ...) import with dithered/hashed transparency and the diffuse texture's
    alpha channel plugged into the Principled alpha - even when that alpha carries no cutout at all.
    The whole model then renders washed out / semi transparent. Only materials whose alpha really is
    a cutout mask are left alone, everything else gets an opaque alpha again.
    """
    changed = 0
    for slot in mesh.material_slots:
        material = slot.material
        if material is None or not material.use_nodes:
            continue
        if is_mmd_material(material):
            continue
        bsdf = next((n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is None:
            continue
        socket = bsdf.inputs.get('Alpha')
        if socket is None:
            continue
        if socket.is_linked:
            link = socket.links[0]
            source = link.from_node
            if source.type != 'TEX_IMAGE' or image_alpha_needs_transparency(getattr(source, 'image', None)):
                continue  # a real cutout (hair, eyelashes, ...) - keep it
            material.node_tree.links.remove(link)
            changed += 1
        if abs(float(socket.default_value) - 1.0) > 1e-4:
            socket.default_value = 1.0
            changed += 1
        # Blender 4.2+ replaced 'blend_method' with 'surface_render_method'; the legacy property is
        # a no-op in 5.x, so only the new one is written (and only when it exists)
        if hasattr(material, 'surface_render_method'):
            try:
                material.surface_render_method = 'DITHERED'
            except (TypeError, AttributeError):
                pass
    return changed


def fix_world_aligned_bone_orientation(armature):
    """Point bones along the skeleton on rigs that imported world aligned.

    FBX/XPS/game rips come in with the bone matrices taken from the file's world matrix, so bones
    point along an axis that has nothing to do with the limb they belong to (the whole model then
    animates sideways). Two rules are applied **per bone**, so a rig only needs *some* bad bones to
    be repaired - it does not have to be aligned as a whole:

    * a bone with exactly one child points at that child;
    * an end bone (accessory, shoe lace, helper) with no child takes over its parent's direction,
      which is the direction the chain continues in.

    Both only fire when the bone deviates by more than 60 degrees, so a healthy rig is untouched.
    """
    if not armature or armature.type != 'ARMATURE':
        return 0

    previous_mode = armature.mode
    switch('EDIT')
    edit_bones = armature.data.edit_bones

    # Does this rig even need it? A world aligned import (FBX/XPS/ripped game models) has its
    # *chain* bones pointing somewhere else than at their child. A healthy rig - MMD, VRoid, VRChat -
    # always points a chain bone at its child, so those models are left completely alone.
    considered = 0
    mismatched = 0
    for bone in edit_bones:
        if len(bone.children) != 1:
            continue
        direction = bone.tail - bone.head
        to_child = bone.children[0].head - bone.head
        if direction.length < 1e-6 or to_child.length < 1e-6:
            continue
        considered += 1
        if direction.normalized().dot(to_child.normalized()) < 0.5:
            mismatched += 1
    if considered < 4 or mismatched < considered * 0.5:
        if previous_mode != 'EDIT':
            switch(previous_mode)
        return 0

    fixed = 0
    for bone in edit_bones:
        direction = bone.tail - bone.head
        if direction.length < 1e-6:
            continue

        target = None
        if len(bone.children) == 1:
            target = bone.children[0].head - bone.head
        elif len(bone.children) == 0 and bone.parent is not None:
            parent_direction = bone.parent.tail - bone.parent.head
            if parent_direction.length > 1e-6:
                target = parent_direction
        if target is None or target.length < 1e-6:
            continue
        if direction.normalized().dot(target.normalized()) >= 0.5:
            continue
        bone.tail = bone.head + target.normalized() * direction.length
        fixed += 1
    if previous_mode != 'EDIT':
        switch(previous_mode)
    if fixed:
        print('Re-oriented %d bone(s) along the skeleton.' % fixed)
    return fixed


def normalize_standard_bone_suffixes(armature=None):
    """Give bones like ``Head 1`` / ``Head_1`` / ``Head.001`` their standard name.

    Plenty of rigs (VRoid exports for example) carry a stray number on a standard bone. The repair
    then neither renames nor reparents it, and the model ends up without a ``Head`` bone at all -
    which breaks the standard hierarchy, the eye/viseme tools and the VRChat upload. Only standard
    names that are still free are taken.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    set_active(armature)
    switch('EDIT')
    edit_bones = armature.data.edit_bones
    standard = set(Bones.dont_delete_these_bones)
    existing = set(name for name in (_safe_bone_name(bone) for bone in edit_bones) if name)
    renamed = 0
    for bone in list(edit_bones):
        name = _safe_bone_name(bone)
        if name is None:
            continue
        base = re.sub(r'[\s_.]?\d+$', '', name)
        if base == name or base not in standard or base in existing:
            continue
        rename_bone_preserve_weights(bone, base, armature=armature)
        existing.add(base)
        renamed += 1
    if renamed:
        print('Renamed %d standard bone(s) that carried a stray number.' % renamed)
    return renamed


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


def rescue_limb_chain_names(armature=None):
    """Give the missing elbow/knee/arm/leg bones their standard name by walking the chain.

    Rigs that stack several bones on the same joint (the limb bone plus twist, fix and dummy
    helpers - very common in game rips) can end up with the standard names spread over helpers, or
    with no "Left elbow" / "Left leg" at all. Starting from the wrist and the ankle (which are
    almost always named correctly) and walking up gives exactly the forearm and upper limb bones;
    helper bones are stepped over.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    set_active(armature)
    switch('EDIT')
    edit_bones = armature.data.edit_bones
    renamed = 0

    for start_name, targets in LIMB_CHAINS:
        start = edit_bones.get(start_name)
        if start is None:
            continue
        current = start.parent
        for target in targets:
            existing = edit_bones.get(target)
            if existing is not None:
                # already named correctly - carry on from there
                current = existing.parent
                continue
            while current is not None and HELPER_BONE_PATTERN.search(_safe_bone_name(current) or ''):
                current = current.parent
            if current is None:
                break
            bone_name = _safe_bone_name(current)
            if bone_name is None:
                current = current.parent
                continue
            rename_bone_preserve_weights(current, target, armature=armature)
            renamed += 1
            renamed_bone = edit_bones.get(target)
            current = renamed_bone.parent if renamed_bone is not None else None

    if renamed:
        print('Named %d missing limb bone(s) from the chain (elbow/knee/arm/leg).' % renamed)
    return renamed


def attach_aux_bones_to_nearest_joint(armature=None, tolerance=0.03):
    """Hang an auxiliary bone that sits *on* a standard joint off that joint.

    MMD keeps a whole second "D" skeleton next to the real one, and the deform helper at the ankle
    is a child of the helper at the knee - 40 cm away. That is how the source file is built, but the
    helper ends up looking (and behaving) detached from the foot it belongs to. Every helper bone
    that sits within *tolerance* of a standard joint, and closer to it than to its current parent,
    is attached to that joint instead.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    set_active(armature)
    switch('EDIT')
    edit_bones = armature.data.edit_bones
    standard = [name for name in Bones.dont_delete_these_bones if name in edit_bones]

    moved = 0
    for bone in list(edit_bones):
        name = _safe_bone_name(bone)
        if name is None or name in standard:
            continue
        if not HELPER_BONE_PATTERN.search(name) and not re.search(
                r'(aux|shoe|toe|ankle|wrist|assist|補助|dummy|d_|_d$)', name, re.IGNORECASE):
            continue
        closest, closest_distance = None, None
        for joint_name in standard:
            distance = (edit_bones[joint_name].head - bone.head).length
            if closest_distance is None or distance < closest_distance:
                closest, closest_distance = joint_name, distance
        if closest is None:
            continue
        if bone.parent is not None and _safe_bone_name(bone.parent) == closest:
            continue
        # the joint has to be *clearly* closer than the current parent (the MMD ankle helper hangs
        # 40 cm away from the knee it is parented to, but only 5 cm from the ankle it belongs to)
        limit = tolerance
        if bone.parent is not None:
            limit = max(tolerance, (bone.parent.head - bone.head).length / 3.0)
        if closest_distance > limit:
            continue
        target = edit_bones[closest]
        # never create a cycle
        walker = target
        cycle = False
        while walker is not None:
            if walker == bone:
                cycle = True
                break
            walker = walker.parent
        if cycle:
            continue
        bone.parent = target
        moved += 1
    switch('OBJECT')
    if moved:
        print('Attached %d helper bone(s) to the joint they sit on.' % moved)
    return moved


def attach_preserved_ik_helpers(armature=None):
    """Attach joint-local helpers to the bones moved by the original IK rig.

    The control rig itself is left intact. Only a helper clearly sitting on an
    IK-driven joint, far closer to that joint than to its current parent, is
    reparented. Its rest head and tail stay in armature space, so descendants
    such as shoelaces follow the joint without moving in the rest pose.
    """
    if armature is None:
        armature = get_armature()
    if armature is None or armature.type != 'ARMATURE':
        return 0
    # Reparenting a helper while a user pose is active changes its evaluated
    # transform. Keep that pose intact and defer the optional helper retarget.
    if any(abs(pose_bone.matrix_basis[i][j] - (1.0 if i == j else 0.0)) > 1e-5
           for pose_bone in armature.pose.bones for i in range(4) for j in range(4)):
        return 0
    driven = set()
    controls = set()
    constrained = set()
    for pose_bone in armature.pose.bones:
        for constraint in pose_bone.constraints:
            constrained.add(pose_bone.name)
            if constraint.type == 'IK' and constraint.target == armature:
                driven.add(pose_bone.name)
                if constraint.subtarget:
                    controls.add(constraint.subtarget)
                if constraint.pole_subtarget:
                    controls.add(constraint.pole_subtarget)
    if not driven:
        return 0

    previous_mode = armature.mode
    set_active(armature)
    switch('EDIT')
    bones = armature.data.edit_bones
    joints = [bones[name] for name in driven if name in bones]
    if not joints:
        if previous_mode != 'EDIT':
            switch(previous_mode)
        return 0
    height = max(b.head.z for b in bones) - min(b.head.z for b in bones)
    tolerance = max(0.03, height * 0.03)
    moved = 0
    for bone in list(bones):
        name = _safe_bone_name(bone)
        if not name or name in controls or name in driven or name in constrained:
            continue
        # Moving an ancestor of a controller would silently change the control
        # hierarchy even if the helper itself has no constraint.
        stack = list(bone.children)
        protected_descendant = False
        while stack:
            child = stack.pop()
            if child.name in controls or child.name in driven or child.name in constrained:
                protected_descendant = True
                break
            stack.extend(child.children)
        if protected_descendant:
            continue
        if name.lower().startswith(('_dummy_', '_shadow_')):
            continue
        if not re.search(r'(aux|helper|skn_|ctr_|D[._]|_D$)', name, re.IGNORECASE):
            continue
        candidates = sorted((((joint.head - bone.head).length, joint) for joint in joints),
                            key=lambda item: item[0])
        distance, target = candidates[0]
        if len(candidates) > 1 and candidates[1][0] <= max(distance * 1.25, distance + 1e-4):
            continue  # equally close left/right joints: no reliable choice
        if distance > tolerance or bone.parent == target:
            continue
        parent_distance = ((bone.parent.head - bone.head).length
                           if bone.parent else float('inf'))
        if parent_distance < max(tolerance, distance * 3.0):
            continue
        ancestor = target
        while ancestor and ancestor != bone:
            ancestor = ancestor.parent
        if ancestor == bone:
            continue
        bone.use_connect = False
        bone.parent = target
        moved += 1
    if previous_mode != 'EDIT':
        switch(previous_mode)
    if moved:
        print('IK/FK-safe repair attached %d auxiliary bone(s) to driven joints.' % moved)
    return moved


def weight_statistics(armature=None):
    """Per bone: weighted vertex centre and principal axis, taken from the skinning weights.

    The centre alone is a poor direction for elongated helpers (a shoe or wing bone would point
    backwards, because most of its vertices sit behind the head). The principal axis of the same
    weighted vertices is the direction the part actually runs in - that is what a bone has to
    follow. Returns ``{bone_name: (centre, axis, total_weight)}``.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return {}

    sums = {}
    for mesh in get_meshes_objects(armature_name=armature.name):
        if mesh.type != 'MESH' or mesh.name not in bpy.context.view_layer.objects:
            continue
        matrix = mesh.matrix_world
        group_names = dict((vg.index, vg.name) for vg in mesh.vertex_groups)
        for vertex in mesh.data.vertices:
            position = matrix @ vertex.co
            for group in vertex.groups:
                weight = group.weight
                if weight <= 0.001:
                    continue
                name = group_names.get(group.group)
                if name is None:
                    continue
                entry = sums.get(name)
                if entry is None:
                    entry = sums[name] = [0.0, [0.0, 0.0, 0.0],
                                          [[0.0] * 3 for _ in range(3)]]
                entry[0] += weight
                for i in range(3):
                    entry[1][i] += position[i] * weight
                    for j in range(3):
                        entry[2][i][j] += position[i] * position[j] * weight

    statistics = {}
    for name, (total, mean_sum, second) in sums.items():
        if total <= 0:
            continue
        centre = Vector((mean_sum[0] / total, mean_sum[1] / total, mean_sum[2] / total))
        covariance = [[second[i][j] / total - centre[i] * centre[j] for j in range(3)]
                      for i in range(3)]
        axis = _dominant_axis(covariance)
        statistics[name] = (centre, axis, total)
    return statistics


def _dominant_axis(covariance):
    """Dominant eigenvector of a symmetric 3x3 matrix (power iteration - no numpy needed)."""
    vector = Vector((1.0, 1.0, 1.0))
    for _ in range(24):
        product = Vector((
            covariance[0][0] * vector.x + covariance[0][1] * vector.y + covariance[0][2] * vector.z,
            covariance[1][0] * vector.x + covariance[1][1] * vector.y + covariance[1][2] * vector.z,
            covariance[2][0] * vector.x + covariance[2][1] * vector.y + covariance[2][2] * vector.z))
        if product.length < 1e-12:
            return None
        vector = product / product.length
    return vector


def weight_directions(armature=None):
    """Weighted vertex centre per bone (kept for callers that only need the centre)."""
    return dict((name, entry[0]) for name, entry in weight_statistics(armature).items())


def fix_aux_bone_orientation_by_weights(armature=None):
    """Point helper / end bones along the mesh they deform.

    Ripped models (and MMD helper chains) keep whatever direction the source file had, so shoe,
    wing, hair, calf and skirt helpers stick out sideways. Their vertex group says which part they
    move, and the *principal axis* of those vertices is the direction that part runs in - so the
    bone is aimed along it (sign taken from the parent chain, length unchanged). Only bones that
    look like helpers are touched; the real chain keeps pointing at its children.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    statistics = weight_statistics(armature)
    if not statistics:
        return 0

    # Vertex positions and PCA axes are in world space; EditBone coordinates are
    # in armature space. Applying a world axis directly rotates helpers incorrectly
    # whenever the armature object has a non-identity transform.
    world_to_armature = armature.matrix_world.inverted_safe()
    direction_to_armature = world_to_armature.to_3x3()

    previous_mode = armature.mode
    switch('EDIT')
    edit_bones = armature.data.edit_bones
    fixed = 0
    for bone in edit_bones:
        name = _safe_bone_name(bone)
        if name is None or bone.children:
            continue  # a bone with a child already knows where to point
        entry = statistics.get(name)
        if entry is None:
            continue
        centre, axis, _ = entry
        if axis is None:
            continue
        centre = world_to_armature @ centre
        axis = direction_to_armature @ axis
        if axis.length < 1e-6:
            continue
        if not HELPER_BONE_PATTERN.search(name) and not re.search(
                r'(aux|shake|adv|skirt|boot|shoe|wing|hair|tail|cloth|裙|髪|翼|補助)', name, re.IGNORECASE):
            continue  # only helper bones - never the real chain
        direction = bone.tail - bone.head
        if direction.length < 1e-6:
            continue
        target = axis.copy()
        # the axis has no sign of its own: take the one that continues the parent chain, falling
        # back to "towards the vertices it deforms"
        reference = None
        if bone.parent is not None:
            reference = bone.parent.tail - bone.parent.head
        if reference is None or reference.length < 1e-6:
            reference = centre - bone.head
        if reference.length > 1e-6 and target.dot(reference) < 0:
            target = -target
        if direction.normalized().dot(target.normalized()) >= 0.85:
            continue
        bone.tail = bone.head + target.normalized() * direction.length
        fixed += 1
    if previous_mode != 'EDIT':
        switch(previous_mode)
    if fixed:
        print('Aimed %d helper bone(s) along the mesh they deform.' % fixed)
    return fixed


def _bone_descendant_count(bone):
    return sum(1 + _bone_descendant_count(child) for child in bone.children)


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


def biped_bone_name(name):
    """Standard CATS name for a 3ds Max Biped bone name, or None when it is not a Biped bone."""
    if not name:
        return None
    match = BIPED_RE.match(name.strip())
    if match is None:
        return None

    rest = match.group(1).strip().replace('_', ' ').strip()
    if not rest:
        return None

    words = rest.split()
    side = None
    if words and words[0].lower() in BIPED_SIDES:
        side = BIPED_SIDES[words.pop(0).lower()]
    keyword = ''.join(words).lower()
    if not keyword:
        return None

    finger_match = re.match(r'^finger(\d)(\d*)$', keyword)
    if finger_match is not None:
        finger = BIPED_FINGERS.get('finger' + finger_match.group(1))
        if finger is None or side is None:
            return None
        segment = len(finger_match.group(2))
        if finger == 'Thumb':
            return 'Thumb%d_%s' % (segment, 'L' if side == 'Left' else 'R')
        return '%s%d_%s' % (finger, segment + 1, 'L' if side == 'Left' else 'R')

    target = BIPED_KEYWORDS.get(keyword)
    if target is None:
        return None
    if target in ('Hips', 'Spine', 'Chest', 'Upper Chest', 'Neck', 'Head'):
        return target
    if side is None:
        return None
    return '%s %s' % (side, target)


def rename_biped_bones(armature=None):
    """Give 3ds Max Biped bones their standard names so the rest of the repair applies to them."""
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    set_active(armature)
    switch('EDIT')
    renamed = 0
    for edit_bone in list(armature.data.edit_bones):
        name = _safe_bone_name(edit_bone)
        standard = biped_bone_name(name)
        if not standard or standard == name:
            continue
        if standard in armature.data.edit_bones:
            continue  # never steal a name that another bone already uses
        rename_bone_preserve_weights(edit_bone, standard, armature=armature)
        renamed += 1
    if renamed:
        print('Renamed %d Biped bone(s) to standard names.' % renamed)
    return renamed


def attach_orphan_bones_to_hips(armature=None):
    """Make sure the armature has exactly one root bone.

    Bones that ended up without a parent (typically protected IK/FK helper bones such as the
    MMD ``ParentNode`` cluster) are attached to ``Hips``. Reparenting does not move a bone
    because ``EditBone.head/tail`` live in armature space, so the rest pose and all
    constraints keep working - but the whole rig now follows a single root.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    pre_mode = armature.mode
    set_active(armature)
    switch('EDIT')

    edit_bones = armature.data.edit_bones
    hips = edit_bones.get('Hips')
    if not hips:
        # Not every rig has a Hips bone (a few VRM/FBX rigs use their own root bone). Such a model
        # would keep two or more roots, so promote the root with the biggest skeleton under it.
        roots = [bone for bone in edit_bones if bone.parent is None]
        if len(roots) < 2:
            if pre_mode != 'EDIT':
                switch(pre_mode)
            return 0
        hips = max(roots, key=_bone_descendant_count)

    hips.parent = None
    moved = 0
    for bone in edit_bones:
        if bone == hips or bone.parent is not None:
            continue
        # hips itself has no parent, so this can never create a cycle
        bone.parent = hips
        moved += 1

    if pre_mode != 'EDIT':
        switch(pre_mode)

    if moved:
        # the root bone name can be undecodable on MMD models, so never let the log break the fix
        name = _safe_bone_name(hips) or '<root>'
        print('Attached %d orphan bone(s) to %s to keep a single armature root.' % (moved, name))
    return moved


def restore_bone_parenting(armature=None, parent_snapshot=None):
    if not parent_snapshot:
        return 0
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    pre_mode = armature.mode
    set_active(armature)
    switch('EDIT')

    edit_bones = armature.data.edit_bones
    restored = 0
    for bone_name, parent_name in parent_snapshot.items():
        bone = edit_bones.get(bone_name)
        if not bone:
            continue

        parent = edit_bones.get(parent_name) if parent_name else None
        if parent_name and not parent:
            continue

        ancestor = parent
        cycle = False
        while ancestor:
            if ancestor == bone:
                cycle = True
                break
            ancestor = ancestor.parent
        if cycle:
            continue

        if bone.parent != parent:
            bone.parent = parent
            restored += 1

    if pre_mode != 'EDIT':
        switch(pre_mode)
    return restored


def apply_transforms(armature_name=None):
    if not armature_name:
        armature_name = bpy.context.scene.armature
    armature = get_armature(armature_name=armature_name)

    # Apply transforms on armature
    unselect_all()
    set_active(armature)
    switch('OBJECT')
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

    # Apply transforms of meshes
    for mesh in get_meshes_objects(armature_name=armature_name):
        unselect_all()
        set_active(mesh)
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)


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


def clean_shapekeys(mesh):
    # Remove empty shapekeys
    if has_shapekeys(mesh):
        for kb in mesh.data.shape_keys.key_blocks:
            if can_remove_shapekey(kb):
                mesh.shape_key_remove(kb)
        if len(mesh.data.shape_keys.key_blocks) == 1:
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


def save_shapekey_order(mesh_name):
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
    if custom_data.get('shape_key_order'):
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
            for _ in range(current_index - target_index):
                bpy.ops.object.shape_key_move(type='UP')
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
                    bpy.ops.object.shape_key_move(type='BOTTOM')
                    break

                position_correct = False
                if 0 <= index_diff <= (new_index - 1):
                    while position_correct is False:
                        if mesh.active_shape_key_index != new_index:
                            bpy.ops.object.shape_key_move(type='UP')
                        else:
                            position_correct = True
                else:
                    if mesh.active_shape_key_index > new_index:
                        bpy.ops.object.shape_key_move(type='TOP')

                    position_correct = False
                    while position_correct is False:
                        if mesh.active_shape_key_index != new_index:
                            bpy.ops.object.shape_key_move(type='DOWN')
                        else:
                            position_correct = True

                i += 1
                break

        current_step += 1
        wm.progress_update(current_step)
    mesh.active_shape_key_index = 0

    wm.progress_end()


def isEmptyGroup(group_name):
    mesh = get_objects().get('Body')
    if mesh is None:
        return True
    vgroup = mesh.vertex_groups.get(group_name)
    if vgroup is None:
        return True

    for vert in mesh.data.vertices:
        for group in vert.groups:
            if group.group == vgroup.index:
                if group.weight > 0:
                    return False

    return True


def removeEmptyGroups(obj, thres=0):
    z = []
    for v in obj.data.vertices:
        for g in v.groups:
            if g.weight > thres:
                if g not in z:
                    z.append(obj.vertex_groups[g.group])
    for r in obj.vertex_groups:
        if r not in z:
            obj.vertex_groups.remove(r)


def removeZeroVerts(obj, thres=0):
    for v in obj.data.vertices:
        z = []
        for g in v.groups:
            if not g.weight > thres:
                z.append(g)
        for r in z:
            obj.vertex_groups[g.group].remove([v.index])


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


def delete_bone_constraints(
        armature_name=None,
        protect_ik_fk=False,
        preserve_ik=True,
        preserve_fk=True,
        preserve_constraints=True):
    if not armature_name:
        armature_name = bpy.context.scene.armature

    armature = get_armature(armature_name=armature_name)
    switch('POSE')

    protected_names = get_ik_fk_control_bone_names(
        armature,
        preserve_ik=preserve_ik,
        preserve_fk=preserve_fk,
        preserve_constraints=preserve_constraints
    ) if protect_ik_fk else set()
    for bone in armature.pose.bones:
        if len(bone.constraints) > 0:
            for constraint in list(bone.constraints):
                if protect_ik_fk and _pose_constraint_is_ik_fk_related(
                        bone,
                        constraint,
                        armature,
                        protected_names,
                        preserve_ik=preserve_ik,
                        preserve_fk=preserve_fk,
                        preserve_constraints=preserve_constraints):
                    continue
                bone.constraints.remove(constraint)

    switch('EDIT')


def delete_zero_weight(armature_name=None, ignore='', preserve_ik=True, preserve_fk=True, preserve_constraints=True):
    if not armature_name:
        armature_name = bpy.context.scene.armature

    armature = get_armature(armature_name=armature_name)
    switch('EDIT')

    protected_bone_names = get_ik_fk_control_bone_names(
        armature,
        preserve_ik=preserve_ik,
        preserve_fk=preserve_fk,
        preserve_constraints=preserve_constraints
    )
    bone_names_to_work_on = set([bone.name for bone in armature.data.edit_bones])

    bone_name_to_edit_bone = dict()
    for edit_bone in armature.data.edit_bones:
        bone_name_to_edit_bone[edit_bone.name] = edit_bone

    vertex_group_names_used = set()
    vertex_group_name_to_objects_having_same_named_vertex_group = dict()
    for objects in get_meshes_objects(armature_name=armature_name):
        vertex_group_id_to_vertex_group_name = dict()
        for vertex_group in objects.vertex_groups:
            vertex_group_id_to_vertex_group_name[vertex_group.index] = vertex_group.name
            if vertex_group.name not in vertex_group_name_to_objects_having_same_named_vertex_group:
                vertex_group_name_to_objects_having_same_named_vertex_group[vertex_group.name] = set()
            vertex_group_name_to_objects_having_same_named_vertex_group[vertex_group.name].add(objects)
        for vertex in objects.data.vertices:
            for group in vertex.groups:
                if group.weight > 0:
                    vertex_group_names_used.add(vertex_group_id_to_vertex_group_name.get(group.group))

    not_used_bone_names = bone_names_to_work_on - vertex_group_names_used

    count = 0
    for bone_name in not_used_bone_names:
        if bone_name in protected_bone_names or is_ik_fk_control_bone_name(bone_name, preserve_ik, preserve_fk, preserve_fk):
            continue
        if not bpy.context.scene.keep_end_bones or not is_end_bone(bone_name, armature_name):
            if bone_name not in Bones.dont_delete_these_bones and 'Root_' not in bone_name and bone_name != ignore:
                armature.data.edit_bones.remove(bone_name_to_edit_bone[bone_name])  # delete bone
                count += 1
                if bone_name in vertex_group_name_to_objects_having_same_named_vertex_group:
                    for objects in vertex_group_name_to_objects_having_same_named_vertex_group[bone_name]:  # delete vertex groups
                        vertex_group = objects.vertex_groups.get(bone_name)
                        if vertex_group is not None:
                            objects.vertex_groups.remove(vertex_group)

    return count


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


def is_end_bone(name, armature_name):
    armature = get_armature(armature_name=armature_name)
    end_bone = armature.data.edit_bones.get(name)
    if end_bone and end_bone.parent and len(end_bone.parent.children) == 1:
        return True
    return False


def correct_bone_positions(armature_name=None):
    if not armature_name:
        armature_name = bpy.context.scene.armature
    armature = get_armature(armature_name=armature_name)

    upper_chest = armature.data.edit_bones.get('Upper Chest') or armature.data.edit_bones.get('UpperChest')
    chest = armature.data.edit_bones.get('Chest')
    neck = armature.data.edit_bones.get('Neck')
    head = armature.data.edit_bones.get('Head')

    # The spine has to point at the chest. FBX/XPS rigs import with every bone aligned to the world
    # matrix (all bones point along -Y), and this function corrected chest, neck and the limbs but
    # never the spine - so a ripped model kept a horizontal spine bone.
    spine = armature.data.edit_bones.get('Spine')
    if spine is not None:
        target = None
        for candidate in (upper_chest, chest, neck):
            if candidate is not None:
                target = candidate.head
                break
        if target is not None and (target - spine.head).length > 1e-4:
            spine.tail = target

    if chest and neck:
        if upper_chest and bpy.context.scene.keep_upper_chest:
            chest.tail = upper_chest.head
            upper_chest.tail = neck.head
        else:
            chest.tail = neck.head
    if neck and head:
        neck.tail = head.head

    if 'Left shoulder' in armature.data.edit_bones:
        if 'Left arm' in armature.data.edit_bones:
            if 'Left elbow' in armature.data.edit_bones:
                if 'Left wrist' in armature.data.edit_bones:
                    shoulder = armature.data.edit_bones.get('Left shoulder')
                    arm = armature.data.edit_bones.get('Left arm')
                    elbow = armature.data.edit_bones.get('Left elbow')
                    wrist = armature.data.edit_bones.get('Left wrist')
                    shoulder.tail = arm.head
                    arm.tail = elbow.head
                    elbow.tail = wrist.head

    if 'Right shoulder' in armature.data.edit_bones:
        if 'Right arm' in armature.data.edit_bones:
            if 'Right elbow' in armature.data.edit_bones:
                if 'Right wrist' in armature.data.edit_bones:
                    shoulder = armature.data.edit_bones.get('Right shoulder')
                    arm = armature.data.edit_bones.get('Right arm')
                    elbow = armature.data.edit_bones.get('Right elbow')
                    wrist = armature.data.edit_bones.get('Right wrist')
                    shoulder.tail = arm.head
                    arm.tail = elbow.head
                    elbow.tail = wrist.head

    if 'Left leg' in armature.data.edit_bones:
        if 'Left knee' in armature.data.edit_bones:
            if 'Left ankle' in armature.data.edit_bones:
                leg = armature.data.edit_bones.get('Left leg')
                knee = armature.data.edit_bones.get('Left knee')
                ankle = armature.data.edit_bones.get('Left ankle')

                if 'Left leg 2' in armature.data.edit_bones:
                    leg = armature.data.edit_bones.get('Left leg 2')

                leg.tail = knee.head
                knee.tail = ankle.head
                toe = armature.data.edit_bones.get('Left toe')
                _point_foot_at_toe(ankle, toe)

    if 'Right leg' in armature.data.edit_bones:
        if 'Right knee' in armature.data.edit_bones:
            if 'Right ankle' in armature.data.edit_bones:
                leg = armature.data.edit_bones.get('Right leg')
                knee = armature.data.edit_bones.get('Right knee')
                ankle = armature.data.edit_bones.get('Right ankle')

                if 'Right leg 2' in armature.data.edit_bones:
                    leg = armature.data.edit_bones.get('Right leg 2')

                leg.tail = knee.head
                knee.tail = ankle.head
                toe = armature.data.edit_bones.get('Right toe')
                _point_foot_at_toe(ankle, toe)


def _point_foot_at_toe(ankle, toe):
    """Aim the foot bone at its toe - but only when the toe really sits in front of the ankle.

    Some rigs (3ds Max Biped rips for example) place the toe bone below the ankle, and pointing the
    foot there would turn a correct forward pointing foot into a downward pointing one. In that case
    the toe itself is aimed along the foot instead, so it does not stay stuck pointing upwards.
    """
    if ankle is None or toe is None:
        return
    direction = toe.head - ankle.head
    if direction.length <= 1e-4:
        return
    if direction.normalized().z < -0.5:
        foot = ankle.tail - ankle.head
        if foot.length > 1e-6 and toe.length > 1e-6:
            toe.tail = toe.head + foot.normalized() * toe.length
        return
    ankle.tail = toe.head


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


def get_bone_orientations(armature):
    x_cord = 0
    y_cord = 1
    z_cord = 2
    fbx = False
    # armature = get_armature()
    #
    # for index, bone in enumerate(armature.pose.bones):
    #     if 'Head' in bone.name:
    #     #if index == 5:
    #         bone_pos = bone.matrix
    #         print(bone_pos)
    #         world_pos = armature.matrix_world * bone.matrix
    #         print(world_pos)
    #         print(bone_pos[0][0], world_pos[0][0])
    #         if round(abs(bone_pos[0][0]), 4) != round(abs(world_pos[0][0]), 4):
    #             z_cord = 1
    #             y_cord = 2
    #             fbx = True
    #             break

    return x_cord, y_cord, z_cord, fbx


def clean_material_names(mesh):
    for j, mat in enumerate(mesh.material_slots):
        if mat.name.endswith('.001'):
            mesh.active_material_index = j
            mesh.active_material.name = mat.name[:-4]
        if mat.name.endswith(('. 001', ' .001')):
            mesh.active_material_index = j
            mesh.active_material.name = mat.name[:-5]


def mix_weights(mesh, vg_from, vg_to, mix_strength=1.0, mix_mode='ADD', delete_old_vg=True):
    mesh.active_shape_key_index = 0

    from_group = mesh.vertex_groups.get(vg_from)
    to_group = mesh.vertex_groups.get(vg_to)
    if not from_group or not to_group:
        return

    from_index = from_group.index
    to_index = to_group.index
    updates = []
    removals = []

    for vertex in mesh.data.vertices:
        from_weight = 0.0
        to_weight = 0.0
        has_from = False
        has_to = False

        for group in vertex.groups:
            if group.group == from_index:
                from_weight = group.weight
                has_from = True
            if group.group == to_index:
                to_weight = group.weight
                has_to = True

        if not has_from:
            continue

        if mix_mode == 'SUB':
            new_weight = max(0.0, to_weight - from_weight * mix_strength)
        else:
            new_weight = min(1.0, to_weight + from_weight * mix_strength)

        if new_weight > 0.0:
            updates.append((vertex.index, new_weight))
        elif has_to:
            removals.append(vertex.index)

    for vertex_index, weight in updates:
        to_group.add([vertex_index], weight, 'REPLACE')
    if removals:
        to_group.remove(removals)

    if delete_old_vg:
        mesh.vertex_groups.remove(from_group)
    mesh.active_shape_key_index = 0  # This line fixes a visual bug in 2.80 which causes random weights to be stuck after being merged


def rename_vertex_group_preserve_weights(mesh, old_name, new_name):
    if not mesh or old_name == new_name:
        return

    old_group = mesh.vertex_groups.get(old_name)
    if not old_group:
        return

    new_group = mesh.vertex_groups.get(new_name)
    if not new_group:
        old_group.name = new_name
        return

    if old_group.index == new_group.index:
        return

    for vertex in mesh.data.vertices:
        try:
            old_weight = old_group.weight(vertex.index)
        except RuntimeError:
            continue
        try:
            new_weight = new_group.weight(vertex.index)
        except RuntimeError:
            new_weight = 0.0
        new_group.add([vertex.index], min(old_weight + new_weight, 1.0), 'REPLACE')

    mesh.vertex_groups.remove(old_group)


def sync_vertex_groups_for_renamed_bone(old_name, new_name, armature=None):
    if not old_name or not new_name or old_name == new_name:
        return

    meshes = get_meshes_objects(armature_name=armature.name if armature else None, check=False)
    for mesh in meshes:
        rename_vertex_group_preserve_weights(mesh, old_name, new_name)


def rename_bone_preserve_weights(bone, new_name, armature=None):
    if not bone or not new_name:
        return

    old_name = bone.name
    if old_name == new_name:
        return

    sync_vertex_groups_for_renamed_bone(old_name, new_name, armature=armature)
    bone.name = new_name
    if bone.name != new_name:
        sync_vertex_groups_for_renamed_bone(new_name, bone.name, armature=armature)


def bone_inherits_scale(bone):
    """Return True when the bone inherits its parent's scale.

    Blender < 4.0 exposed ``Bone.use_inherit_scale`` (bool). Blender 4.0+ replaced it
    with ``Bone.inherit_scale`` (enum: FULL/FIX_SHEAR/ALIGNED/AVERAGE/NONE/NONE_LEGACY).
    """
    if bone is None:
        return False

    flag = getattr(bone, 'use_inherit_scale', None)
    if flag is not None:
        return bool(flag)

    mode = getattr(bone, 'inherit_scale', None)
    if mode is None:
        return False

    return mode not in ('NONE', 'NONE_LEGACY')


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


def fix_zero_length_bones(armature, x_cord, y_cord, z_cord):
    pre_mode = armature.mode
    set_active(armature)
    switch('EDIT')

    for bone in armature.data.edit_bones:
        if round(bone.head[x_cord], 4) == round(bone.tail[x_cord], 4) \
                and round(bone.head[y_cord], 4) == round(bone.tail[y_cord], 4) \
                and round(bone.head[z_cord], 4) == round(bone.tail[z_cord], 4):
            bone.tail[z_cord] += 0.1

    switch(pre_mode)


def fix_bone_orientations(armature, preserve_ik=True, preserve_fk=True, preserve_constraints=True):
    # Connect all bones with their children if they have exactly one
    protected_bone_names = get_ik_fk_control_bone_names(
        armature,
        preserve_ik=preserve_ik,
        preserve_fk=preserve_fk,
        preserve_constraints=preserve_constraints
    )
    for bone in armature.data.edit_bones:
        if bone.name in protected_bone_names or is_ik_fk_control_bone_name(bone.name, preserve_ik, preserve_fk, preserve_fk):
            continue
        if any(child.name in protected_bone_names or is_ik_fk_control_bone_name(child.name, preserve_ik, preserve_fk, preserve_fk) for child in bone.children):
            continue
        if len(bone.children) == 1 and bone.name not in ['LeftEye', 'RightEye', 'Head', 'Hips']:
            p1 = bone.head
            p2 = bone.children[0].head
            dist = ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2 + (p2[2] - p1[2]) ** 2) ** (1/2)

            # Only connect them if the other bone is a certain distance away, otherwise blender will delete them
            if dist > 0.005:
                bone.tail = bone.children[0].head
                if bone.parent and len(bone.parent.children) == 1:  # if the bone's parent bone only has one child, connect the bones (Don't connect them all because that would mess up hand/finger bones)
                    bone.use_connect = True


def update_material_list(self=None, context=None):
    try:
        if hasattr(bpy.context.scene, 'smc_ob_data') and bpy.context.scene.smc_ob_data:
            bpy.ops.smc.refresh_ob_data()
    except AttributeError:
        print('Material Combiner not found')


def unify_materials():
    textures = []  # TODO

    for ob in get_objects():
        if ob.type == "MESH":
            for mat_slot in ob.material_slots:
                if mat_slot.material:
                    mat_slot.material.blend_method = 'HASHED'
                    # mat_slot.material.blend_method = 'BLEND'  # Use this for transparent textures only
                    print('MAT: ', mat_slot.material.name)
                    if mat_slot.material.node_tree:
                        nodes = mat_slot.material.node_tree.nodes
                        image = None
                        for node in nodes:
                            # print(' ' + node.name + ', ' + node.type + ', ' + node.label)
                            if node.type == 'TEX_IMAGE' and 'toon' not in node.name and 'sphere' not in node.name:
                                image = node.image
                                # textures.append(node.image.name)
                            mat_slot.material.node_tree.nodes.remove(node)

                        # Create Image node
                        node_texture = nodes.new(type='ShaderNodeTexImage')
                        node_texture.location = 0, 0
                        node_texture.image = image
                        node_texture.label = 'Cats Texture'

                        # Create Principled BSDF node
                        node_prinipled = nodes.new(type='ShaderNodeBsdfPrincipled')
                        node_prinipled.location = 300, -220
                        node_prinipled.label = 'Cats Emission'
                        # Blender 4.0+: 'Specular' renamed to 'Specular IOR Level'
                        spec_input = node_prinipled.inputs.get('Specular IOR Level') or node_prinipled.inputs.get('Specular')
                        if spec_input:
                            spec_input.default_value = 0
                        node_prinipled.inputs['Roughness'].default_value = 0
                        # Blender 4.0+: 'Sheen Tint' changed from float to color
                        sheen_input = node_prinipled.inputs.get('Sheen Tint')
                        if sheen_input is not None:
                            try:
                                sheen_input.default_value = 0.0
                            except:
                                sheen_input.default_value = [0.0, 0.0, 0.0, 1.0]
                        # Blender 4.0+: 'Clearcoat Roughness' renamed to 'Coat Roughness'
                        coat_rough_input = node_prinipled.inputs.get('Coat Roughness') or node_prinipled.inputs.get('Clearcoat Roughness')
                        if coat_rough_input:
                            coat_rough_input.default_value = 0
                        node_prinipled.inputs['IOR'].default_value = 0

                        # Create Transparency BSDF node
                        node_transparent = nodes.new(type='ShaderNodeBsdfTransparent')
                        node_transparent.location = 325, -100
                        node_transparent.label = 'Cats Transparency'

                        # Create Mix Shader node
                        node_mix = nodes.new(type='ShaderNodeMixShader')
                        node_mix.location = 600, 0
                        node_mix.label = 'Cats Mix'

                        # Create Output node
                        node_output = nodes.new(type='ShaderNodeOutputMaterial')
                        node_output.location = 800, 0
                        node_output.label = 'Cats Output'

                        # Create 2nd Output node
                        node_output2 = nodes.new(type='ShaderNodeOutputMaterial')
                        node_output2.location = 800, -200
                        node_output2.label = 'Cats Export'

                        # Link nodes together
                        mat_slot.material.node_tree.links.new(node_texture.outputs['Color'], node_prinipled.inputs['Base Color'])
                        mat_slot.material.node_tree.links.new(node_texture.outputs['Alpha'], node_mix.inputs['Fac'])

                        mat_slot.material.node_tree.links.new(node_prinipled.outputs['BSDF'], node_mix.inputs[2])
                        mat_slot.material.node_tree.links.new(node_transparent.outputs['BSDF'], node_mix.inputs[1])

                        mat_slot.material.node_tree.links.new(node_mix.outputs['Shader'], node_output.inputs['Surface'])

                        mat_slot.material.node_tree.links.new(node_prinipled.outputs['BSDF'], node_output2.inputs['Surface'])

                    # break

    print(textures, len(textures))
    return {'FINISHED'}


def material_looks_broken(material):
    """True when the imported shader graph cannot render the material correctly.

    Importers (VRM/MToon, FBX, MMD, game rips) very often leave a Principled BSDF that was set up
    for a game engine instead of for Blender: shadeless values (Roughness 0, IOR 0, Specular 0),
    no shader at all, or a texture that is not connected to anything. Those materials render flat,
    washed out or black - rebuilding the graph from the textures fixes them.
    """
    if material is None or not material.use_nodes or material.node_tree is None:
        return False
    nodes = material.node_tree.nodes
    principled = [n for n in nodes if n.type == 'BSDF_PRINCIPLED']
    textures = [n for n in nodes if n.type == 'TEX_IMAGE' and n.image is not None]
    outputs = [n for n in nodes if n.type == 'OUTPUT_MATERIAL']
    if not outputs:
        return True
    surfaces = [link for output in outputs for link in output.inputs['Surface'].links]
    if not surfaces:
        return True
    if not textures:
        return False
    if not principled:
        return True
    bsdf = principled[0]
    inputs = bsdf.inputs
    if not inputs['Base Color'].is_linked:
        return True
    if 'IOR' in inputs and inputs['IOR'].default_value < 0.1:
        return True
    if inputs['Roughness'].default_value <= 0.0001 and not inputs['Roughness'].is_linked:
        return True
    if ('Specular IOR Level' in inputs and inputs['Specular IOR Level'].default_value <= 0.0001
            and not inputs['Specular IOR Level'].is_linked):
        return True
    # A fully metallic material with no metallic/roughness map is the classic game-rip import bug:
    # the model renders dark, shiny and "washed out" instead of showing its diffuse colour.
    if inputs['Metallic'].default_value >= 0.9 and not inputs['Metallic'].is_linked:
        return True
    return False


def is_mmd_material(material):
    """True for a material built by mmd_tools (it carries the MMD shader nodes)."""
    if material is None or not material.use_nodes or material.node_tree is None:
        return False
    for node in material.node_tree.nodes:
        node_name = (node.name or '').lower()
        if node_name in ('mmd_base_tex', 'mmd_toon_tex', 'mmd_sphere_tex', 'mmd_alpha_tex', 'mmd_shader'):
            return True
        if (node.label or '') in ('MainTexture', 'ToonTexture', 'SphereTexture'):
            return True
    return False


def separate_mmd_overlay_faces(mesh):
    """Split truly coincident PMX `+` layers and lift them off their base faces.

    PMX often stores its translucent decorative layer as a second polygon with
    the *same vertices* as the opaque polygon.  Eevee has no stable depth order
    for this arrangement.  Only full material pairs with identical face vertex
    sets are touched.  Blender's mesh split preserves UVs, weights and shape
    key layers; every shape key then receives the same small outward offset.
    """
    # Off by default: this changes the mesh (the Kipfel-style rig gained 70%% of its vertices
    # when it ran). Enabled with scene.repair_mmd_geometry_cleanup = True.
    if not bool(getattr(bpy.context.scene, "repair_mmd_geometry_cleanup", False)):
        return 0
    if mesh is None or mesh.type != 'MESH' or mesh.data is None:
        return 0
    data = mesh.data
    materials = data.materials
    if not any(is_mmd_material(mat) for mat in materials if mat):
        return 0

    faces_by_material = {}
    for poly in data.polygons:
        faces_by_material.setdefault(poly.material_index, []).append(poly)
    overlay_indices = set()
    for index, material in enumerate(materials):
        if material is None or not material.name.endswith('+'):
            continue
        base_index = materials.find(material.name[:-1])
        if base_index < 0 or not faces_by_material.get(index):
            continue
        base_faces = {tuple(sorted(poly.vertices)) for poly in faces_by_material.get(base_index, ())}
        if all(tuple(sorted(poly.vertices)) in base_faces for poly in faces_by_material[index]):
            overlay_indices.add(index)
    if not overlay_indices:
        return 0

    # Work on this object's own mesh if the data block is shared elsewhere.
    if data.users > 1:
        mesh.data = data.copy()
        data = mesh.data
    selected_faces = sum(len(faces_by_material[i]) for i in overlay_indices)
    set_active(mesh)
    if mesh.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    old_key_index = mesh.active_shape_key_index
    mesh.active_shape_key_index = 0
    for poly in data.polygons:
        poly.select = poly.material_index in overlay_indices
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.split()
    bpy.ops.object.mode_set(mode='OBJECT')

    # Re-read Blender collections after Edit Mode: the old polygon handles are invalid.
    overlay_vertices = {vertex for poly in data.polygons
                        if poly.material_index in overlay_indices for vertex in poly.vertices}
    dimension = max(max(corner[axis] for corner in mesh.bound_box)
                    - min(corner[axis] for corner in mesh.bound_box) for axis in range(3))
    gap = max(dimension * 0.00065, 0.00001)
    offsets = {index: data.vertices[index].normal.normalized() * gap for index in overlay_vertices}
    if data.shape_keys:
        # A PMX can have tens of thousands of overlay vertices and dozens of
        # shape keys. Per-coordinate RNA access here stalls Blender's UI for
        # seconds. Read/write each key in bulk and apply the same offset.
        import numpy as np
        indices = np.fromiter(offsets, dtype=np.intp, count=len(offsets))
        deltas = np.asarray([tuple(offset) for offset in offsets.values()], dtype=np.float32)
        coordinates = np.empty(len(data.vertices) * 3, dtype=np.float32)
        for key in data.shape_keys.key_blocks:
            key.data.foreach_get('co', coordinates)
            coordinates.reshape((-1, 3))[indices] += deltas
            key.data.foreach_set('co', coordinates)
    else:
        for index, offset in offsets.items():
            data.vertices[index].co += offset
    data.update()
    for poly in data.polygons:
        poly.select = False
    mesh.active_shape_key_index = old_key_index
    print('Separated %d coincident MMD overlay face(s) on %s.' % (selected_faces, mesh.name))
    return selected_faces


def mark_duplicate_shadow_surfaces(meshes):
    """Identify textureless FBX shadow meshes that exactly copy visible geometry."""
    # Off by default: this changes the mesh (the Kipfel-style rig gained 70%% of its vertices
    # when it ran). Enabled with scene.repair_mmd_geometry_cleanup = True.
    if not bool(getattr(bpy.context.scene, "repair_mmd_geometry_cleanup", False)):
        return 0
    meshes = [mesh for mesh in meshes if mesh and mesh.type == 'MESH']

    def face_keys(mesh):
        coordinates = [tuple(round(v, 4) for v in mesh.matrix_world @ vert.co)
                       for vert in mesh.data.vertices]
        return {tuple(sorted(coordinates[index] for index in poly.vertices))
                for poly in mesh.data.polygons}

    marked = 0
    for candidate in meshes:
        if candidate.get('cats_duplicate_shadow_surface') or not candidate.data.polygons:
            continue
        names = candidate.name + ' ' + ' '.join(
            material.name for material in candidate.data.materials if material)
        if 'hairshadow' not in names.casefold().replace('_', '').replace(' ', ''):
            continue
        if any(node.type == 'TEX_IMAGE' and node.image is not None
               for material in candidate.data.materials if material and material.use_nodes
               for node in material.node_tree.nodes):
            continue
        candidate_faces = face_keys(candidate)
        if not candidate_faces:
            continue
        for other in meshes:
            if other == candidate or other.get('cats_duplicate_shadow_surface'):
                continue
            if candidate_faces.issubset(face_keys(other)):
                candidate['cats_duplicate_shadow_surface'] = True
                marked += 1
                print('Marked textureless duplicate shadow mesh: %s' % candidate.name)
                break
    return marked


def remove_marked_duplicate_shadows():
    """Drop redundant shadow geometry from the repaired scene and FBX export."""
    # Off by default: this changes the mesh (the Kipfel-style rig gained 70%% of its vertices
    # when it ran). Enabled with scene.repair_mmd_geometry_cleanup = True.
    if not bool(getattr(bpy.context.scene, "repair_mmd_geometry_cleanup", False)):
        return 0
    removed = 0
    for mesh in list(bpy.context.scene.objects):
        if mesh.type == 'MESH' and mesh.get('cats_duplicate_shadow_surface'):
            print('Removed duplicate untextured shadow mesh: %s' % mesh.name)
            bpy.data.objects.remove(mesh, do_unlink=True)
            removed += 1
    if removed:
        refresh_view_layer()
    return removed


def remove_joined_duplicate_shadow_faces(mesh):
    """Repair scenes where an older Fix Model already joined HairShadow into hair."""
    # Off by default: this changes the mesh (the Kipfel-style rig gained 70%% of its vertices
    # when it ran). Enabled with scene.repair_mmd_geometry_cleanup = True.
    if not bool(getattr(bpy.context.scene, "repair_mmd_geometry_cleanup", False)):
        return 0
    if mesh is None or mesh.type != 'MESH':
        return 0
    data = mesh.data
    candidate_indices = set()
    for index, material in enumerate(data.materials):
        if material is None or 'hairshadow' not in material.name.casefold().replace('_', ''):
            continue
        if material.use_nodes and material.node_tree and any(
                node.type == 'TEX_IMAGE' and node.image is not None
                for node in material.node_tree.nodes):
            continue
        candidate_indices.add(index)
    if not candidate_indices:
        return 0

    coordinates = [tuple(round(v, 4) for v in mesh.matrix_world @ vertex.co)
                   for vertex in data.vertices]
    other_faces = {tuple(sorted(coordinates[index] for index in poly.vertices))
                   for poly in data.polygons if poly.material_index not in candidate_indices}
    candidates = [poly for poly in data.polygons if poly.material_index in candidate_indices]
    if not candidates or not all(
            tuple(sorted(coordinates[index] for index in poly.vertices)) in other_faces
            for poly in candidates):
        return 0

    if data.users > 1:
        mesh.data = data.copy()
        data = mesh.data
    count = len(candidates)
    set_active(mesh)
    if mesh.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    old_key_index = mesh.active_shape_key_index
    mesh.active_shape_key_index = 0
    for poly in data.polygons:
        poly.select = poly.material_index in candidate_indices
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.delete(type='FACE')
    bpy.ops.object.mode_set(mode='OBJECT')
    mesh.active_shape_key_index = old_key_index
    print('Removed %d coincident untextured HairShadow face(s) from %s.' % (count, mesh.name))
    return count


def rebuild_mmd_material_nodes(mesh):
    """Give MMD materials a predictable, visible texture shader.

    mmd_tools' node group is kept as source data, but the active output uses a
    direct image -> Principled -> Output path.  In particular the sphere/toon
    images must never be mistaken for the diffuse image.  Re-running the fix
    replaces only the shader/output created here.
    """
    rebuilt = 0
    seen = set()
    for slot in mesh.material_slots:
        material = slot.material
        if material is None or material.name in seen or not is_mmd_material(material):
            continue
        seen.add(material.name)
        tree = material.node_tree
        nodes, links = tree.nodes, tree.links
        base = next((n for n in nodes if n.type == 'TEX_IMAGE' and n.image is not None
                     and (n.name == 'mmd_base_tex' or n.label == 'MainTexture')), None)
        alpha_map = next((n for n in nodes if n.type == 'TEX_IMAGE' and n.image is not None
                          and n.name == 'mmd_alpha_tex'), None)
        old_shader = nodes.get('mmd_shader')
        diffuse = None
        if old_shader is not None:
            diffuse_input = old_shader.inputs.get('Diffuse Color')
            if diffuse_input is not None and hasattr(diffuse_input, 'default_value'):
                diffuse = tuple(diffuse_input.default_value)
        if diffuse is None:
            diffuse = tuple(material.diffuse_color)

        for node in list(nodes):
            if node.type == 'OUTPUT_MATERIAL' or node.get('cats_mmd_repair'):
                nodes.remove(node)

        shader = nodes.new('ShaderNodeBsdfPrincipled')
        shader.name = 'Cats MMD Principled'
        shader.label = 'Cats MMD Texture Shader'
        shader['cats_mmd_repair'] = True
        shader.location = (160, 240)
        shader.inputs['Metallic'].default_value = 0.0
        shader.inputs['Roughness'].default_value = 0.8
        shader.inputs['Base Color'].default_value = diffuse[:4] if len(diffuse) == 4 else (*diffuse[:3], 1.0)
        shader.inputs['Alpha'].default_value = 1.0
        if base is not None:
            links.new(base.outputs['Color'], shader.inputs['Base Color'])
        # Use a true cutout channel only; constant alpha from some PMX textures
        # makes the entire model unexpectedly translucent.
        # The mmd_alpha_tex node may be a generated opacity mask unrelated to
        # the visible base UVs.  Prefer the diffuse image's own alpha; use a
        # dedicated mask only for an otherwise untextured material.
        alpha_image = base if base is not None else alpha_map
        if alpha_image is not None and image_alpha_needs_transparency(alpha_image.image):
            links.new(alpha_image.outputs['Alpha'], shader.inputs['Alpha'])

        output = nodes.new('ShaderNodeOutputMaterial')
        output.name = 'Cats MMD Material Output'
        output.label = 'Cats MMD Material Output'
        output['cats_mmd_repair'] = True
        output.location = (460, 240)
        output.is_active_output = True
        links.new(shader.outputs['BSDF'], output.inputs['Surface'])
        rebuilt += 1
    return rebuilt


def rebuild_material_nodes(mesh, force=False, only=None):
    """Rebuild broken material graphs around a fresh Principled BSDF.

    The textures are kept and re-connected by their role (base colour, alpha, normal, metallic /
    roughness); the old shader nodes - including CATS' own shadeless "Cats Export Shader" - are
    replaced by a Principled BSDF with sane values. That is exactly what manually re-creating the
    node tree does, and it restores the look of almost every imported model.

    With ``force`` the graph is rebuilt even when it *looks* healthy - imported Principled nodes are
    unreliable in ways no heuristic catches (wrong metallic, engine-only values, dead node groups),
    and the rebuilt graph is what the textures actually describe.
    """
    rebuilt = 0
    for mat_slot in mesh.material_slots:
        material = mat_slot.material
        if material is None or not material.use_nodes or material.node_tree is None:
            continue
        if only is not None and material != only:
            continue
        if only is None and is_mmd_material(material):
            # The dedicated MMD pass uses mmd_base_tex and preserves its cutout.
            continue
        if not force and not material_looks_broken(material):
            continue
        tree = material.node_tree
        nodes, links = tree.nodes, tree.links
        if not any(n.type == 'TEX_IMAGE' and n.image is not None for n in nodes):
            # A textureless FBX hair-shadow layer can arrive as pure white metal.
            # There is no image to reconstruct, but its existing color is usable.
            output = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output), None)
            surface = output.inputs.get('Surface') if output else None
            shader = surface.links[0].from_node if surface and surface.is_linked else None
            if ('hairshadow' in material.name.casefold().replace('_', '')
                    and shader and shader.type == 'BSDF_PRINCIPLED'):
                metallic = shader.inputs.get('Metallic')
                if metallic and not metallic.is_linked and metallic.default_value >= 0.9:
                    metallic.default_value = 0.0
                    shader.inputs['Roughness'].default_value = 0.8
                    normal = shader.inputs.get('Normal')
                    if normal and normal.is_linked:
                        links.remove(normal.links[0])
                    material.metallic = 0.0
                    material.roughness = 0.8
                    rebuilt += 1
            continue

        # collect the textures by role before touching anything
        original_alpha = alpha_source_of(material)
        if original_alpha is not None and not image_alpha_needs_transparency(original_alpha.image):
            original_alpha = None  # an opaque alpha map is not transparency, just a mask channel
        diffuse = normal = packed = None
        for node in nodes:
            if node.type != 'TEX_IMAGE' or node.image is None:
                continue
            name = (node.image.name or '').lower()
            label = (node.label or '').lower()
            node_name = (node.name or '').lower()
            if 'mmd_base_tex' in node_name or 'maintexture' in label:
                diffuse = node
                continue
            if 'normal' in name or 'normal' in label or name.endswith('_n.png') or '_n.' in name:
                normal = normal or node
                continue
            if ('mask' in name or 'metal' in name or 'rough' in name or name.endswith('_m.png')
                    or '_m.' in name):
                packed = packed or node
                continue
            if diffuse is None:
                diffuse = node

        # every shader / output node goes, the texture nodes stay
        for node in [n for n in nodes if n.type in ('BSDF_PRINCIPLED', 'EMISSION', 'OUTPUT_MATERIAL',
                                                    'BSDF_DIFFUSE', 'BSDF_GLOSSY', 'MIX_SHADER',
                                                    'ADD_SHADER', 'BSDF_TRANSPARENT',
                                                    'BSDF_TOON', 'BSDF_HAIR')]:
            nodes.remove(node)

        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
        bsdf.label = 'Cats Export Shader'
        bsdf.location = (120, 0)
        inputs = bsdf.inputs
        inputs['Metallic'].default_value = 0.0
        inputs['Roughness'].default_value = 0.5
        if 'IOR' in inputs:
            inputs['IOR'].default_value = 1.45
        if 'Specular IOR Level' in inputs:
            inputs['Specular IOR Level'].default_value = 0.5
        if 'Alpha' in inputs:
            inputs['Alpha'].default_value = 1.0

        output = nodes.new('ShaderNodeOutputMaterial')
        output.label = 'Cats Export'
        output.location = (420, 0)
        links.new(bsdf.outputs['BSDF'], output.inputs['Surface'])

        if diffuse is not None:
            links.new(diffuse.outputs['Color'], inputs['Base Color'])

            # Transparency has to survive the rebuild, but only a *real* cutout may drive it: an
            # opaque (or slightly faded, i.e. mask) diffuse alpha would make the whole model
            # transparent and washed out. A transparent channel on another texture (a dedicated
            # alpha map) is always kept.
            alpha_texture = original_alpha
            if alpha_texture is None and image_alpha_needs_transparency(diffuse.image):
                alpha_texture = diffuse
            if alpha_texture is not None and 'Alpha' in alpha_texture.outputs and 'Alpha' in inputs:
                links.new(alpha_texture.outputs['Alpha'], inputs['Alpha'])
        if normal is not None:
            normal_map = nodes.new('ShaderNodeNormalMap')
            normal_map.location = (-60, -320)
            links.new(normal.outputs['Color'], normal_map.inputs['Color'])
            links.new(normal_map.outputs['Normal'], inputs['Normal'])
        if packed is not None:
            separate = nodes.new('ShaderNodeSeparateColor')
            separate.location = (-60, -560)
            links.new(packed.outputs['Color'], separate.inputs['Color'])
            if 'Roughness' in inputs:
                links.new(separate.outputs['Green'], inputs['Roughness'])
            if 'Metallic' in inputs:
                links.new(separate.outputs['Blue'], inputs['Metallic'])
        rebuilt += 1
    return rebuilt


def make_materials_export_safe(mesh):
    """Leave exactly one clean ``Principled BSDF -> Material Output`` graph per material.

    Blender happily renders node groups, MMD shaders and several output nodes at once - other
    software does not. Unity, FBX pipelines and glTF viewers read the *active* output and expect the
    standard graph: base colour, alpha and normal textures linked straight into a Principled BSDF.
    A repaired model keeps CATS' "Cats Export" output and the exporter specific groups, so it looks
    perfect in Blender and arrives untextured or black in the next program. This is the pass that
    makes the result survive the export.
    """
    fixed = 0
    for mat_slot in mesh.material_slots:
        material = mat_slot.material
        if material is None or not material.use_nodes or material.node_tree is None:
            continue
        tree = material.node_tree
        outputs = [n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL']
        rebuild = False
        if not outputs:
            rebuild = True
        else:
            active = next((n for n in outputs if n.is_active_output), outputs[0])
            links = active.inputs['Surface'].links
            if not links or links[0].from_node.type != 'BSDF_PRINCIPLED':
                rebuild = True
        if rebuild and rebuild_material_nodes(mesh, force=True, only=material):
            fixed += 1
            outputs = [n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL']

        principled = next((n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        keep = None
        for node in outputs:
            links = node.inputs['Surface'].links
            if keep is None and links and links[0].from_node == principled:
                keep = node
        if keep is None:
            if principled is None:
                continue
            keep = tree.nodes.new('ShaderNodeOutputMaterial')
            keep.location = (420, 0)
            tree.links.new(principled.outputs['BSDF'], keep.inputs['Surface'])
        for node in outputs:
            if node != keep:
                tree.nodes.remove(node)
        try:
            keep.is_active_output = True
        except (AttributeError, TypeError):
            pass
    return fixed


def add_principled_shader(mesh):
    # This adds a principled shader and material output node in order for
    # Unity to automatically detect exported materials
    principled_shader_pos = (501, -500)
    output_shader_pos = (801, -500)
    principled_shader_label = 'Cats Export Shader'
    output_shader_label = 'Cats Export'

    for mat_slot in mesh.material_slots:
        if mat_slot.material and mat_slot.material.node_tree:
            if is_mmd_material(mat_slot.material):
                continue
            nodes = mat_slot.material.node_tree.nodes
            node_image = None
            node_image_count = 0

            # Check if the new nodes should be added and to which image node they should be attached to
            for node in nodes:
                # Cancel if the cats nodes are already found
                if node.type == 'BSDF_PRINCIPLED' and node.label == principled_shader_label:
                    node_image = None
                    break
                if node.type == 'OUTPUT_MATERIAL' and node.label == output_shader_label:
                    node_image = None
                    break

                # Skip if this node is not an image node
                if node.type != 'TEX_IMAGE':
                    continue
                node_image_count += 1

                # If an mmd_texture is found, link it to the principled shader later
                if node.name == 'mmd_base_tex' or node.label == 'MainTexture':
                    node_image = node
                    node_image_count = 0
                    break

                # This is an image node, so link it to the principled shader later
                node_image = node

            if not node_image or node_image_count > 1:
                continue

            # Create Principled BSDF node
            node_prinipled = nodes.new(type='ShaderNodeBsdfPrincipled')
            node_prinipled.label = 'Cats Export Shader'
            node_prinipled.location = principled_shader_pos
            node_prinipled.inputs['Specular IOR Level'].default_value = 0
            node_prinipled.inputs['Roughness'].default_value = 0
            node_prinipled.inputs['Sheen Tint'].default_value = [0.0, 0.0, 0.0, 1.0]
            node_prinipled.inputs['Coat Roughness'].default_value = 0.0
            node_prinipled.inputs['IOR'].default_value = 0

            # Create Output node for correct image exports
            node_output = nodes.new(type='ShaderNodeOutputMaterial')
            node_output.label = 'Cats Export'
            node_output.location = output_shader_pos

            # Link nodes together
            mat_slot.material.node_tree.links.new(node_image.outputs['Color'], node_prinipled.inputs['Base Color'])
            mat_slot.material.node_tree.links.new(node_prinipled.outputs['BSDF'], node_output.inputs['Surface'])


def remove_toon_shader(mesh):
    for mat_slot in mesh.material_slots:
        if mat_slot.material and mat_slot.material.node_tree:
            nodes = mat_slot.material.node_tree.nodes
            for node in nodes:
                if node.name == 'mmd_toon_tex':
                    print('Toon tex removed from material', mat_slot.material.name)
                    nodes.remove(node)
                    # if not node.image or not node.image.filepath:
                    #     print('Toon tex removed: Empty, from material', mat_slot.material.name)
                    #     nodes.remove(node)
                    #     continue
                    #
                    # image_filepath = bpy.path.abspath(node.image.filepath)
                    # if not os.path.isfile(image_filepath):
                    #     print('Toon tex removed:', node.image.name, 'from material', mat_slot.material.name)
                    #     nodes.remove(node)


def fix_mmd_shader(mesh):
    for mat_slot in mesh.material_slots:
        if mat_slot.material and mat_slot.material.node_tree:
            nodes = mat_slot.material.node_tree.nodes
            for node in nodes:
                if node.name == 'mmd_shader':
                    node.inputs['Reflect'].default_value = 1


def fix_vrm_shader(mesh):
    for mat_slot in mesh.material_slots:
        if mat_slot.material and mat_slot.material.node_tree:
            is_vrm_mat = False
            nodes = mat_slot.material.node_tree.nodes
            for node in nodes:
                if hasattr(node, 'node_tree') and 'MToon_unversioned' in node.node_tree.name:
                    node.location[0] = 200
                    node.inputs['ReceiveShadow_Texture_alpha'].default_value = -10000
                    node.inputs['ShadeTexture'].default_value = (1.0, 1.0, 1.0, 1.0)
                    node.inputs['Emission_Texture'].default_value = (0.0, 0.0, 0.0, 0.0)
                    node.inputs['SphereAddTexture'].default_value = (0.0, 0.0, 0.0, 0.0)

                    # Support typo in old vrm importer
                    node_input = node.inputs.get('NomalmapTexture')
                    if not node_input:
                        node_input = node.inputs.get('NormalmapTexture')
                    node_input.default_value = (1.0, 1.0, 1.0, 1.0)

                    is_vrm_mat = True
                    break
            if not is_vrm_mat:
                continue

            nodes_to_keep = ['DiffuseColor', 'MainTexture', 'Emission_Texture']
            if 'HAIR' in mat_slot.material.name:
                nodes_to_keep = ['DiffuseColor', 'MainTexture', 'Emission_Texture', 'SphereAddTexture']

            for node in nodes:
                # Delete all unneccessary nodes
                if 'RGB' in node.name \
                        or 'Value' in node.name \
                        or 'Image Texture' in node.name \
                        or 'UV Map' in node.name \
                        or 'Mapping' in node.name:
                    if node.label not in nodes_to_keep:
                        for output in node.outputs:
                            for link in output.links:
                                mat_slot.material.node_tree.links.remove(link)
                        continue

                # if hasattr(node, 'node_tree') and 'matcap_vector' in node.node_tree.name:
                #     for output in node.outputs:
                #         for link in output.links:
                #             mat_slot.material.node_tree.links.remove(link)
                #     continue


def get_surviving_parent_bone_name(armature, bone_name, ignore_names=None):
    """Name of the closest parent bone of *bone_name* that is not listed in *ignore_names*.

    Used whenever a bone is about to be deleted: its weight has to end up on a bone that still
    exists afterwards, otherwise the vertices it influenced stop following the model.
    """
    if armature is None:
        return None
    ignore_names = set(ignore_names or ())
    try:
        bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
    except (AttributeError, RuntimeError):
        return None
    bone = bones.get(bone_name)
    while bone is not None:
        bone = bone.parent
        if bone is None:
            return None
        if bone.name not in ignore_names:
            return bone.name
    return None


def get_used_vertex_group_names(mesh):
    """Names of every vertex group of *mesh* that has at least one vertex with a weight above 0."""
    index_to_name = dict((vertex_group.index, vertex_group.name) for vertex_group in mesh.vertex_groups)
    used = set()
    for vertex in mesh.data.vertices:
        for group in vertex.groups:
            if group.weight > 0:
                used.add(index_to_name.get(group.group))
    return used


def reassign_weights_of_deleted_bones(armature, bone_names):
    """Move weights that are still assigned to bones that are about to be deleted onto the closest
    surviving parent bone (falling back to Hips).

    A bone that is removed while meshes still weight vertices to it leaves those vertices with a
    vertex group that has no bone behind it - the vertices keep their weight value but stop
    following the model. Instead of dropping that weight it is merged into a bone that survives.
    """
    if armature is None or not bone_names:
        return 0

    delete_names = set(bone_names)
    target_cache = {}
    moved = 0

    meshes = get_meshes_objects(armature_name=armature.name)
    if not meshes:
        return 0

    previous_mode = armature.mode
    switch('OBJECT')
    try:
        hips_exists = 'Hips' in armature.data.bones and 'Hips' not in delete_names
        for mesh in meshes:
            used_names = get_used_vertex_group_names(mesh)
            for bone_name in sorted(delete_names & used_names):
                if bone_name not in target_cache:
                    target = get_surviving_parent_bone_name(armature, bone_name, delete_names)
                    if target is None and hips_exists:
                        target = 'Hips'
                    target_cache[bone_name] = target
                target = target_cache[bone_name]
                if target is None or target == bone_name:
                    continue
                if mesh.vertex_groups.get(target) is None:
                    # The target is always an existing bone, so the new group is bound to something
                    mesh.vertex_groups.new(name=target)
                mix_weights(mesh, bone_name, target)
                moved += 1
    finally:
        switch(previous_mode)
    return moved


def fix_twist_bones(mesh, bones_to_delete, armature=None):
    # This will fix MMD twist bones

    for bone_type in ['Hand', 'Arm']:
        for suffix in ['L', 'R']:
            prefix = 'Left' if suffix == 'L' else 'Right'
            bone_parent_name = prefix + ' ' + ('elbow' if bone_type == 'Hand' else 'arm')
            twist_bone_name = bone_type + 'Twist_' + suffix

            vg_twist = mesh.vertex_groups.get(twist_bone_name)
            if not vg_twist:
                print('1. no ' + twist_bone_name)
                continue
            vg_parent = mesh.vertex_groups.get(bone_parent_name)
            if not vg_parent:
                # Not every rig has a bone literally called 'Left arm' / 'Left elbow' (VRM and FBX
                # models often go shoulder -> elbow -> wrist, and some MMD models name them
                # differently). Creating the group anyway would mix the twist weights into a group
                # that no bone uses, which silently breaks the skinning of those vertices. Use the
                # twist bone's real parent bone instead and skip the mix if there is nothing valid.
                print('2. no ' + bone_parent_name)
                parent_name = get_surviving_parent_bone_name(armature, twist_bone_name)
                vg_parent = mesh.vertex_groups.get(parent_name) if parent_name else None
                if not vg_parent:
                    print('3. no vertex group for the parent of ' + twist_bone_name + ' - skipping')
                    continue

            vg_twist1 = mesh.vertex_groups.get(bone_type + 'Twist1_' + suffix)
            vg_twist2 = mesh.vertex_groups.get(bone_type + 'Twist2_' + suffix)
            vg_twist3 = mesh.vertex_groups.get(bone_type + 'Twist3_' + suffix)

            mix_weights(mesh, vg_twist.name, vg_parent.name, mix_strength=0.2, delete_old_vg=False)
            mix_weights(mesh, vg_twist.name, vg_twist.name, mix_strength=0.2, mix_mode='SUB', delete_old_vg=False)

            if vg_twist1:
                bones_to_delete.append(vg_twist1.name)
                mix_weights(mesh, vg_twist1.name, vg_twist.name, mix_strength=0.25, delete_old_vg=False)
                mix_weights(mesh, vg_twist1.name, vg_parent.name, mix_strength=0.75)

            if vg_twist2:
                bones_to_delete.append(vg_twist2.name)
                mix_weights(mesh, vg_twist2.name, vg_twist.name, mix_strength=0.5, delete_old_vg=False)
                mix_weights(mesh, vg_twist2.name, vg_parent.name, mix_strength=0.5)

            if vg_twist3:
                bones_to_delete.append(vg_twist3.name)
                mix_weights(mesh, vg_twist3.name, vg_twist.name, mix_strength=0.75, delete_old_vg=False)
                mix_weights(mesh, vg_twist3.name, vg_parent.name, mix_strength=0.25)


def fix_twist_bone_names(armature):
    # This will fix MMD twist bone names after the vertex groups have been fixed
    for bone_type in ['Hand', 'Arm']:
        for suffix in ['L', 'R']:
            bone_twist = armature.data.edit_bones.get(bone_type + 'Twist_' + suffix)
            if bone_twist:
                rename_bone_preserve_weights(bone_twist, 'z' + bone_twist.name, armature=armature)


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
