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

# Code author: Shotariya
# Repo: https://github.com/Grim-es/shotariya
# Code author: Neitri
# Repo: https://github.com/netri/blender_neitri_tools
# Edits by: GiveMeAllYourCats, Hotox

import bpy
from . import bone_axis_display, mmd_physics, selective_repair, vrm_expressions, vrm_physics, vrm_setup
import copy
import math
import platform
from mathutils import Matrix

from . import common as Common
from . import compat as Compat
from . import translate as Translate
from . import armature_bones as Bones
from . import bone_axis_repair
from . import model_profile
from .common import version_2_79_or_older
from .register import register_wrap
from .translations import t

# Only load mmd_tools if it's not on linux and 2.90 or higher since it causes Blender to crash
from mmd_tools_local.operators import morph as Morph
mmd_tools_installed = True


def _edit_bone_parent(edit_bones, child_name, parent_name):
    child = edit_bones.get(child_name)
    parent = edit_bones.get(parent_name) if parent_name else None

    if not child or child == parent:
        return False

    if parent:
        ancestor = parent
        while ancestor:
            if ancestor == child:
                return False
            ancestor = ancestor.parent

    child.parent = parent
    return True


def _safe_edit_bone_name(bone):
    try:
        return bone.name
    except UnicodeDecodeError:
        return None


def _standard_parent_map(edit_bones):
    def first_existing(*names):
        for name in names:
            if name and edit_bones.get(name):
                return name
        return None

    # Both spellings are used in the wild: CATS itself produces "Upper Chest" while
    # VRM/VRChat models usually ship "UpperChest".
    upper_chest = first_existing('Upper Chest', 'UpperChest')
    chest_parent = first_existing(upper_chest, 'Chest', 'Spine', 'Hips')
    neck_parent = first_existing(upper_chest, 'Chest', 'Spine', 'Hips')
    head_parent = first_existing('Neck', neck_parent)
    head = first_existing('Head', head_parent)
    left_shoulder_parent = chest_parent
    right_shoulder_parent = chest_parent
    left_arm_parent = first_existing('Left shoulder', left_shoulder_parent)
    right_arm_parent = first_existing('Right shoulder', right_shoulder_parent)
    left_elbow_parent = first_existing('Left arm', left_arm_parent)
    right_elbow_parent = first_existing('Right arm', right_arm_parent)
    left_wrist_parent = first_existing('Left elbow', 'Left arm', left_arm_parent)
    right_wrist_parent = first_existing('Right elbow', 'Right arm', right_arm_parent)
    # The wrist bone itself (not its parent) has to hold the fingers
    left_wrist = first_existing('Left wrist', 'Left hand', 'LeftHand')
    right_wrist = first_existing('Right wrist', 'Right hand', 'RightHand')
    left_leg_parent = first_existing('Left leg', 'Hips')
    right_leg_parent = first_existing('Right leg', 'Hips')
    left_knee_parent = first_existing('Left knee', 'Left leg', 'Hips')
    right_knee_parent = first_existing('Right knee', 'Right leg', 'Hips')
    left_ankle_parent = first_existing('Left ankle', 'Left knee', 'Left leg')
    right_ankle_parent = first_existing('Right ankle', 'Right knee', 'Right leg')

    parent_map = {
        'Hips': None,
        'Spine': 'Hips',
        'Chest': 'Spine',
        'Neck': neck_parent,
        'Head': head_parent,
        'Left shoulder': left_shoulder_parent,
        'Right shoulder': right_shoulder_parent,
        'Left arm': left_arm_parent,
        'Right arm': right_arm_parent,
        'Left elbow': left_elbow_parent,
        'Right elbow': right_elbow_parent,
        'Left wrist': left_wrist_parent,
        'Right wrist': right_wrist_parent,
        'Left leg': 'Hips',
        'Right leg': 'Hips',
        'Left knee': left_leg_parent,
        'Right knee': right_leg_parent,
        'Left ankle': left_knee_parent,
        'Right ankle': right_knee_parent,
        'Left toe': left_ankle_parent,
        'Right toe': right_ankle_parent,
        'Left leg 2': left_leg_parent,
        'Right leg 2': right_leg_parent,
        # The eye bones belong to the Head, not to the Head's parent
        'LeftEye': head,
        'RightEye': head,
        'Eye_L': head,
        'Eye_R': head,
        'EyeL': head,
        'EyeR': head,
        'Breast_L': chest_parent,
        'Breast_R': chest_parent,
    }

    if upper_chest:
        parent_map[upper_chest] = first_existing('Chest', 'Spine', 'Hips')

    # Finger roots belong to the *wrist* bone, not to the wrist's parent (that bug left the
    # hand without any children while the fingers hung off the forearm).
    for side, wrist in (('L', left_wrist), ('R', right_wrist)):
        if not wrist:
            continue
        for finger in ('Thumb', 'IndexFinger', 'MiddleFinger', 'RingFinger', 'LittleFinger'):
            root = 'Thumb0_' + side if finger == 'Thumb' else finger + '1_' + side
            second = 'Thumb1_' + side if finger == 'Thumb' else finger + '2_' + side
            third = 'Thumb2_' + side if finger == 'Thumb' else finger + '3_' + side
            parent_map[root] = wrist
            parent_map[second] = root
            parent_map[third] = second

    return parent_map


# Torso bones whose original helper may stay in the chain (MMD keeps 上半身1 between 上半身 and 上半身2)
_TORSO_CHAIN_BONES = ('Spine', 'Chest', 'Upper Chest', 'UpperChest', 'Neck')


def repair_standard_hierarchy(armature, bone_hierarchy=None, *, align_tails=True):
    """Normalize conversion parents, with optional tail layout kept separate from mandatory bind-preserving maintenance."""
    edit_bones = armature.data.edit_bones

    # The repair renames bones, so a bone can only be followed by its rest position (bones never
    # move during a repair, names do).
    original_by_position = [(info[1], name, info[0]) for name, info in (bone_hierarchy or {}).items()]

    def original_of(bone):
        for head, name, parent in original_by_position:
            if (bone.head - head).length <= 1e-5:
                return name, parent
        return None, None

    for child_name, parent_name in _standard_parent_map(edit_bones).items():
        if child_name not in edit_bones:
            continue
        if parent_name is not None and parent_name not in edit_bones:
            continue

        # Keep the bone that sat between the two in the *original* chain: MMD has 上半身1 between
        # 上半身 (Spine) and 上半身2 (Chest), and pulling Chest straight under Spine skipped it - the
        # waist then bent on a single joint. Only the torso is handled; on the limbs the repair
        # intentionally flattens the twist bones out of the chain.
        target = parent_name
        # Only the chest keeps an intermediate bone (MMD 上半身1 between 上半身 and 上半身2).
        # Applying it to Neck/Spine as well let a spine helper stay between Chest and Neck on
        # hand made rigs, which broke the chain the other way round.
        if target is not None and bone_hierarchy and child_name == 'Chest':
            original_name, original_parent = original_of(edit_bones[child_name])
            if original_name and original_parent and original_parent != target:
                parent_info = bone_hierarchy.get(original_parent)
                if parent_info is not None:
                    survivor = Common.find_bone_at_position(armature, parent_info[1])
                    if (survivor and survivor != child_name and survivor != target
                            and survivor in edit_bones):
                        low, high = sorted((edit_bones[target].head.z, edit_bones[child_name].head.z))
                        if low + 1e-5 < edit_bones[survivor].head.z < high - 1e-5:
                            target = survivor

        target_bone = edit_bones.get(target) if target else None
        if not align_tails and edit_bones[child_name].parent != target_bone:
            edit_bones[child_name].use_connect = False
        _edit_bone_parent(edit_bones, child_name, target)

    # Make the torso chain contiguous: with an intermediate bone in the chain the bone above kept its
    # own tail, so the two crossed and looked "not attached" (Spine 0.916->1.098 while UpperBody1
    # started at 1.004). Every chain bone now ends where the next one starts - only tails move, the
    # heads define the deformation and stay exactly where they were. Hips is left alone, its
    # orientation belongs to the hip placement logic below.
    for parent_name, child_name in (('Spine', 'Chest'), ('Chest', 'Neck'), ('Neck', 'Head')) if align_tails else ():
        parent = edit_bones.get(parent_name)
        child = edit_bones.get(child_name)
        if parent is None or child is None:
            continue
        chain = []
        walker = child
        while walker is not None:
            chain.append(walker)
            if walker == parent:
                break
            walker = walker.parent
        if not chain or chain[-1] != parent:
            continue
        chain.reverse()
        for index in range(len(chain) - 1):
            upper, lower = chain[index], chain[index + 1]
            if (upper.tail - lower.head).length > 1e-5:
                upper.tail = lower.head

    hips = edit_bones.get('Hips')
    if not hips:
        return

    hips.parent = None
    for bone in edit_bones:
        if bone != hips and bone.parent is None and bone.name in Bones.dont_delete_these_main_bones:
            _edit_bone_parent(edit_bones, bone.name, 'Hips')

    # Anything still without a parent forms a *second* root of the armature. MMD rigs for
    # example leave their control cluster (ParentNode -> Center / LegIKParent / ControlNode)
    # as a separate root, which means moving one root does not move the other - the rig would
    # fall apart when animated. VRChat expects a single hierarchy, so attach the leftovers
    # under Hips. Reparenting does not move a bone (EditBone head/tail are armature space),
    # so the rest pose and every constraint keep working.
    for bone in edit_bones:
        if bone == hips or bone.parent is not None:
            continue
        _edit_bone_parent(edit_bones, bone.name, 'Hips')


def maintain_conversion_hierarchy(armature, bone_hierarchy):
    """Deletion and weight fusion require a valid final main chain even when optional hierarchy cleanup is disabled."""
    mode = armature.mode
    Common.set_active(armature)
    Common.switch('EDIT')
    before = {bone.name: bone.parent.name if bone.parent else None for bone in armature.data.edit_bones}
    geometry = {bone.name: (bone.matrix.copy(),bone.tail.copy()) for bone in armature.data.edit_bones}
    repair_standard_hierarchy(armature, bone_hierarchy,align_tails=False)
    changed = sum(before[bone.name] != (bone.parent.name if bone.parent else None)
                  for bone in armature.data.edit_bones)
    drift = max(max(max(abs(value-bone.matrix[i][j]) for i,row in enumerate(matrix) for j,value in enumerate(row)),
                    (tail-bone.tail).length) for bone in armature.data.edit_bones for matrix,tail in [geometry[bone.name]])
    if drift > 1e-6:
        raise RuntimeError('Main hierarchy maintenance changed bind geometry by %.9g' % drift)
    print('Maintained %d main hierarchy parent link(s); preserved %d bind frame(s).' % (changed,len(geometry)))
    Common.switch(mode)
    return changed


def preserve_children_before_delete(edit_bones, bones_to_delete, reparent_targets):
    delete_names = set(bones_to_delete)
    hips = edit_bones.get('Hips')

    for bone_name in list(delete_names):
        bone = edit_bones.get(bone_name)
        if not bone:
            continue

        fallback_name = reparent_targets.get(bone_name)
        fallback = edit_bones.get(fallback_name) if fallback_name and fallback_name not in delete_names else None

        if not fallback and bone.parent and bone.parent.name not in delete_names:
            fallback = bone.parent

        if not fallback and hips and bone != hips and hips.name not in delete_names:
            fallback = hips

        if not fallback:
            continue

        for child in list(bone.children):
            if child.name in delete_names or child == fallback:
                continue
            reparent_targets[child.name] = fallback.name
            _edit_bone_parent(edit_bones, child.name, fallback.name)


def standard_hierarchy_chains(armature):
    bones = armature.data.bones
    upper_chest = 'Upper Chest' if 'Upper Chest' in bones else ('UpperChest' if 'UpperChest' in bones else None)
    chest_parent = upper_chest or 'Chest'

    torso = ['Hips', 'Spine', 'Chest']
    if upper_chest:
        torso.append(upper_chest)
    torso.extend(['Neck', 'Head'])

    return [
        torso,
        ['Hips', 'Left leg', 'Left knee', 'Left ankle'],
        ['Hips', 'Right leg', 'Right knee', 'Right ankle'],
        [chest_parent, 'Left shoulder', 'Left arm', 'Left elbow', 'Left wrist'],
        [chest_parent, 'Right shoulder', 'Right arm', 'Right elbow', 'Right wrist'],
    ]


def _scene_bool(scene, name, default=True):
    return bool(getattr(scene, name, default))


def _repair_options_from_scene(scene):
    """Resolve each preset centrally so changing modes cannot leak stale scene switches."""
    scope = getattr(scene, 'repair_model_scope', 'TARGETED')
    model_type = getattr(scene, 'repair_model_type', 'AUTO')

    options = {
        'scope': scope,
        'model_type': model_type,
        'rename_bones': True,
        'weights': True,
        'hierarchy': True,
        'shapekeys': True,
        'transforms': True,
        'clean_objects': True,
        'uvs': True,
        'materials': True,
        'model_specific': True,
        'join_meshes': True,
        'connect_bones': True,
        'combine_mats': False,
        'remove_zero_weight': True,
        'keep_end_bones': False,
        'keep_upper_chest': True,
        'keep_twist_bones': False,
        'fix_twist_bones': True,
    }

    if scope in {'TARGETED', 'NAMES', 'SURFACE', 'DISPLAY_AXES'}:
        options.update(dict.fromkeys((
            'weights', 'hierarchy', 'shapekeys', 'transforms', 'clean_objects', 'model_specific',
            'join_meshes', 'connect_bones', 'remove_zero_weight', 'combine_mats',
        ), False))
        options['rename_bones'] = scope in {'TARGETED', 'NAMES'}
        options['uvs'] = options['materials'] = scope in {'TARGETED', 'SURFACE'}
    elif scope == 'SAFE':
        options.update({
            'join_meshes': False,
            'connect_bones': False,
            'remove_zero_weight': False,
            'combine_mats': False,
        })
    elif scope == 'SIMPLE':
        # The reducer owns bone and weight changes. The regular full repair rewrites the
        # control graph and would erase the distinction between main and helper bones.
        options.update({'join_meshes': False, 'connect_bones': False, 'remove_zero_weight': False})
    elif scope in {'VRCHAT', 'VRM', 'ANIMATION'}:
        # The target workflows keep the source rig and morph layout. Unity
        # rest-skeleton changes belong to the FBX export copy.
        options.update(dict.fromkeys((
            'rename_bones', 'weights', 'hierarchy', 'shapekeys', 'transforms',
            'clean_objects', 'model_specific', 'join_meshes', 'connect_bones',
            'remove_zero_weight',
        ), False))
        if scope == 'ANIMATION':
            options.update(uvs=False, materials=False)
    elif scope == 'ARMATURE':
        options.update({
            'shapekeys': False,
            'materials': False,
            'uvs': False,
            'clean_objects': False,
            'model_specific': False,
            'join_meshes': False,
            'combine_mats': False,
        })
    elif scope == 'WEIGHTS':
        options.update({
            'hierarchy': False,
            'shapekeys': False,
            'transforms': False,
            'clean_objects': False,
            'uvs': False,
            'materials': False,
            'model_specific': False,
            'join_meshes': False,
            'connect_bones': False,
            'combine_mats': False,
        })
    elif scope == 'MATERIALS':
        options.update({
            'rename_bones': False,
            'weights': False,
            'hierarchy': False,
            'shapekeys': False,
            'transforms': False,
            'clean_objects': False,
            'model_specific': False,
            'join_meshes': False,
            'connect_bones': False,
            'remove_zero_weight': False,
        })
    elif scope == 'CLEANUP':
        options.update({
            'rename_bones': False,
            'weights': False,
            'hierarchy': False,
            'shapekeys': False,
            'transforms': False,
            'uvs': False,
            'materials': False,
            'model_specific': False,
            'join_meshes': False,
            'connect_bones': False,
            'remove_zero_weight': False,
        })
    elif scope == 'CUSTOM':
        options.update({
            'rename_bones': _scene_bool(scene, 'repair_rename_bones', True),
            'weights': _scene_bool(scene, 'repair_weights', True),
            'hierarchy': _scene_bool(scene, 'repair_hierarchy', True),
            'shapekeys': _scene_bool(scene, 'repair_shapekeys', True),
            'transforms': _scene_bool(scene, 'repair_transforms', True),
            'clean_objects': _scene_bool(scene, 'repair_clean_objects', True),
            'uvs': _scene_bool(scene, 'repair_uvs', True),
            'materials': _scene_bool(scene, 'fix_materials', True),
            'model_specific': _scene_bool(scene, 'repair_model_specific', True),
            'join_meshes': _scene_bool(scene, 'join_meshes', True),
            'connect_bones': _scene_bool(scene, 'connect_bones', True),
            'combine_mats': _scene_bool(scene, 'combine_mats', False),
            'remove_zero_weight': _scene_bool(scene, 'remove_zero_weight', True),
            'keep_end_bones': _scene_bool(scene, 'keep_end_bones', False),
            'keep_upper_chest': _scene_bool(scene, 'keep_upper_chest', True),
            'keep_twist_bones': _scene_bool(scene, 'keep_twist_bones', False),
            'fix_twist_bones': _scene_bool(scene, 'fix_twist_bones', True),
        })

    if not options['rename_bones']:
        options['weights'] = False
        options['hierarchy'] = False
        options['connect_bones'] = False
        options['remove_zero_weight'] = False

    options['preserve_ik'] = _scene_bool(scene, 'repair_preserve_ik', False)
    options['preserve_fk'] = _scene_bool(scene, 'repair_preserve_fk', False)
    options['preserve_constraints'] = _scene_bool(scene, 'repair_preserve_constraints', False)
    # Dedicated target workflows keep mesh topology stable for exports and actions.
    for name in ('separate_mmd_overlays', 'remove_duplicate_shadows', 'apply_geometry_modifiers'):
        options[name] = (scope not in {'TARGETED', 'NAMES', 'SURFACE', 'SIMPLE', 'VRCHAT', 'VRM', 'ANIMATION'}
                         and _scene_bool(scene, 'repair_' + name, False))

    if scope in {'SIMPLE', 'ANIMATION'}:
        # SIMPLE removes imported controls. ANIMATION first reduces an unanimated
        # import, then adds its own controls; authored rigs have an explicit guard.
        options['preserve_ik'] = False
        options['preserve_fk'] = False
        options['preserve_constraints'] = False
    options['simple_join_meshes'] = scope == 'SIMPLE' and _scene_bool(scene, 'repair_simple_join_meshes', False)

    if scope in {'TARGETED', 'NAMES', 'SURFACE', 'SAFE', 'VRCHAT', 'VRM'}:
        # "Safe Rig Repair" promises to keep the IK/FK setup usable, so it always keeps the
        # constraints no matter what the individual switches say.
        options['preserve_ik'] = True
        options['preserve_fk'] = True
        options['preserve_constraints'] = True
    options['armature_pipeline'] = (
        options['rename_bones']
        or options['weights']
        or options['hierarchy']
        or options['remove_zero_weight']
        or options['connect_bones']
    )
    return options


def _repair_protection_kwargs(options):
    return {
        'preserve_ik': options['preserve_ik'],
        'preserve_fk': options['preserve_fk'],
        'preserve_constraints': options['preserve_constraints'],
    }


def _is_protected_repair_bone(name, protected_names, protection_kwargs):
    return (
        name in protected_names
        or Common.is_ik_fk_control_bone_name(
            name,
            preserve_ik=protection_kwargs['preserve_ik'],
            preserve_fk=protection_kwargs['preserve_fk'],
            preserve_controls=protection_kwargs['preserve_fk']
        )
    )


def _uses_mmd_materials(model_type, meshes):
    """Infer PMX from this model so a separate MMD rig cannot change FBX viewport shading."""
    return model_type == 'MMD' or (model_type == 'AUTO' and any(
        Common.is_mmd_material(slot.material) for mesh in meshes for slot in mesh.material_slots))


def _align_repair_axes(armature, model_type):
    """Return to the prior mode because axis edits require Edit Mode even after binding."""
    mode = armature.mode
    imported_fbx = model_type == 'FBX_XPS'
    Common.set_active(armature)
    try:
        if imported_fbx and mode == 'EDIT':
            Common.switch('OBJECT')
        protected = bone_axis_repair.external_axis_references(armature) if imported_fbx else ()
        weighted = set()
        if imported_fbx:
            protected_retarget_bones = bone_axis_repair.humanoid_retarget_rest_bones(armature)
            protected.update(protected_retarget_bones)
            print('Preserved %d FBX Humanoid rest frame(s) for animation retargeting.' %
                  len(protected_retarget_bones))
            for mesh in Common.get_meshes_objects(armature_name=armature.name, check=False):
                weighted.update(Common.get_used_vertex_group_names(mesh))
        markers = bone_axis_repair.unused_finger_end_markers(armature, weighted, protected) if imported_fbx else ()
        Common.switch('EDIT')
        return bone_axis_repair.align_named_joints(
            armature.data.edit_bones, imported_fbx=imported_fbx, export_markers=markers,
            weighted=weighted, protected=protected)
    finally:
        Common.switch(mode)


def _finish_repair_axes(armature, options, locked_axes, *, automatic_only=False):
    """Respect local repair boundaries before applying the shared imported-rig axis pass."""
    if automatic_only and not repair_allows_automatic_axes(options):
        print('Kept %d bind frame(s); %s is a local repair without axis changes.' %
              (len(armature.data.bones), options['scope']))
        return
    profile = options['model_type']
    if profile == 'FBX_XPS' and automatic_only:
        # Imported axes encode skinning and animation coordinates. A comfortable
        # Blender view belongs to bone_axis_display, not a silent rest-frame edit.
        print('Automatic game-rig axes: kept %d bind frame(s); viewport shapes own display correction.'
              % len(armature.data.bones))
        return
    if profile == 'FBX_XPS':
        if locked_axes or bone_axis_repair.has_authored_pose(armature):
            print('Automatic FBX/XPS axis repair: 0 changed (authored rig or pose).')
            return
    elif automatic_only or not options['connect_bones']:
        return
    _align_repair_axes(armature, profile)


def _reuse_fbx_neck_joint(armature):
    """Use the authored UE-style neck so a generated joint cannot break Humanoid head mapping."""
    bones = armature.data.edit_bones
    head = bones.get('Head')
    neck = head.parent if head else None
    if neck and neck.name.casefold() == 'neck_01' and neck.parent and neck.parent.name in {'Chest', 'Upper Chest'}:
        Common.rename_bone_preserve_weights(neck, 'Neck', armature=armature)
        print('Reused 1 authored FBX neck joint on the head chain.')


def _repair_geometry_counts(meshes):
    """Count original mesh data so topology changes can be checked in repair logs."""
    return sum(len(mesh.data.vertices) for mesh in meshes), sum(len(mesh.data.polygons) for mesh in meshes)


def _repair_shadow_objects(meshes, options):
    """Hide verified duplicate surfaces in the shader unless mesh deletion is explicitly enabled."""
    if not options['materials']:
        return meshes, []
    duplicates = Common.mark_duplicate_shadow_surfaces(meshes)
    if not options['remove_duplicate_shadows']:
        Common.suppress_duplicate_shadow_materials(duplicates)
        return meshes, duplicates
    kept = [mesh for mesh in meshes if mesh not in duplicates]
    vertices, faces = _repair_geometry_counts(duplicates)
    count = Common.remove_marked_duplicate_shadows(duplicates)
    print('Removed %d duplicate shadow mesh(es); vertices -%d, faces -%d.' %
          (count, vertices, faces))
    return kept, []


def _restore_repair_view(saved_data, duplicate_shadows):
    """Keep redundant shadow objects invisible in Solid, which ignores shader transparency."""
    saved_data.load()
    for mesh in duplicate_shadows:
        mesh.hide_render = True
        mesh.hide_set(True)
    if duplicate_shadows:
        print('Hid %d verified duplicate shadow mesh(es) with geometry retained.' % len(duplicate_shadows))


def _repair_optional_faces(mesh, options):
    """Audit each opt-in edit separately so its face and vertex changes are attributable."""
    for option, edit, label in (
        ('separate_mmd_overlays', Common.separate_mmd_overlay_faces, 'Separated MMD overlay'),
        ('remove_duplicate_shadows', Common.remove_joined_duplicate_shadow_faces, 'Removed duplicate shadow'),
    ):
        if not options[option]:
            continue
        vertices, faces = _repair_geometry_counts((mesh,))
        count = edit(mesh)
        after_vertices, after_faces = _repair_geometry_counts((mesh,))
        print('%s %d face(s) on %s; vertices %+d, faces %+d.' %
              (label, count, mesh.name, after_vertices - vertices, after_faces - faces))


def _join_repair_meshes(armature, meshes, options, duplicate_shadows):
    """Join only when per-object render data and authored VRM expressions can survive."""
    opt_in_types = {'MIRROR', 'DECIMATE', 'SUBSURF'}
    attachments = [mesh for mesh in meshes if mesh.parent == armature and mesh.parent_type == 'BONE']
    joining = [mesh for mesh in meshes if mesh not in duplicate_shadows and mesh not in attachments]
    if attachments:
        print('Kept %d bone-parented mesh attachment(s) separate during conversion.' % len(attachments))
    modifiers = [modifier for mesh in joining for modifier in mesh.modifiers
                 if modifier.type != 'ARMATURE']
    if any(modifier.type not in opt_in_types for modifier in modifiers) or (
            modifiers and not options['apply_geometry_modifiers']):
        print('Kept %d modifier(s) on %d mesh(es); skipped mesh join.' % (len(modifiers), len(meshes)))
        return meshes
    conflict, bindings = vrm_expressions.plan_mesh_join(armature, joining)
    destructive = sum(modifier.type == 'DECIMATE' for modifier in modifiers)
    if conflict or (bindings and destructive):
        reason = conflict or '%d decimation modifier(s) and %d expression binding(s)' % (destructive, len(bindings))
        print('Kept %d mesh(es) separate for VRM expressions: %s.' % (len(joining), reason))
        return meshes
    vertices, faces = _repair_geometry_counts(meshes)
    joined = Common.join_meshes(armature_name=armature.name, apply_transformations=False,
                                repair_shape_keys=options['shapekeys'], check_meshes=False,
                                exclude_meshes=(*duplicate_shadows, *attachments))
    if joined is not None:
        vrm_expressions.redirect_mesh_bindings(bindings, joined)
    current = Common.get_meshes_objects(armature_name=armature.name, check=False)
    after_vertices, after_faces = _repair_geometry_counts(current)
    print('Mesh join: %d → %d objects; vertices %+d, faces %+d.' %
          (len(meshes), len(current), after_vertices - vertices, after_faces - faces))
    return current


def _join_simple_meshes(armature, meshes, options, duplicate_shadows):
    """Reduce renderer count without consuming animated meshes or independently attached objects."""
    blocked = [mesh for mesh in meshes
               if mesh.parent_type == 'BONE' or mesh.animation_data or mesh.children or mesh.constraints
               or mesh.data.animation_data or (mesh.data.shape_keys and mesh.data.shape_keys.animation_data)]
    if blocked:
        print('Kept %d mesh object(s) separate; %d have independent attachments or animation data.' %
              (len(meshes), len(blocked)))
        return meshes
    return _join_repair_meshes(armature, meshes, options, duplicate_shadows)


def _repair_materials_and_binding(context, options, saved_data, verify_controls=False, locked_axes=False):
    """Repair materials and binding, optionally checking the IK/FK graph."""
    armature = Common.get_armature()
    if armature is None:
        return {'CANCELLED'}
    Common.set_active(armature)
    if armature.mode != 'OBJECT':
        Common.switch('OBJECT')
    meshes = Common.get_meshes_objects(armature_name=armature.name, check=False)
    if not meshes:
        return {'CANCELLED'}
    if verify_controls:
        from . import preserve_rig
        control_snapshot = preserve_rig.snapshot(armature)
    meshes, duplicate_shadows = _repair_shadow_objects(meshes, options)

    for mesh in meshes:
        Common.set_active(mesh)
        if options['materials']:
            Common.clean_material_names(mesh)
            Common.repair_materials(mesh)
        if options['shapekeys'] and Common.has_shapekeys(mesh):
            Common.sort_shape_keys(mesh.name)
            # This is the final sort, after name normalization. Persist exactly
            # what the next repair will see so its equality fast path can return.
            Common.save_shapekey_order(mesh.name, force=True)
        if options['uvs']:
            selective_repair.repair_invalid_uvs([mesh])
        # Keep original object parenting and modifier order. Add an Armature
        # modifier only when a parented mesh is otherwise unable to deform.
        if options['scope'] not in {'VRCHAT', 'VRM'} and mesh.parent == armature and not any(
                mod.type == 'ARMATURE' and mod.object == armature for mod in mesh.modifiers):
            modifier = mesh.modifiers.new('Armature', 'ARMATURE')
            modifier.object = armature
        if options['materials']:
            _repair_optional_faces(mesh, options)

    if options['simple_join_meshes']:
        meshes = _join_simple_meshes(armature, meshes, options, duplicate_shadows)
    Common.set_active(armature)
    if verify_controls:
        preserve_rig.finish(context, armature, control_snapshot,
                            attach_helpers=options['hierarchy'] and options['preserve_ik'])
        _finish_repair_axes(armature, options, locked_axes, automatic_only=True)
    Common.reset_context_scenes()
    if _uses_mmd_materials(options['model_type'], meshes):
        set_material_shading()
    else:
        _ensure_neutral_solid_shading()
    _restore_repair_view(saved_data, duplicate_shadows)
    return {'FINISHED'}


def _restore_animation_bindings(armature, meshes):
    """Restore only provable missing skin bindings because actions depend on rig and mesh state."""
    deform_names = {bone.name for bone in armature.data.bones if bone.use_deform}
    restored = 0
    for mesh in meshes:
        if mesh.parent != armature or mesh.parent_type != 'OBJECT':
            continue
        if any(modifier.type == 'ARMATURE' for modifier in mesh.modifiers):
            continue
        if not deform_names.intersection(Common.get_used_vertex_group_names(mesh)):
            continue
        modifier = mesh.modifiers.new('Armature', 'ARMATURE')
        modifier.object = armature
        restored += 1
    print('Restored %d missing armature binding(s) across %d mesh(es).' % (restored, len(meshes)))
    return restored


def _restore_helper_attachments(armature, snapshot, profile):
    """Use spatial reattachment only for MMD's duplicated joints; detached game weapons may rest beside a foot."""
    restored = Common.restore_orphan_bone_parents(armature, snapshot)
    if profile == 'MMD':
        Common.attach_aux_bones_to_nearest_joint(armature)
    else:
        bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
        parented = sum(bone.parent is not None for bone in bones)
        print('Kept %d parent link(s) on %s; skipped spatial helper reattachment.' % (parented, profile))
    return restored


def _names_only(options):
    """Prevent a rename-only custom selection from entering the legacy armature pipeline."""
    return options['scope'] == 'NAMES' or (
        options['scope'] == 'CUSTOM' and options['rename_bones']
        and not any(options[key] for key in (
            'weights', 'hierarchy', 'shapekeys', 'transforms', 'clean_objects', 'model_specific',
            'join_meshes', 'connect_bones', 'remove_zero_weight', 'uvs', 'materials',
            'separate_mmd_overlays', 'remove_duplicate_shadows', 'apply_geometry_modifiers',
        ))
    )


def _custom_components_only(options):
    """Keep names, UV and material selections out of conversion because combining local fixes must not rebuild a rig."""
    return options['scope'] == 'CUSTOM' and not any(options[key] for key in (
        'weights', 'hierarchy', 'shapekeys', 'transforms', 'clean_objects', 'model_specific',
        'join_meshes', 'connect_bones', 'remove_zero_weight', 'combine_mats',
        'separate_mmd_overlays', 'remove_duplicate_shadows', 'apply_geometry_modifiers',
    ))


def repair_route(options):
    """Share preset precedence with the panel so visible effects match the execution path."""
    scope = options['scope']
    if _names_only(options):
        return 'NAMES'
    if _custom_components_only(options):
        return 'COMPONENTS'
    if scope in {'TARGETED', 'SURFACE', 'VRCHAT', 'VRM', 'ANIMATION', 'AXES', 'DISPLAY_AXES', 'SIMPLE'}:
        return scope
    if options['preserve_ik'] or options['preserve_fk'] or options['preserve_constraints']:
        return 'PROTECTED'
    return 'LEGACY'


def repair_allows_automatic_axes(options):
    """Share axis/display eligibility with the UI so local component repairs cannot acquire extra rig edits."""
    route = repair_route(options)
    return route not in {'NAMES', 'SURFACE', 'DISPLAY_AXES', 'COMPONENTS'} and (
        options['armature_pipeline'] or route in {'VRCHAT', 'VRM', 'ANIMATION', 'AXES'})


def _unlock_repair_transforms(armature, options):
    """Unlock only conversion rigs; material and cleanup requests must retain an animator's channel locks."""
    if not options['armature_pipeline']:
        print('Kept object and pose locks on %d bone(s) during %s repair.' %
              (len(armature.pose.bones), options['scope']))
        return 0
    changed = 0
    for owner in (armature, *armature.pose.bones):
        for prop in ('lock_location', 'lock_rotation', 'lock_scale'):
            channels = getattr(owner, prop)
            changed += sum(channels)
            setattr(owner, prop, (False, False, False))
    print('Unlocked %d transform channel(s) for %s rig conversion.' % (changed, options['scope']))
    return changed


def _prepare_conversion_bone_display(armature, options):
    """Preserve local-repair controller visibility because hiding custom shapes makes usable IK/FK handles disappear."""
    if not options['armature_pipeline']:
        print('Kept bone display settings on %d bone(s) during %s repair.' %
              (len(armature.data.bones), options['scope']))
        return
    if version_2_79_or_older():
        armature.data.draw_type = 'OCTAHEDRAL'
        armature.draw_type = 'WIRE'
        armature.show_x_ray = True
        armature.layers[0] = True
    else:
        armature.data.display_type = 'OCTAHEDRAL'
        if armature.display_type == 'WIRE':
            armature.display_type = 'SOLID'
        armature.show_in_front = True
    armature.data.show_bone_custom_shapes = False
    print('Prepared conversion bone display on %d bone(s).' % len(armature.data.bones))


def _repair_selected_components(operator, armature, meshes, options):
    """Honor each local checkbox without adding bindings, deleting physics or changing animation controls."""
    if (options['materials'] or options['uvs']) and not meshes:
        operator.report({'WARNING'}, t('FixArmature.error.noMesh'))
        return {'CANCELLED'}
    renamed = selective_repair.repair_verified_names(armature, meshes, keep_authored_vrm=True) if options['rename_bones'] else 0
    uvs = selective_repair.repair_invalid_uvs(meshes) if options['uvs'] else 0
    materials = selective_repair.repair_verified_materials(meshes) if options['materials'] else 0
    print('Selected components: renamed %d joint(s), repaired %d UV component(s), %d material input(s); kept %d bone(s).'
          % (renamed, uvs, materials, len(armature.data.bones)))
    operator.report({'INFO'}, t('FixArmature.components.result') % (renamed, uvs, materials))
    return {'FINISHED'}


def _repair_selected_defects(operator, context, armature, meshes, route):
    """Keep object transforms, normal skin and authored control graphs in their original state."""
    if route == 'SURFACE':
        if not meshes:
            operator.report({'WARNING'}, t('FixArmature.error.noMesh'))
            return {'CANCELLED'}
        uv_count = selective_repair.repair_invalid_uvs(meshes)
        material_count = selective_repair.repair_verified_materials(meshes)
        operator.report({'INFO'}, t('FixArmature.surface.result') % (material_count, uv_count))
        return {'FINISHED'}

    renamed = selective_repair.repair_verified_names(armature, meshes, keep_authored_vrm=route != 'NAMES')
    if route == 'NAMES':
        operator.report({'INFO'}, t('FixArmature.names.result') % renamed)
        return {'FINISHED'}

    binding_count = _restore_animation_bindings(armature, meshes)
    uv_count = selective_repair.repair_invalid_uvs(meshes)
    material_count = selective_repair.repair_verified_materials(meshes)
    removed_physics = mmd_physics.remove_model_physics(context, armature)
    operator.report({'INFO'}, t('FixArmature.targeted.result') %
                    (renamed, binding_count, uv_count, material_count, int(removed_physics)))
    return {'FINISHED'}


def _repair_target_mode(operator, context, armature, meshes, options, saved_data, locked_axes):
    """Keep target-specific work out of the generic path that rewrites control bones and weights."""
    scope = options['scope']
    if scope == 'ANIMATION':
        restored = _restore_animation_bindings(armature, meshes)
        from .animation_workflow import prepare
        prepare(armature, generate_controls=context.scene.repair_generate_animation_controls)
        operator.report({'INFO'}, t('FixArmature.animation.result') % restored)
        return {'FINISHED'}
    if scope == 'VRM':
        status, counts = vrm_setup.configure_humanoid(armature)
        if status != {'FINISHED'}:
            return status
        assigned, required, fingers = counts
        print('Configured %d VRM bone mapping(s), restored %d required joint(s) and %d finger root(s).'
              % (assigned, required, fingers))

    _restore_animation_bindings(armature, meshes)
    result = _repair_materials_and_binding(context, options, saved_data)
    if result != {'FINISHED'}:
        return result
    _finish_repair_axes(armature, options, locked_axes, automatic_only=True)
    if scope == 'VRM':
        errors = vrm_setup.humanoid_errors(armature)
        for message in errors:
            print('VRM Humanoid: ' + message)
        if errors:
            operator.report({'WARNING'}, t('FixArmature.vrm.incomplete') % (assigned, len(errors)))
        else:
            operator.report({'INFO'}, t('FixArmature.vrm.result') % assigned)
    else:
        operator.report({'INFO'}, t('FixArmature.vrchat.result') % len(meshes))
    return {'FINISHED'}


def _allows_automatic_control_display(armature):
    """Keep an authored control rig's deliberate display because adding shapes to its hidden deform layer breaks its layout."""
    if 'cats_animation_controls' in armature:
        return True
    authored = sum(bool(p.custom_shape and not p.custom_shape.get('cats_visual_bone_axis')
                        and not p.custom_shape.get('cats_animation_shape')) for p in armature.pose.bones)
    if authored and bone_axis_repair.has_authored_pose(armature):
        print('Automatic display: preserved %d authored handle shape(s); added 0 deform-bone shape(s).' % authored)
        return False
    return True


@register_wrap
class FixArmature(bpy.types.Operator):
    bl_idname = 'cats_armature.fix'
    bl_label = t('FixArmature.label')
    bl_description = t('FixArmature.desc')

    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    @classmethod
    def poll(cls, context):
        if not Common.get_armature():
            return False

        if len(Common.get_armature_objects()) == 0:
            return False

        return True

    def execute(self, context):
        """Run display post-processing after every successful game-rig repair so preserved bind axes stay usable."""
        armature = Common.get_armature()
        options = _repair_options_from_scene(context.scene)
        if options['scope'] == 'ANIMATION':
            # Keep saved scenes/scripts compatible while the visible feature
            # and implementation live in the independent animation workflow.
            from .animation_workflow import run
            return run(self,context)
        route = repair_route(options)
        if ('cats_animation_controls' in armature and
                (options['scope'] == 'SIMPLE' or (route == 'LEGACY' and options['armature_pipeline']))):
            # Destructive conversion presets own control removal. Leaving the
            # generator manifest after their bone deletions creates stale UI
            # handles and dangling switch targets on the next mode change.
            from .animation_controls import remove
            remove(armature)
        meshes = Common.get_meshes_objects(armature_name=armature.name, check=False)
        profile = model_profile.resolve_profile(options['model_type'], armature, meshes)[0]
        if route == 'LEGACY' and options['armature_pipeline']:
            from . import bone_attachments
            with bone_attachments.conversion_state(armature) as attachments:
                result = self._execute_repair(context)
                if result == {'FINISHED'}:
                    bone_attachments.restore(Common.get_armature(),attachments)
        else:
            result = self._execute_repair(context)
        if (result == {'FINISHED'} and profile == 'FBX_XPS'
                and repair_allows_automatic_axes(options)
                and context.scene.repair_blender_bone_display
                and _allows_automatic_control_display(Common.get_armature())):
            armature = Common.get_armature()
            Common.set_active(armature)
            if armature.mode == 'EDIT':
                Common.switch('OBJECT')
            changed, checked = bone_axis_display.update(armature)
            print('Automatic game-rig display: aligned %d/%d bone shape(s).' % (changed, checked))
            if changed:
                Common.switch('POSE')
        return result

    def _execute_repair(self, context):
        """Keep preset execution intact while the public entry owns shared display completion."""
        # Todo: Remove this
        # armature = Common.get_armature()
        # Common.switch('EDIT')
        #
        # for bone in armature.data.edit_bones:
        #     bone.tail = bone.head
        #     bone.tail[2] += 0.1
        #
        # Common.switch('OBJECT')
        #
        #
        # return {'FINISHED'}

        saved_data = Common.SavedData()

        armature = Common.get_armature()
        model_meshes = [mesh for mesh in Common.get_meshes_objects(armature_name=armature.name, check=False)
                        if not mmd_physics.is_physics_object(mesh)]
        repair_options = _repair_options_from_scene(context.scene)
        requested = repair_options['model_type']
        repair_options['model_type'], evidence = model_profile.resolve_profile(requested, armature, model_meshes)
        print('Model profile: %s -> %s (%s).' % (requested, repair_options['model_type'], evidence))
        scope = repair_options['scope']
        route = repair_route(repair_options)
        print('Repair mode: %s; execution path: %s.' % (scope, route))
        if route == 'COMPONENTS':
            if armature.mode == 'EDIT':
                self.report({'WARNING'}, t('FixArmature.target.object_mode'))
                return {'CANCELLED'}
            return _repair_selected_components(self, armature, model_meshes, repair_options)
        if route == 'DISPLAY_AXES':
            if armature.mode == 'EDIT':
                self.report({'WARNING'}, t('FixArmature.target.object_mode'))
                return {'CANCELLED'}
            clear = context.scene.repair_clear_axis_display
            changed, tested = bone_axis_display.update(armature, clear=clear)
            if changed and not clear and armature.mode != 'POSE':
                Common.set_active(armature)
                Common.switch('POSE')
            self.report({'INFO'}, t('FixArmature.display_axes.clear' if clear else
                                    'FixArmature.display_axes.result') % (changed, tested))
            return {'FINISHED'}
        if route in {'TARGETED', 'NAMES', 'SURFACE'}:
            if armature.mode == 'EDIT':
                self.report({'WARNING'}, t('FixArmature.target.object_mode'))
                return {'CANCELLED'}
            return _repair_selected_defects(self, context, armature, model_meshes, route)
        target_mode = route in {'VRCHAT', 'VRM', 'ANIMATION'}
        if target_mode and (armature.mode == 'EDIT' or (scope == 'VRM' and armature.mode != 'OBJECT')):
            self.report({'WARNING'}, t('FixArmature.target.object_mode'))
            return {'CANCELLED'}
        if scope == 'VRM' and not hasattr(armature.data, 'vrm_addon_extension'):
            self.report({'WARNING'}, t('ConfigureVRMHumanoid.missing_addon'))
            return {'CANCELLED'}
        if target_mode:
            from .rig_hierarchy import require_target_hierarchy
            if not require_target_hierarchy(self,armature,repair_options['model_type']):
                return {'CANCELLED'}
        is_vrm = repair_options['model_type'] == 'VRM'
        authored_vrm_humanoid = is_vrm and bool(model_profile.vrm_humanoid_assignments(armature.data))
        loose_vrm_meshes = [
            mesh for mesh in Common.get_meshes_objects(mode=2, check=False)
            if mesh.parent is None and mesh.name.endswith(('.baked', '.baked0'))
            and not any(mod.type == 'ARMATURE' and mod.object is not None for mod in mesh.modifiers)
        ] if is_vrm and len(Common.get_armature_objects()) == 1 else []
        if not model_meshes and scope != 'ANIMATION' and (target_mode or not loose_vrm_meshes):
            if target_mode:
                self.report({'WARNING'}, t('FixArmature.error.noMesh'))
                return {'CANCELLED'}
            Common.show_error(3.8, t('FixArmature.error.noMesh'))
            return {'CANCELLED'}

        removed_physics = mmd_physics.remove_model_physics(context, armature)
        clear_vrm_physics = is_vrm and (scope == 'CLEANUP' or (scope == 'FULL' and route == 'LEGACY') or
                                       (scope == 'VRM' and context.scene.repair_clear_vrm_physics))
        if clear_vrm_physics:
            vrm_physics.remove(armature, model_meshes)
        locked_axes = repair_options['model_type'] == 'FBX_XPS' and bone_axis_repair.has_authored_pose(armature)
        if target_mode:
            result = _repair_target_mode(
                self, context, armature, model_meshes, repair_options, saved_data, locked_axes)
            if removed_physics and result == {'CANCELLED'}:
                self.report({'WARNING'}, t('FixArmature.mmd.physics_only'))
                return {'FINISHED'}
            return result

        print('\nFixing Model:\n')

        if route == 'AXES':
            armature = Common.get_armature()
            if bone_axis_repair.has_authored_pose(armature):
                print('Axis repair: 0 bones changed; the rig has constraints, animation or a pose.')
                self.report({'WARNING'}, t('FixArmature.axes.protected'))
                if removed_physics:
                    self.report({'INFO'}, t('FixArmature.mmd.physics_only'))
                    return {'FINISHED'}
                return {'CANCELLED'}
            changed, tested = _align_repair_axes(armature, repair_options['model_type'])
            self.report({'INFO'}, t('FixArmature.axes.result') % (changed, tested))
            return {'FINISHED'}
        if route == 'SIMPLE':
            result = _repair_materials_and_binding(context, repair_options, saved_data)
            if result == {'FINISHED'}:
                from .simple_skeleton import simplify_skeleton
                count, merged = simplify_skeleton(armature)
                _finish_repair_axes(armature, repair_options, locked_axes, automatic_only=True)
                self.report({'INFO'}, 'Simple skeleton: merged %d bones and %d vertex groups' % (count, merged))
            return result
        if route == 'PROTECTED':
            result = _repair_materials_and_binding(
                context, repair_options, saved_data, verify_controls=True, locked_axes=locked_axes)
            if result == {'FINISHED'}:
                self.report({'INFO'}, t('FixArmature.fixedSuccess'))
            return result
        protection_kwargs = _repair_protection_kwargs(repair_options)
        wm = bpy.context.window_manager
        armature = Common.set_default_stage()

        # Remember the hierarchy as it is now: deleted helper bones (the MMD "D"/dummy twins) take
        # the correct parent of their children with them, so the children can be re-attached to the
        # joint their parent represented once the repair is done.
        bone_hierarchy = Common.snapshot_bone_hierarchy(armature)
        # Check if bone matrix == world matrix, important for xps models
        x_cord, y_cord, z_cord, fbx = Common.get_bone_orientations(armature)

        # Add rename bones to reweight bones
        temp_rename_bones = copy.deepcopy(Bones.bone_rename)
        temp_reweight_bones = copy.deepcopy(Bones.bone_reweight)
        temp_list_reweight_bones = copy.deepcopy(Bones.bone_list_weight)
        temp_list_reparent_bones = copy.deepcopy(Bones.bone_list_parenting)

        for key, value in Bones.bone_rename_fingers.items():
            temp_rename_bones[key] = value

        for key, value in temp_rename_bones.items():
            if key == 'Spine':
                continue
            list = temp_reweight_bones.get(key)
            if not list:
                temp_reweight_bones[key] = value
            else:
                for name in value:
                    if name not in list:
                        temp_reweight_bones.get(key).append(name)

        # Count objects for loading bar
        steps = 0
        for key, value in temp_rename_bones.items():
            if '\\Left' in key or '\\L' in key:
                steps += 2 * len(value)
            else:
                steps += len(value)
        for key, value in temp_reweight_bones.items():
            if '\\Left' in key or '\\L' in key:
                steps += 2 * len(value)
            else:
                steps += len(value)
        steps += len(temp_list_reweight_bones)  # + len(Bones.bone_list_parenting)

        # Get Double Entries
        print('DOUBLE ENTRIES:')
        print('RENAME:')
        list = []
        for key, value in temp_rename_bones.items():
            for name in value:
                if name.lower() not in list:
                    list.append(name.lower())
                else:
                    print(key + " | " + name)
        print('REWEIGHT:')
        list = []
        for key, value in temp_reweight_bones.items():
            for name in value:
                if name.lower() not in list:
                    list.append(name.lower())
                else:
                    print(key + " | " + name)
        print('DOUBLES END')

        # Check if model is mmd model
        if repair_options['model_specific'] and mmd_tools_installed and repair_options['model_type'] == 'MMD':
            mmd_root = None
            try:
                mmd_root = armature.parent.mmd_root
            except AttributeError:
                pass

            # Perform mmd specific operations
            if mmd_root:

                # Keep the imported MMD toon and sphere texture controls. Turning
                # them off changes every material's shader factors and makes
                # dark regions of PMX models render nearly black.

                # Convert mmd bone morphs into shape keys
                if hasattr(mmd_root, 'bone_morphs') and len(mmd_root.bone_morphs) > 0:

                    current_step = 0
                    wm.progress_begin(current_step, len(mmd_root.bone_morphs))

                    armature.data.pose_position = 'POSE'
                    for index, morph in enumerate(mmd_root.bone_morphs):
                        current_step += 1
                        wm.progress_update(current_step)

                        armature.parent.mmd_root.active_morph = index
                        Morph.ViewBoneMorph.execute(None, context)

                        mesh = Common.get_meshes_objects()[0]
                        Common.set_active(mesh)

                        mod = mesh.modifiers.new(morph.name, 'ARMATURE')
                        mod.object = armature
                        Common.apply_modifier(mod, as_shapekey=True)
                    wm.progress_end()

        # Perform source engine specific operations
        # Check if model is source engine model
        source_engine = repair_options['model_type'] == 'SOURCE'
        # Remove unused animation data
        if source_engine and repair_options['model_specific'] and armature.animation_data and armature.animation_data.action and armature.animation_data.action.name == 'ragdoll':
            armature.animation_data_clear()

        # Delete unused VTA mesh
        if source_engine and repair_options['clean_objects'] and repair_options['model_specific']:
            for mesh in Common.get_meshes_objects(mode=1):
                if mesh.name == 'VTA vertices':
                    Common.delete_hierarchy(mesh)
                    break

        if repair_options['clean_objects'] and source_engine:
            # Delete unused physics meshes (like rigidbodies)
            for mesh in Common.get_meshes_objects():
                if len(Common.get_meshes_objects()) == 1:
                    break
                if mesh.name.endswith(('_physics', '_lod1', '_lod2', '_lod3', '_lod4', '_lod5', '_lod6')):
                    Common.delete_hierarchy(mesh)

        # Reset to default
        armature = Common.set_default_stage()

        # Find 3D view
        view_area = None
        for area in getattr(bpy.context.screen, 'areas', []) if bpy.context.screen else []:
            if area.type == 'VIEW_3D':
                view_area = area.spaces[0]
                break

        if view_area:
            try:
                view_area.clip_start = 0.01
                view_area.clip_end = 300
            except (AttributeError, TypeError):
                pass

        _prepare_conversion_bone_display(armature, repair_options)
        if version_2_79_or_older():
            # Disable backface culling
            try:
                area = next(area for area in bpy.context.screen.areas if area.type == 'VIEW_3D')
                space = next(space for space in area.spaces if space.type == 'VIEW_3D')
                space.show_backface_culling = True  # set the viewport shading
            except (AttributeError, StopIteration, TypeError):
                pass
        else:
            # context.space_data.overlay.show_transparent_bones = True
            if view_area:
                try:
                    view_area.shading.show_backface_culling = True
                except (AttributeError, TypeError):
                    pass

            # Set the Color Management View Transform to "Standard" instead of the Blender default "Filmic"
            try:
                context.scene.view_settings.view_transform = 'Standard'
            except TypeError:
                print('Color Management View Transform "Standard" not found!')

        # Remove objects from different layers and things that are not meshes
        get_current_layers = []
        if hasattr(bpy.context.scene, 'layers'):
            for i, layer in enumerate(bpy.context.scene.layers):
                if layer:
                    get_current_layers.append(i)

        if repair_options['clean_objects'] and not is_vrm and len(armature.children) > 1:
            for child in armature.children:
                for child2 in child.children:
                    if child2.type != 'MESH':
                        Common.delete(child2)
                        continue
                    in_layer = False
                    if hasattr(child2, 'layers'):
                        for i in get_current_layers:
                            if child2.layers[i]:
                                in_layer = True
                    else:
                        in_layer = True
                    if not in_layer:
                        Common.delete(child2)

                if child.type != 'MESH':
                    Common.delete(child)
                    continue
                in_layer = False
                if hasattr(child, 'layers'):
                    for i in get_current_layers:
                        if child.layers[i]:
                            in_layer = True
                else:
                    in_layer = True
                if not in_layer and hasattr(bpy.context.scene, 'layers'):
                    Common.delete(child)

        _unlock_repair_transforms(armature, repair_options)

        # Remove empty mmd object and unused objects
        if repair_options['clean_objects']:
            Common.remove_empty()
            Common.remove_unused_objects()

        # Fix VRM meshes being outside of the armature
        if loose_vrm_meshes and repair_options['model_specific'] and repair_options['hierarchy']:
            for mesh in loose_vrm_meshes:
                world = mesh.matrix_world.copy()
                mesh.parent = armature
                mesh.matrix_world = world
            print('Re-attached %d loose VRM mesh(es).' % len(loose_vrm_meshes))

        # Check if weird FBX model
        print('CHECK TRANSFORMS:', armature.scale[0], armature.scale[1], armature.scale[2])
        if repair_options['transforms'] and repair_options['model_type'] == 'FBX_XPS' \
                and round(armature.scale[0], 2) == 0.01 \
                and round(armature.scale[1], 2) == 0.01 \
                and round(armature.scale[2], 2) == 0.01:

            # Delete keyframes
            Common.set_active(armature)
            armature.animation_data_clear()
            for mesh in Common.get_meshes_objects():
                mesh.animation_data_clear()

        # Fixes bones disappearing, prevents bones from having their tail and head at the exact same position
        if repair_options['transforms'] or repair_options['hierarchy']:
            Common.fix_zero_length_bones(armature, x_cord, y_cord, z_cord)

        # Combines same materials
        if repair_options['materials'] and repair_options['combine_mats']:
            print("材质修复")
            bpy.ops.cats_material.combine_mats()

        # Apply transforms of this model
        if repair_options['transforms']:
            Common.apply_transforms()

        meshes = Common.get_meshes_objects(armature_name=armature.name, check=False)
        meshes, duplicate_shadows = _repair_shadow_objects(meshes, repair_options)

        # Puts all meshes into a list and joins them if selected
        if repair_options['join_meshes']:
            meshes = _join_repair_meshes(armature, meshes, repair_options, duplicate_shadows)

        protected_shapes = vrm_expressions.protected_shape_names(armature, meshes) if repair_options['shapekeys'] else {}
        if protected_shapes:
            print('Kept %d VRM expression target or relative base name(s) on %d mesh(es).'
                  % (sum(map(len, protected_shapes.values())), len(protected_shapes)))
        fixed_uv_coords = 0
        for mesh in meshes:
            Common.unselect_all()
            Common.set_active(mesh)
            keep_shape_names = protected_shapes.get(mesh.name, ())

            # Unlock all mesh transforms
            for i in range(0, 3):
                mesh.lock_location[i] = False
                mesh.lock_rotation[i] = False
                mesh.lock_scale[i] = False

            # Set layer of mesh to 0
            if hasattr(mesh, 'layers'):
                mesh.layers[0] = True

            # Fix Source Shapekeys
            if repair_options['model_specific'] and repair_options['shapekeys'] and source_engine and Common.has_shapekeys(mesh):
                basis = mesh.data.shape_keys.key_blocks[0]
                if basis.name not in keep_shape_names:
                    basis.name = "Basis"

            # Fix VRM shapekeys
            if repair_options['model_specific'] and repair_options['shapekeys'] and is_vrm and Common.has_shapekeys(mesh):
                shapekeys = mesh.data.shape_keys.key_blocks
                for shapekey in shapekeys:
                    if shapekey.name not in keep_shape_names:
                        shapekey.name = shapekey.name.replace('_', ' ').replace('Face.M F00 000 Fcl ', '').replace('Face.M F00 000 00 Fcl ', '')

                # Sort shapekeys in categories
                shapekey_order = []
                for categorie in ['MTH', 'EYE', 'BRW', 'ALL', 'HA']:
                    for shapekey in shapekeys:
                        if shapekey.name.startswith(categorie):
                            shapekey_order.append(shapekey.name)

                Common.sort_shape_keys(mesh.name, shapekey_order)

            # Remove empty shape keys and then save the shape key order
            if repair_options['shapekeys']:
                Common.clean_shapekeys(mesh, protected_names=keep_shape_names)
                Common.save_shapekey_order(mesh.name)

            # Clean material names. Combining mats would do this too
            if repair_options['materials']:
                Common.clean_material_names(mesh)

            # If all materials are transparent, make them visible. Also set transparency always to Z-Transparency
            if repair_options['materials'] and version_2_79_or_older():
                all_transparent = True
                for mat_slot in mesh.material_slots:
                    mat_slot.material.transparency_method = 'Z_TRANSPARENCY'
                    if mat_slot.material.alpha > 0:
                        all_transparent = False
                if all_transparent:
                    for mat_slot in mesh.material_slots:
                        mat_slot.material.alpha = 1
            elif repair_options['materials']:
                Common.repair_materials(mesh)

            # Reorders vrc shape keys to the correct order
            if repair_options['shapekeys']:
                Common.sort_shape_keys(mesh.name)

            # Fix all shape key names of half jp chars
            if repair_options['shapekeys'] and Common.has_shapekeys(mesh):
                for shapekey in mesh.data.shape_keys.key_blocks:
                    if shapekey.name not in keep_shape_names:
                        shapekey.name = Translate.fix_jp_chars(shapekey.name)
                Common.save_shapekey_order(mesh.name, force=True)

            # Fix faulty UV coordinates
            if repair_options['uvs']:
                fixed_uv_coords += selective_repair.repair_invalid_uvs([mesh])

            if repair_options['materials']:
                _repair_optional_faces(mesh, repair_options)

        if not repair_options['armature_pipeline']:
            _finish_repair_axes(armature, repair_options, locked_axes, automatic_only=True)
            Common.reset_context_scenes()
            if _uses_mmd_materials(repair_options['model_type'], meshes):
                set_material_shading()
            else:
                _ensure_neutral_solid_shading()
            if fixed_uv_coords:
                _restore_repair_view(saved_data, duplicate_shadows)
                Common.show_error(6.2, [t('FixArmature.error.faultyUV1', uvcoord=str(fixed_uv_coords)),
                                          t('FixArmature.error.faultyUV2'),
                                          t('FixArmature.error.faultyUV3')])
                return {'FINISHED'}
            _restore_repair_view(saved_data, duplicate_shadows)
            self.report({'INFO'}, t('FixArmature.fixedSuccess'))
            return {'FINISHED'}

        # Translate bones and unhide them all
        to_translate = []
        for bone in armature.data.bones:
            bone.hide = False
            name = _safe_edit_bone_name(bone)
            if name is None:
                continue
            to_translate.append(name)
        Translate.update_dictionary(to_translate)
        for bone in armature.data.bones:
            name = _safe_edit_bone_name(bone)
            if name is None:
                continue
            bone.name, translated = Translate.translate(name)

        # Armature should be selected
        Common.set_default_stage()
        Common.unselect_all()
        Common.set_active(armature)

        # Reset pose position
        Common.switch('POSE')
        bpy.ops.pose.rot_clear()
        bpy.ops.pose.scale_clear()
        bpy.ops.pose.transforms_clear()

        # Enter edit mode
        Common.switch('EDIT')

        # Show all hidden verts and faces
        if bpy.ops.mesh.reveal.poll():
            bpy.ops.mesh.reveal()

        # Remove Bone Groups
        armature.data.collections_all

        # Keep original rig constraints so IK/FK and helper controls remain usable after fixing.

        # Model should be in rest position
        # armature.data.pose_position = 'REST'

        # Count steps for loading bar again and reset the layers
        steps += len(armature.data.edit_bones)
        for bone in armature.data.edit_bones:
            if bone.name in Bones.bone_list or bone.name.startswith(tuple(Bones.bone_list_with)):
                if bone.parent is not None:
                    steps += 1
                else:
                    steps -= 1
            target_collection_index = 0
            collections = armature.data.collections_all
            if target_collection_index < len(collections):
                collections[target_collection_index].assign(bone)

        # Start loading bar
        current_step = 0
        wm.progress_begin(current_step, steps)

        # List of chars to replace if they are at the start of a bone name
        starts_with = [
            ('_', ''),
            ('ValveBiped_', ''),
            ('Valvebiped_', ''),
            ('Bip1_', 'Bip_'),
            ('Bip01_', 'Bip_'),
            ('Bip001_', 'Bip_'),
            ('Bip01', ''),
            ('Bip02_', 'Bip_'),
            ('Character1_', ''),
            ('HLP_', ''),
            ('JD_', ''),
            ('JU_', ''),
            ('Armature|', ''),
            ('Bone_', ''),
            ('C_', ''),
            ('Cf_S_', ''),
            ('Cf_J_', ''),
            ('G_', ''),
            ('Joint_', ''),
            ('Def_C_', ''),
            ('Def_', ''),
            ('DEF_', ''),
            ('Chr_', ''),
            ('Chr_', ''),
            ('B_', ''),
        ]
        # List of chars to replace if they are at the end of a bone name
        ends_with = [
            ('_Bone', ''),
            ('_Bn', ''),
            ('_Le', '_L'),
            ('_Ri', '_R'),
            ('_', ''),
        ]
        # List of chars to replace
        replaces = [
            (' ', '_'),
            ('-', '_'),
            ('.', '_'),
            (':', '_'),
            ('____', '_'),
            ('___', '_'),
            ('__', '_'),
            ('_Le_', '_L_'),
            ('_Ri_', '_R_'),
            ('LEFT', 'Left'),
            ('RIGHT', 'Right'),
        ]

        # Standardize names
        Common.rename_biped_bones(armature)
        # "Head 1" / "Head_1" / "Head.001" are the Head bone of the model - without this the
        # standard hierarchy pass cannot find it at all
        Common.normalize_standard_bone_suffixes(armature)
        # Rigs that stack helpers on a joint can end up without "Left elbow" / "Left leg" - the
        # chain knows where they are
        Common.rescue_limb_chain_names(armature)

        for bone in armature.data.edit_bones:
            current_step += 1
            wm.progress_update(current_step)

            name = _safe_edit_bone_name(bone)
            if name is None:
                continue

            # Always uppercase at the start and after an underscore
            upper_name = ''
            for i, s in enumerate(name.split('_')):
                if i != 0:
                    upper_name += '_'
                upper_name += s[:1].upper() + s[1:]
            name = upper_name

            # Replace all the things!
            for replacement in replaces:
                name = name.replace(replacement[0], replacement[1])

            # Replace if name starts with specified chars
            for replacement in starts_with:
                if name.startswith(replacement[0]):
                    name = replacement[1] + name[len(replacement[0]):]

            # Replace if name ends with specified chars
            for replacement in ends_with:
                if name.endswith(replacement[0]):
                    name = name[:-len(replacement[0])] + replacement[1]

            # Remove digits from the start ("3_UpperArm" -> "UpperArm"). Only the leading number may
            # go: glTF/VRM skeletons are full of names like "7.joint_HipMaster", where the previous
            # code kept just the second chunk and collapsed every bone into "joint" (the whole rig
            # then ended up as joint_001, joint_002, ...).
            name_split = name.split('_')
            if len(name_split) > 1 and name_split[0].isdigit():
                name = '_'.join(name_split[1:])

            # A generic prefix like "joint_" carries no information ("joint_Neck" is the neck), so it
            # is dropped - but never when nothing meaningful would be left.
            for generic in ('joint_', 'Joint_', 'JOINT_', 'node_', 'Node_', 'object_', 'Object_'):
                if name.startswith(generic) and len(name) > len(generic):
                    name = name[len(generic):]

            # "!" is an exporter marker (deform/IK), not part of the name
            while name.startswith('!'):
                name = name[1:]

            # Specific condition
            name_split = name.split('"')
            if len(name_split) > 3:
                name = name_split[1]

            # Another specific condition
            if ':' in name:
                for i, split in enumerate(name.split(':')):
                    if i == 0:
                        name = ''
                    else:
                        name += split

            # Remove S0 from the end
            if name[-2:] == 'S0':
                name = name[:-2]

            if name[-4:] == '_Jnt':
                name = name[:-4]

            Common.rename_bone_preserve_weights(bone, name, armature=armature)

        # Add conflicting bone names to new list
        conflicting_bones = []
        for names in Bones.bone_list_conflicting_names:
            if '\\Left' not in names[1] and '\\L' not in names[1]:
                conflicting_bones.append(names)
                continue

            names0 = []
            name1 = ''
            name2 = ''
            for name0 in names[0]:
                names0.append(name0.replace('\\Left', 'Left').replace('\\left', 'left').replace('\\L', 'L').replace('\\l', 'l'))
            if '\\Left' in names[1] or '\\L' in names[1]:
                name1 = names[1].replace('\\Left', 'Left').replace('\\left', 'left').replace('\\L', 'L').replace('\\l', 'l')
            if '\\Left' in names[2] or '\\L' in names[2]:
                name2 = names[2].replace('\\Left', 'Left').replace('\\left', 'left').replace('\\L', 'L').replace('\\l', 'l')
            conflicting_bones.append((names0, name1, name2))

            for name0 in names[0]:
                names0.append(name0.replace('\\Left', 'Right').replace('\\left', 'right').replace('\\L', 'R').replace('\\l', 'r'))
            if '\\Left' in names[1] or '\\L' in names[1]:
                name1 = names[1].replace('\\Left', 'Right').replace('\\left', 'right').replace('\\L', 'R').replace('\\l', 'r')
            if '\\Left' in names[2] or '\\L' in names[2]:
                name2 = names[2].replace('\\Left', 'Right').replace('\\left', 'right').replace('\\L', 'R').replace('\\l', 'r')
            conflicting_bones.append((names0, name1, name2))

        # Resolve conflicting bone names
        for names in conflicting_bones:

            # Search for bone in armature
            bone = None
            for bone_tmp in armature.data.edit_bones:
                if bone_tmp.name.lower() == names[1].lower():
                    bone = bone_tmp
                    break

            # Cancel if bone was not found
            if not bone:
                continue

            # Search for all the required bones
            found_all = True
            for name in names[0]:
                found = False
                for bone_tmp in armature.data.edit_bones:
                    if bone_tmp.name.lower() == name.lower():
                        found = True
                        break
                if not found:
                    found_all = False
                    break

            # Rename only if all required bones are found
            if found_all:
                Common.rename_bone_preserve_weights(bone, names[2], armature=armature)

        # Standardize bone names again (new duplicate bones have ".001" in it)
        for bone in armature.data.edit_bones:
            name = _safe_edit_bone_name(bone)
            if name is None:
                continue
            try:
                Common.rename_bone_preserve_weights(bone, name.replace('.', '_'), armature=armature)
            except UnicodeDecodeError:
                continue

        # Rename all the bones
        spines = []
        spine_parts = []
        for bone_new, bones_old in temp_rename_bones.items():
            if '\\Left' in bone_new or '\\L' in bone_new:
                bones = [[bone_new.replace('\\Left', 'Left').replace('\\left', 'left').replace('\\L', 'L').replace('\\l', 'l'), ''],
                         [bone_new.replace('\\Left', 'Right').replace('\\left', 'right').replace('\\L', 'R').replace('\\l', 'r'), '']]
            else:
                bones = [[bone_new, '']]
            for bone_old in bones_old:
                if '\\Left' in bone_new or '\\L' in bone_new:
                    bones[0][1] = bone_old.replace('\\Left', 'Left').replace('\\left', 'left').replace('\\L', 'L').replace('\\l', 'l')
                    bones[1][1] = bone_old.replace('\\Left', 'Right').replace('\\left', 'right').replace('\\L', 'R').replace('\\l', 'r')
                else:
                    bones[0][1] = bone_old

                for bone in bones:  # bone[0] = new name, bone[1] = old name
                    current_step += 1
                    wm.progress_update(current_step)

                    # Seach for bone in armature
                    bone_final = None
                    for bone_tmp in armature.data.edit_bones:
                        if bone_tmp.name.lower() == bone[1].lower():
                            bone_final = bone_tmp
                            break

                    # Cancel if bone was not found
                    if not bone_final:
                        continue

                    # If spine bone, then don't rename for now, and ignore spines with no children
                    if bone_new == 'Spine':
                        if len(bone_final.children) > 0:
                            spines.append(bone_final.name)
                        else:
                            spine_parts.append(bone_final.name)
                        continue

                    # Rename the bone
                    if bone[0] not in armature.data.edit_bones:
                        # print(bone_final.name, '>', bone[0])
                        Common.rename_bone_preserve_weights(bone_final, bone[0], armature=armature)

        # Check if it is a mixamo model
        mixamo = False
        for bone in armature.data.edit_bones:
            if not mixamo and 'Mixamo' in bone.name:
                mixamo = True
                break

        # Rename bones which don't have a side and try to detect it automatically
        for key, value in Bones.bone_list_rename_unknown_side.items():
            for bone in armature.data.edit_bones:
                parent = bone.parent
                if parent is None:
                    continue
                if parent.name == key or parent.name == key.lower():
                    if 'right' in bone.name.lower():
                        Common.rename_bone_preserve_weights(parent, 'Right ' + value, armature=armature)
                        break
                    elif 'left' in bone.name.lower():
                        Common.rename_bone_preserve_weights(parent, 'Left ' + value, armature=armature)
                        break

                parent = parent.parent
                if parent is None:
                    continue
                if parent.name == key or parent.name == key.lower():
                    if 'right' in bone.name.lower():
                        Common.rename_bone_preserve_weights(parent, 'Right ' + value, armature=armature)
                        break
                    elif 'left' in bone.name.lower():
                        Common.rename_bone_preserve_weights(parent, 'Left ' + value, armature=armature)
                        break

        protected_control_bones = Common.get_ik_fk_control_bone_names(armature, **protection_kwargs)
        protected_control_parents = Common.snapshot_bone_parenting(armature, protected_control_bones)

        # Disconnect before reparenting so Blender cannot snap heads to old tails.
        # The original roll is part of the rig's local rotation frame.
        for bone in armature.data.edit_bones:
            if bone.name in Bones.bone_list or bone.name.startswith(tuple(Bones.bone_list_with)):
                if _is_protected_repair_bone(bone.name, protected_control_bones, protection_kwargs):
                    bone.use_connect = False
                    continue
                if bone.parent:
                    temp_list_reweight_bones[bone.name] = bone.parent.name
                elif 'Hips' in armature.data.edit_bones and bone.name != 'Hips':
                    # A root control bone (MMD's ControlNode for example) has no parent whose
                    # weight it could be merged into. Removing it here would leave every mesh that
                    # is bound to it with a vertex group that has no bone left (the vertices keep
                    # their weight but stop following the model), so merge its weight into Hips -
                    # which is where the rest of the control cluster ends up anyway.
                    temp_list_reweight_bones[bone.name] = 'Hips'
                else:
                    # The later weight audit can remove this root if it has no skin.
                    bone.use_connect = False
            else:
                bone.use_connect = False

        # Make Hips top parent and reparent other top bones to hips
        if 'Hips' in armature.data.edit_bones:
            hips = armature.data.edit_bones.get('Hips')
            hips.parent = None
            for bone in armature.data.edit_bones:
                if _is_protected_repair_bone(bone.name, protected_control_bones, protection_kwargs):
                    continue
                if bone != hips and bone.parent is None:
                    bone.parent = hips

        # == FIXING OF SPECIAL BONE CASES ==

        # Fix all spines!
        spine_count = len(spines)

        # Fix spines from armatures with no upper body (like skirts)
        if len(spine_parts) == 1 and not armature.data.edit_bones.get('Neck'):
            if spine_count == 0:
                Common.rename_bone_preserve_weights(armature.data.edit_bones.get(spine_parts[0]), 'Spine', armature=armature)
            else:
                spines.append(spine_parts[0])

        if spine_count == 0:
            pass

        elif spine_count == 1:  # Create missing Chest
            print('BONE CREATION')
            spine = armature.data.edit_bones.get(spines[0])
            chest = armature.data.edit_bones.new('Chest')
            neck = armature.data.edit_bones.get('Neck')

            # Check for neck
            if neck:
                chest_top = neck.head
            else:
                chest_top = spine.tail

            # Correct the names
            Common.rename_bone_preserve_weights(spine, 'Spine', armature=armature)
            Common.rename_bone_preserve_weights(chest, 'Chest', armature=armature)

            # Set new Chest bone to new position
            chest.tail = chest_top
            chest.head = spine.head
            chest.head[z_cord] = spine.head[z_cord] + (chest_top[z_cord] - spine.head[z_cord]) / 2
            chest.head[y_cord] = spine.head[y_cord] + (chest_top[y_cord] - spine.head[y_cord]) / 2

            # Adjust spine bone position
            spine.tail = chest.head

            # Reparent bones to include new chest
            chest.parent = spine

            for bone in armature.data.edit_bones:
                if bone != chest and bone.parent == spine:
                    bone.parent = chest

        elif spine_count == 2:  # Everything correct, just rename them
            print('NORMAL')
            Common.rename_bone_preserve_weights(armature.data.edit_bones.get(spines[0]), 'Spine', armature=armature)
            Common.rename_bone_preserve_weights(armature.data.edit_bones.get(spines[1]), 'Chest', armature=armature)

        elif spine_count == 3:  # Everything correct, just rename them
            print('NORMAL')
            Common.rename_bone_preserve_weights(armature.data.edit_bones.get(spines[0]), 'Spine', armature=armature)
            Common.rename_bone_preserve_weights(armature.data.edit_bones.get(spines[1]), 'Chest', armature=armature)
            Common.rename_bone_preserve_weights(armature.data.edit_bones.get(spines[2]), 'Upper Chest', armature=armature)

        elif spine_count == 4 and source_engine:  # SOURCE ENGINE SPECIFIC
            print('SOURCE ENGINE')
            spine = armature.data.edit_bones.get(spines[0])
            chest = armature.data.edit_bones.get(spines[2])

            Common.rename_bone_preserve_weights(chest, 'Chest', armature=armature)
            Common.rename_bone_preserve_weights(spine, 'Spine', armature=armature)

            spine.tail = chest.head

            temp_list_reweight_bones[spines[1]] = 'Spine'
            temp_list_reweight_bones[spines[3]] = 'Chest'

        elif spine_count > 2:  # Merge spines
            print('MASS MERGING')
            print(spines)
            spine = armature.data.edit_bones.get(spines[0])
            chest = armature.data.edit_bones.get(spines[spine_count - 1])

            # Correct names
            Common.rename_bone_preserve_weights(spine, 'Spine', armature=armature)
            Common.rename_bone_preserve_weights(chest, 'Chest', armature=armature)

            # Adjust spine bone position
            spine.tail = chest.head

            # Add all redundant spines to the merge list
            for spine in spines[1:spine_count-1]:
                print(spine)
                temp_list_reweight_bones[spine] = 'Spine'

        # Reuse a proven imported joint before generating a missing neck.
        if repair_options['model_type'] == 'FBX_XPS' and 'Neck' not in armature.data.edit_bones:
            _reuse_fbx_neck_joint(armature)
        if 'Neck' not in armature.data.edit_bones:
            if 'Chest' in armature.data.edit_bones:
                if 'Head' in armature.data.edit_bones:
                    neck = armature.data.edit_bones.new('Neck')
                    chest = armature.data.edit_bones.get('Chest')
                    head = armature.data.edit_bones.get('Head')
                    neck.head = chest.tail
                    neck.tail = head.head

                    if neck.head[z_cord] == neck.tail[z_cord]:
                        neck.tail[z_cord] += 0.1

        # Correct arm bone positions for better looks
        Common.correct_bone_positions()

        # Hips bone should be fixed as per specification from the SDK code
        if not mixamo:
            if 'Hips' in armature.data.edit_bones:
                if 'Spine' in armature.data.edit_bones:
                    if 'Left leg' in armature.data.edit_bones:
                        if 'Right leg' in armature.data.edit_bones:
                            hips = armature.data.edit_bones.get('Hips')
                            spine = armature.data.edit_bones.get('Spine')
                            left_leg = armature.data.edit_bones.get('Left leg')
                            right_leg = armature.data.edit_bones.get('Right leg')

                            # Fixing the hips

                            # Put Hips in the center of the leg bones
                            hips.head[x_cord] = (right_leg.head[x_cord] + left_leg.head[x_cord]) / 2

                            # Put Hips at 33% between spine and legs
                            hips.head[z_cord] = left_leg.head[z_cord] + (spine.head[z_cord] - left_leg.head[z_cord]) * 0.33

                            # If Hips are below or at the leg bones, put them above
                            if hips.head[z_cord] <= right_leg.head[z_cord]:
                                hips.head[z_cord] = right_leg.head[z_cord] + 0.1

                            # Make Hips point straight up
                            hips.tail[x_cord] = hips.head[x_cord]
                            hips.tail[y_cord] = hips.head[y_cord]
                            hips.tail[z_cord] = spine.head[z_cord]

                            if hips.tail[z_cord] < hips.head[z_cord]:
                                hips.tail[z_cord] = hips.tail[z_cord] + 0.1

                            # Make legs bend very slightly forward
                            right_knee = armature.data.edit_bones.get('Right knee')
                            left_knee = armature.data.edit_bones.get('Left knee')
                            if left_knee:
                                if round(left_leg.head[x_cord], 4) == round(left_knee.head[x_cord], 4) \
                                        and round(left_leg.head[y_cord], 4) == round(left_knee.head[y_cord], 4):
                                    print('FIXING LEG')
                                    left_knee.head[y_cord] -= 0.001
                            if right_knee:
                                if round(right_leg.head[x_cord], 4) == round(right_knee.head[x_cord], 4) \
                                        and round(right_leg.head[y_cord], 4) == round(right_knee.head[y_cord], 45):
                                    right_knee.head[y_cord] -= 0.001

        # Function: Reweight all eye children into the eyes
        def add_eye_children(eye_bone, parent_name):
            for eye in eye_bone.children:
                temp_list_reweight_bones[eye.name] = parent_name
                add_eye_children(eye, parent_name)

        # Reweight all eye children into the eyes
        for eye_name in ['Eye_L', 'Eye_R']:
            if eye_name in armature.data.edit_bones:
                eye = armature.data.edit_bones.get(eye_name)
                add_eye_children(eye, eye.name)

        # Rotate if on head and not fbx (Unreal engine model)
        if 'Hips' in armature.data.edit_bones:

            hips = armature.pose.bones.get('Hips')

            obj = hips.id_data
            matrix_final = Common.matmul(obj.matrix_world, hips.matrix)
            # print(matrix_final)
            # print(matrix_final[2][3])
            # print(fbx)

            if not fbx and matrix_final[2][3] < 0:
                # print(hips.head[0], hips.head[1], hips.head[2])
                # Rotation of -180 around the X-axis
                rot_x_neg180 = Matrix.Rotation(-math.pi, 4, 'X')
                armature.matrix_world = Common.matmul(rot_x_neg180, armature.matrix_world)

                for mesh in meshes:
                    mesh.rotation_euler = (math.radians(180), 0, 0)

        # Fixes bones disappearing, prevents bones from having their tail and head at the exact same position
        if repair_options['transforms'] or repair_options['hierarchy']:
            Common.fix_zero_length_bones(armature, x_cord, y_cord, z_cord)

        # Merged bones that should be deleted
        bones_to_delete = []

        # Mixing the weights
        for mesh in (meshes if repair_options['weights'] else []):
            Common.unselect_all()
            Common.switch('OBJECT')
            Common.set_active(mesh)

            # for bone_name in temp_rename_bones.keys():
            #     bone = armature.data.bones.get(bone_name)
            #     if bone:
            #         print(bone_name)
            #         bone.hide = False

            # Fix MMD twist bones
            print('FIX TWIST BONES')
            print(bones_to_delete)
            if repair_options['fix_twist_bones']:
                Common.fix_twist_bones(mesh, bones_to_delete, armature)
            print(bones_to_delete)

            # Add bones to parent reweight list
            for name in Bones.bone_reweigth_to_parent:
                if '\\Left' in name or '\\L' in name:
                    bones = [name.replace('\\Left', 'Left').replace('\\left', 'left').replace('\\L', 'L').replace('\\l', 'l'),
                             name.replace('\\Left', 'Right').replace('\\left', 'right').replace('\\L', 'R').replace('\\l', 'r')]
                else:
                    bones = [name]

                for bone_name in bones:
                    bone_child = None
                    bone_parent = None
                    for bone in armature.data.bones:
                        if bone_name.lower() == bone.name.lower():
                            bone_child = bone
                            bone_parent = bone.parent

                    if not bone_child or not bone_parent:
                        continue

                    if repair_options['keep_twist_bones'] and 'twist' in bone_child.name.lower():
                        continue
                    if repair_options['fix_twist_bones'] and bone_child.name.lower() in ['handtwist_l', 'handtwist_r', 'armtwist_l', 'armtwist_r']:
                        print('TWIST FOUND!')
                        continue

                    # search for next parent that is not in the "reweight to parent" list
                    parent_in_list = True
                    while parent_in_list:
                        parent_in_list = False
                        for name_tmp in Bones.bone_reweigth_to_parent:
                            if bone_parent.name == name_tmp.replace('\\Left', 'Left').replace('\\left', 'left').replace('\\L', 'L').replace('\\l', 'l') \
                                    or bone_parent.name == name_tmp.replace('\\Left', 'Right').replace('\\left', 'right').replace('\\L', 'R').replace('\\l', 'r'):
                                bone_parent = bone_parent.parent
                                parent_in_list = True
                                break

                    if not bone_parent:
                        continue

                    if bone_child.name not in mesh.vertex_groups:
                        # Add bone to delete list
                        if bone_child.name not in bones_to_delete:
                            bones_to_delete.append(bone_child.name)
                        continue

                    if bone_parent.name not in mesh.vertex_groups:
                        mesh.vertex_groups.new(name=bone_parent.name)

                    bone_tmp = armature.data.bones.get(bone_child.name)
                    if bone_tmp:
                        for child in bone_tmp.children:
                            if not temp_list_reparent_bones.get(child.name):
                                temp_list_reparent_bones[child.name] = bone_parent.name

                    # Mix the weights
                    Common.mix_weights(mesh, bone_child.name, bone_parent.name, armature=armature)

                    # Add bone to delete list
                    if bone_child.name not in bones_to_delete:
                        bones_to_delete.append(bone_child.name)

            # Merge weights
            for bone_new, bones_old in temp_reweight_bones.items():
                if '\\Left' in bone_new or '\\L' in bone_new:
                    bones = [[bone_new.replace('\\Left', 'Left').replace('\\left', 'left').replace('\\L', 'L').replace('\\l', 'l'), ''],
                             [bone_new.replace('\\Left', 'Right').replace('\\left', 'right').replace('\\L', 'R').replace('\\l', 'r'), '']]
                else:
                    bones = [[bone_new, '']]
                for bone_old in bones_old:
                    if '\\Left' in bone_new or '\\L' in bone_new:
                        bones[0][1] = bone_old.replace('\\Left', 'Left').replace('\\left', 'left').replace('\\L', 'L').replace('\\l', 'l')
                        bones[1][1] = bone_old.replace('\\Left', 'Right').replace('\\left', 'right').replace('\\L', 'R').replace('\\l', 'r')
                    else:
                        bones[0][1] = bone_old

                    for bone in bones:  # bone[0] = new name, bone[1] = old name
                        current_step += 1
                        wm.progress_update(current_step)

                        # Seach for vertex group
                        vg = None
                        for vg_tmp in mesh.vertex_groups:
                            if vg_tmp.name.lower() == bone[1].lower():
                                vg = vg_tmp
                                break

                        # Cancel if vertex group was not found
                        if not vg:
                            # Add bone to delete list
                            if bone[1] not in bones_to_delete:
                                bones_to_delete.append(bone[1])
                            continue

                        if bone[0] == vg.name:
                            print('BUG: ' + bone[0] + ' tried to mix weights with itself!')
                            continue

                        if repair_options['keep_twist_bones'] and 'twist' in bone[1].lower():
                            continue
                        if repair_options['fix_twist_bones'] and bone[1].lower() in ['handtwist_l', 'handtwist_r', 'armtwist_l', 'armtwist_r']:
                            print('TWIST FOUND!')
                            continue

                        # print(bone[1] + " to1 " + bone[0])

                        # If important vertex group is not there create it
                        if mesh.vertex_groups.get(bone[0]) is None:
                            if bone[0] in Bones.dont_delete_these_bones and bone[0] in armature.data.bones:
                                bpy.ops.object.vertex_group_add()
                                mesh.vertex_groups.active.name = bone[0]
                                if mesh.vertex_groups.get(bone[0]) is None:
                                    continue
                            else:
                                continue

                        bone_tmp = armature.data.bones.get(vg.name)
                        if bone_tmp:
                            for child in bone_tmp.children:
                                if not temp_list_reparent_bones.get(child.name):
                                    temp_list_reparent_bones[child.name] = bone[0]

                        # print(vg.name + " to " + bone[0])
                        source_name = vg.name
                        Common.mix_weights(mesh, source_name, bone[0], armature=armature)

                        # Add bone to delete list
                        if source_name not in bones_to_delete:
                            bones_to_delete.append(source_name)

            # Old mixing weights. Still important
            for key, value in temp_list_reweight_bones.items():
                current_step += 1
                wm.progress_update(current_step)

                # Search for vertex groups
                vg_from = None
                vg_to = None
                for vg_tmp in mesh.vertex_groups:
                    if vg_tmp.name.lower() == key.lower():
                        vg_from = vg_tmp
                        if vg_to:
                            break
                    elif vg_tmp.name.lower() == value.lower():
                        vg_to = vg_tmp
                        if vg_from:
                            break

                # Cancel if vertex groups was not found
                if not vg_from:
                    # Add bone to delete list
                    if key not in bones_to_delete:
                        bones_to_delete.append(key)
                    continue

                # Cancel if vertex groups was not found
                if not vg_to:
                    continue

                if repair_options['keep_twist_bones'] and 'twist' in vg_from.name.lower():
                    continue
                if repair_options['fix_twist_bones'] and vg_from.name.lower() in ['handtwist_l', 'handtwist_r', 'armtwist_l', 'armtwist_r']:
                    print('TWIST FOUND!')
                    continue

                bone_tmp = armature.data.bones.get(vg_from.name)
                if bone_tmp:
                    for child in bone_tmp.children:
                        if not temp_list_reparent_bones.get(child.name):
                            temp_list_reparent_bones[child.name] = vg_to.name

                if vg_from.name == vg_to.name:
                    print('BUG: ' + vg_to.name + ' tried to mix weights with itself!')
                    continue

                # Mix the weights
                # print(vg_from.name, 'into', vg_to.name)
                source_name = vg_from.name
                Common.mix_weights(mesh, source_name, vg_to.name, armature=armature)

                # Add bone to delete list
                if source_name not in bones_to_delete:
                    bones_to_delete.append(source_name)

            # Delete Upper Chest, if selected
            if not repair_options['keep_upper_chest']:
                upper_chest_name = 'Upper Chest' if 'Upper Chest' in mesh.vertex_groups else (
                    'UpperChest' if 'UpperChest' in mesh.vertex_groups else None)
                if upper_chest_name and 'Chest' in mesh.vertex_groups:
                    Common.mix_weights(mesh, upper_chest_name, 'Chest', armature=armature)

                    # Add bone to delete list
                    if upper_chest_name not in bones_to_delete:
                        bones_to_delete.append(upper_chest_name)

        Common.unselect_all()
        Common.set_active(armature)
        Common.switch('EDIT')

        protected_control_bones.update(Common.get_ik_fk_control_bone_names(armature, **protection_kwargs))
        bones_to_delete = [
            bone_name for bone_name in bones_to_delete
            if not _is_protected_repair_bone(bone_name, protected_control_bones, protection_kwargs)
        ]

        # Removing a bone that meshes still weight vertices to would leave those vertices with a
        # dead vertex group (they keep a weight but no bone, so they stop following the model).
        # Move any such weight onto the closest surviving bone before anything is removed.
        reassigned = Common.reassign_weights_of_deleted_bones(armature, bones_to_delete)
        if reassigned:
            print('reassigned weights of %d deleted bone(s)' % reassigned)

        preserve_children_before_delete(armature.data.edit_bones, bones_to_delete, temp_list_reparent_bones)

        # Delete all the leftover bones from the merging process
        for bone_name in bones_to_delete:
            if bone_name in armature.data.edit_bones:
                armature.data.edit_bones.remove(armature.data.edit_bones.get(bone_name))

        # Reparent all bones to be correct for unity mapping and vrc itself
        for key, value in temp_list_reparent_bones.items():
            if _is_protected_repair_bone(key, protected_control_bones, protection_kwargs):
                continue
            if key in armature.data.edit_bones and value in armature.data.edit_bones:
                _edit_bone_parent(armature.data.edit_bones, key, value)

        if repair_options['hierarchy']:
            repair_standard_hierarchy(armature, bone_hierarchy)
            Common.restore_bone_parenting(armature, protected_control_parents)

        # Bones whose parent was deleted (MMD "D"/dummy twins) were moved to whatever survived
        # closest - often one joint too high. Put them back on the joint their parent represented,
        # otherwise accessories (leg ties, bags, bells, ...) no longer follow the knee/chest.
        if repair_options['armature_pipeline']:
            _restore_helper_attachments(armature, bone_hierarchy, repair_options['model_type'])
            # Both passes above re-attach *any* bone whose parent was deleted, standard chain bones
            # included (Neck ended up under a spine helper on MMD models). The standard chain wins,
            # so it is put in order one final time.
            if repair_options['hierarchy']:
                repair_standard_hierarchy(armature, bone_hierarchy)

        # A standard bone can still carry a ".001" afterwards (two bones wanted the same standard
        # name and only one of them survived the merge) - the freed name has to be taken now, and
        # the chain has to be put in order again because that bone was unknown to the pass above.
        if Common.normalize_standard_bone_suffixes(armature) and repair_options['hierarchy']:
            repair_standard_hierarchy(armature, bone_hierarchy)

        # Fix MMD twist bone names
        Common.fix_twist_bone_names(armature)

        # Remove bone constraints before any bone gets deleted. VRChat does not support them,
        # and a leftover IK constraint whose target bone was removed completely breaks the pose
        # (the affected limb gets dragged towards the origin - the legs then look "glued
        # together"). Which constraints survive is controlled by the "Preserve IK / FK /
        # Constraints" switches; with all of them enabled this call changes nothing.
        Common.delete_bone_constraints(
            armature_name=armature.name, protect_ik_fk=True, **protection_kwargs)

        if repair_options['remove_zero_weight']:
            # Removes unused vertex groups
            Common.remove_unused_vertex_groups()

            # Zero weight bones should be deleted
            Common.delete_zero_weight(**protection_kwargs)
            Common.restore_bone_parenting(armature, protected_control_parents)

        if repair_options['armature_pipeline']:
            maintain_conversion_hierarchy(armature, bone_hierarchy)
        if repair_options['weights'] or repair_options['hierarchy']:
            Common.repair_armature_binding(armature)
        if authored_vrm_humanoid:
            restored = vrm_setup.fill_missing_required_joints(armature)
            print('Restored %d missing authored VRM required joint mapping(s).' % restored)

        # # This is code for testing
        # print('LOOKING FOR BONES!')
        # if 'Head' in Common.get_armature().pose.bones:
        #     print('THEY ARE THERE!')
        # else:
        #     print('NOT FOUND!!!!!!')
        # return {'FINISHED'}

        # At this point, everything should be fixed and now we validate and give errors if needed

        # Give the armature a single root. This runs for *every* repair scope because the
        # "Make Hips top parent" step above detaches Hips from whatever used to be above it
        # unconditionally; without normalising here a scope like "Weights Only" would leave the
        # rig with two disconnected roots (Hips plus e.g. the MMD ParentNode control cluster)
        # and moving one root would not move the other. Reparenting never moves a bone, so this
        # is safe.
        if repair_options['armature_pipeline']:
            # enforce the standard chain one last time: every pass above may have re-parented a
            # standard bone (protected controls are restored from a snapshot, orphan helpers are
            # re-attached), and the standard chain has to win or the waist/neck comes out wrong.
            maintain_conversion_hierarchy(armature, bone_hierarchy)
            Common.attach_orphan_bones_to_hips(armature)
            armature = Common.get_armature()
            _finish_repair_axes(armature, repair_options, locked_axes)
            bones = armature.data.edit_bones if armature.mode == 'EDIT' else armature.data.bones
            print('Export repair bones: %d before, %d after.' %
                  (len(bone_hierarchy), len(bones)))

        # The bone hierarchy needs to be validated
        if repair_options['armature_pipeline']:
            hierarchy_check_hips = check_hierarchy(True, standard_hierarchy_chains(armature))
        else:
            hierarchy_check_hips = {'result': True, 'message': ''}

        # Armature should be named correctly (has to be at the end because of multiple armatures)
        Common.fix_armature_names()
        armature = Common.get_armature()
        if repair_options['weights'] or repair_options['hierarchy']:
            Common.repair_armature_binding(armature)
        if authored_vrm_humanoid:
            vrm_setup.refresh_humanoid_candidates(armature)

        if _uses_mmd_materials(repair_options['model_type'], meshes):
            set_material_shading()
        else:
            _ensure_neutral_solid_shading()
        # Do not run the MMD "shadeless" preset here. It writes viewport lighting
        # and the render engine, and a model repair must not alter either.

        Common.reset_context_scenes()

        wm.progress_end()

        if not hierarchy_check_hips['result']:
            self.report({'ERROR'}, hierarchy_check_hips['message'])
            _restore_repair_view(saved_data, duplicate_shadows)
            return {'FINISHED'}

        if fixed_uv_coords:
            _restore_repair_view(saved_data, duplicate_shadows)
            Common.show_error(6.2, [t('FixArmature.error.faultyUV1', uvcoord=str(fixed_uv_coords)),
                                          t('FixArmature.error.faultyUV2'),
                                          t('FixArmature.error.faultyUV3')])
            return {'FINISHED'}

        _restore_repair_view(saved_data, duplicate_shadows)

        self.report({'INFO'}, t('FixArmature.fixedSuccess'))
        return {'FINISHED'}


def check_hierarchy(check_parenting, correct_hierarchy_array):
    armature = Common.set_default_stage()

    missing_bones = []
    missing2 = [t('FixArmature.bonesNotFound'), '']

    for correct_hierarchy in correct_hierarchy_array:  # For each hierarchy array
        line = ' - '

        for index, bone in enumerate(correct_hierarchy):  # For each hierarchy bone item
            if bone not in missing_bones and bone not in armature.data.bones:
                missing_bones.append(bone)
                if len(line) > 3:
                    line += ', '
                line += bone

        if len(line) > 3:
            missing2.append(line)

    if len(missing2) > 2 and not check_parenting:
        missing2.append('')
        missing2.append(t('FixArmature.cantFix1'))
        missing2.append(t('FixArmature.cantFix2'))
        missing2.append(t('FixArmature.cantFix3'))

        Common.show_error(6.4, missing2)
        return {'result': True, 'message': ''}

    if check_parenting:
        for correct_hierarchy in correct_hierarchy_array:  # For each hierachy array
            previous = None
            for index, bone in enumerate(correct_hierarchy):  # For each hierarchy bone item
                if bone not in armature.data.bones:
                    # Not every rig contains every bone of the ideal chain (VRM models for example
                    # go shoulder -> elbow -> wrist without an upper arm bone). Such a bone can
                    # never be a parent, so validate against the previous bone that really exists
                    # instead of reporting a problem that the user cannot do anything about.
                    continue

                bone = armature.data.bones[bone]

                # If a previous item was found
                if previous is not None:
                    # And there is no parent, then we have a problem mkay
                    if bone.parent is None:
                        return {'result': False, 'message': bone.name + t('FixArmature.notParent')}
                    # Previous needs to be the parent - except when the rig keeps a bone between
                    # the two (MMD 上半身1). That is a correct, deeper chain, not a broken one.
                    if previous != bone.parent.name:
                        walker = bone.parent
                        steps = 0
                        while walker is not None and steps < 3 and walker.name != previous:
                            walker = walker.parent
                            steps += 1
                        if walker is None or walker.name != previous:
                            return {'result': False, 'message': bone.name + t('FixArmature.notParentTo1') + previous + t('FixArmature.notParentTo2')}

                previous = bone.name

    return {'result': True}


def set_material_shading():
    """Switch the 3D views to the "material preview" shading.

    Blender 5.x drops the ``MATERIAL`` entry from ``View3DShading.type`` as soon as the viewport
    cannot show material previews (Workbench is the render engine, no window at all, ...). Writing
    that value raises a ``TypeError``, which used to abort the whole repair - so the available
    values are checked and every write is guarded. This step is cosmetic: it must never break a fix.

    ``RENDERED`` is deliberately *not* used as a fallback: rendered shading shows the scene lights,
    and a freshly imported model usually sits in an empty scene - the whole character then renders
    black, which looks exactly like a broken material repair. If material preview is unavailable the
    current shading is kept.
    """
    for shading in _view3d_shading_spaces() or ():
        Compat.set_view3d_shading_type(shading, 'MATERIAL')
        # The studio light is deliberately left alone: assigning a new one makes Blender load the
        # studiolight file, which freezes the UI for a moment right at the end of the repair.


def _ensure_neutral_solid_shading(shadings=None):
    """Show an untextured FBX in neutral white in every Solid viewport."""
    if shadings is None:
        shadings = _view3d_shading_spaces() or ()
    for shading in shadings:
        if shading.type != 'SOLID':
            continue
        shading.light = 'STUDIO'
        shading.color_type = 'SINGLE'
        shading.single_color = (0.8, 0.8, 0.8)
        shading.show_specular_highlight = False


def _view3d_shading_spaces():
    screen = getattr(bpy.context, 'screen', None)
    if not screen:
        return
    for area in screen.areas:
        if area.type != 'VIEW_3D':
            continue
        for space in area.spaces:
            if space.type == 'VIEW_3D':
                yield space.shading


def _capture_solid_shading():
    """Remember the user's Solid-view settings so a viewport preset can be undone."""
    state = []
    for shading in _view3d_shading_spaces() or ():
        state.append((
            shading,
            getattr(shading, 'color_type', None),
            getattr(shading, 'light', None),
            getattr(shading, 'show_object_outline', None),
            getattr(shading, 'show_backface_culling', None),
        ))
    return state


def _restore_solid_shading(state):
    for shading, color_type, light, outline, backface in state or ():
        for attr, value in (('color_type', color_type), ('light', light),
                            ('show_object_outline', outline),
                            ('show_backface_culling', backface)):
            if value is None:
                continue
            try:
                setattr(shading, attr, value)
            except (AttributeError, TypeError):
                pass
