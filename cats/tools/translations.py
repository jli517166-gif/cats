# Thanks to https://www.thegrove3d.com/learn/how-to-translate-a-blender-addon/ for the idea

import os
import csv
import ssl
import bpy
import json
import urllib
import pathlib
import addon_utils
from bpy.app.translations import locale

from .register import register_wrap
# from . import settings

main_dir = pathlib.Path(os.path.dirname(__file__)).parent.resolve()
resources_dir = os.path.join(str(main_dir), "resources")
translations_file = os.path.join(resources_dir, "translations.csv")
settings_file = os.path.join(resources_dir, "settings.json")

dictionary = {}
languages = []
verbose = True
translation_download_link = "https://docs.google.com/spreadsheets/d/1ZAqNxaduDJJ31t9z3BXyBSDmq4mEGySaFafydRoglf4/export?gid=346601779&format=csv"

language_aliases = {
    "zh": "cn_CN",
    "zh_cn": "cn_CN",
    "zh_hans": "cn_CN",
    "zh_hans_cn": "cn_CN",
    "chinese": "cn_CN",
    "chinese (simplified)": "cn_CN",
}

language_labels = {
    "auto": "Auto",
    "en_US": "English",
    "ja_JP": "日本語",
    "ko_KR": "한국어",
    "cn_CN": "简体中文",
}


maintained_translation_overrides = {
    "en_US": {
        "Scene.repair_blender_bone_display.label": "Correct game-rig bone display automatically",
        "Scene.repair_blender_bone_display.desc": "Align viewport shapes after repair without changing the bind skeleton; visible in Pose Mode",
        "Scene.repair_generate_animation_controls.label": "Generate missing IK/FK controls",
        "Scene.repair_generate_animation_controls.desc": "Add a non-deforming controller layer to an unanimated rig; keep existing authored rigs",
        "AnimationControls.generate": "Generate IK/FK Controllers",
        "AnimationControls.panel": "Animation Binding & Controls",
        "AnimationControls.prepare": "Prepare Animation Binding",
        "AnimationControls.prepare_desc": "Build a humanoid control backbone and full animation extensions independently of model repair",
        "AnimationControls.workflow_hint": "Humanoid backbone + hair, clothing and face controls",
        "FixArmature.invalid_hierarchy": "%d invalid joint links; binding stopped: %s",
        "AnimationControls.switch": "Snap and Switch IK/FK",
        "AnimationControls.remove": "Remove Generated Controllers",
        "AnimationControls.show_deform": "Show underlying deform skeleton",
        "AnimationControls.arm.L": "Left arm",
        "AnimationControls.arm.R": "Right arm",
        "AnimationControls.leg.L": "Left leg",
        "AnimationControls.leg.R": "Right leg",
        "AnimationControls.pose_hint": "Pose Mode: only active IK/FK handles are shown",
        "AnimationControls.extension_hint": "Full branches are retained; find a control or enable its category",
        "AnimationControls.expression_group": "Expression group",
        "AnimationControls.expression_group.MOUTH": "Mouth / visemes",
        "AnimationControls.expression_group.EYES": "Eyes / blink",
        "AnimationControls.expression_group.BROWS": "Eyebrows",
        "AnimationControls.expression_group.ALL": "All original channels",
        "AnimationControls.collection.Expressions": "Expression panel",
        "AnimationControls.search": "Find animation control",
        "AnimationControls.search_desc": "Search the original name of a hair, garment, face or body bone and reveal its control",
        "AnimationControls.expressions": "Mouth / expression controls",
        "AnimationControls.expression_filter": "Find expression",
        "AnimationControls.expression_hint": "Use sliders here; right-click a slider to insert a keyframe",
        "AnimationControls.expression_more": "%d matches; showing the first 12, type a name to filter",
        "AnimationControls.structure_counts": "%d base joints + %d complete extension joints",
        "AnimationControls.legacy_reduced": "Old file already merged bones; reimport the original to recover all branches",
        "AnimationControls.collection.Accessories": "Accessory / hair controls",
        "AnimationControls.collection.Face": "Facial FK controls",
        "AnimationControls.collection.Eyes": "Eye targets (move the central target for both eyes)",
        "AnimationControls.select_gaze": "Select eye target",
        "AnimationControls.select_gaze_desc": "Select the binocular or individual target; use G in the viewport to move the gaze",
        "AnimationControls.no_gaze": "No verified eye pair; use the retained facial FK controls.",
        "AnimationControls.eye.BOTH": "Both eyes",
        "AnimationControls.eye.L": "Left eye",
        "AnimationControls.eye.R": "Right eye",
        "AnimationControls.generated": "Ready: %d controller bones, %d IK/FK limbs",
        "AnimationControls.kept_authored": "Kept the existing rig, pose or animation; no overlapping control layer added",
        "AnimationControls.missing_limb": "This rig has no verified controller chain for the selected limb",
        "ModelSettings.section.protection": "Protection",
        "ModelSettings.section.custom": "Repair Items",
        "Scene.repair_model_scope.label": "Repair Scope",
        "Scene.repair_model_scope.desc": "Choose which data to repair. See the selected mode for its effects.",
        "RepairModes.details": "Mode details",
        "RepairModes.group.local": "Fix one problem",
        "RepairModes.group.preserve": "Keep the original rig",
        "RepairModes.group.animation": "Simple animation and controllers",
        "RepairModes.group.platform": "Prepare for export",
        "RepairModes.group.convert": "Convert or reduce the rig",
        "RepairModes.group.advanced": "Advanced and legacy modes",
        "RepairModes.custom.skeleton": "Bones and skin weights",
        "RepairModes.custom.mesh": "Meshes, materials and shapes",
        "RepairModes.custom.objects": "Objects and transforms",
        "RepairModes.effect.targeted": "Check names, skin binding, materials and UVs",
        "RepairModes.effect.names": "Rename confirmed bones and matching weight groups",
        "RepairModes.effect.surface": "Repair materials and invalid UVs",
        "RepairModes.effect.shape_order": "May reorder existing shape keys",
        "RepairModes.effect.shape_cleanup": "May normalize and clean shape keys",
        "RepairModes.effect.keep_rig": "Keep bone count, hierarchy and IK/FK",
        "RepairModes.effect.keep_source_rig": "Keep the source bind skeleton and existing animation",
        "RepairModes.effect.simple_animation": "Simple humanoid backbone + complete hair/clothing/face branches; keep original weights",
        "RepairModes.effect.generate_controls": "Generate missing Blender IK/FK controllers; keep authored rigs",
        "RepairModes.effect.keep_physics": "Keep PMX rigid bodies and joints",
        "RepairModes.effect.vrchat": "Prepare a Unity Humanoid FBX",
        "RepairModes.effect.vrm": "Configure VRM Humanoid and keep expressions",
        "RepairModes.effect.binding": "Restore missing skin bindings",
        "RepairModes.effect.axes": "Correct verified rest axes",
        "RepairModes.effect.axes_guard": "Skip rigs with poses, constraints or animation",
        "RepairModes.effect.possible_axes": "Game rigs: correct viewport shapes while keeping bind axes",
        "RepairModes.effect.protect_controls": "Keep bones; check existing IK/FK constraints",
        "RepairModes.effect.helpers": "May reattach helpers to IK joints",
        "RepairModes.effect.merge_weights": "Merge helper bones and their skin weights",
        "RepairModes.effect.drop_controls": "Removes IK/FK controls and constraints",
        "RepairModes.effect.convert_rig": "May rename, merge or remove bones",
        "RepairModes.effect.reset_pose": "Resets the pose during skeleton conversion",
        "RepairModes.effect.cleanup": "Clean unused objects and plain containers",
        "RepairModes.effect.merge_meshes": "May join mesh objects",
        "RepairModes.effect.geometry": "Enabled options may change geometry",
        "RepairModes.effect.mmd_physics": "PMX: remove model rigid bodies and joints",
        "RepairModes.effect.vrm_physics": "VRM: remove springs, colliders and unused physics endpoints",
        "RepairModes.effect.display_axes": "Pose Mode display only; bind and export axes are preserved",
        "Scene.repair_model_scope.display_axes.label": "Correct Blender Bone Display Direction",
        "Scene.repair_model_scope.display_axes.desc": "Draw misaligned bones along their joint chains in Pose Mode without editing the rig",
        "Scene.repair_clear_axis_display.label": "Restore Original Bone Display",
        "Scene.repair_clear_axis_display.desc": "Run the selected mode to clear CATS viewport shapes",
        "Scene.repair_clear_vrm_physics.label": "Remove VRM Spring Physics",
        "Scene.repair_clear_vrm_physics.desc": "Remove VRM springs, colliders and unbound terminal physics bones from this model",
        "FixArmature.display_axes.result": "Corrected the display of %d bones across %d checked joints (Pose Mode)",
        "FixArmature.display_axes.clear": "Restored the original drawing of %d bones (%d joints checked)",
        "Scene.repair_model_scope.surface.label": "Materials & UV Only",
        "Scene.repair_model_scope.surface.desc": "Fix verified shader defects and non-finite UVs without touching the rig, mesh topology or PMX physics.",
        "FixArmature.surface.result": "Corrected %d material inputs or links and %d UV components.",
        "FixArmature.components.result": "Selected components: %d bone names, %d UV components and %d material inputs corrected.",
        "RepairModes.effect.uvs": "Repair invalid UV coordinates only",
        "RepairModes.effect.materials": "Repair verified material defects only",
        "Scene.repair_model_scope.full.label": "Full Repair (Export)",
        "Scene.repair_model_scope.targeted.label": "Repair Verified Defects",
        "Scene.repair_model_scope.targeted.desc": "Repair verified names, missing bindings, invalid UVs and known material defects.",
        "Scene.repair_model_scope.names.label": "Bone Names Only",
        "Scene.repair_model_scope.names.desc": "Standardize verified joint names and their existing vertex group names.",
        "FixArmature.targeted.result": "Corrected %d bone names, %d bindings, %d UV components and %d material inputs. MMD physics cleanup: %d.",
        "FixArmature.names.result": "Renamed %d verified joints and their existing weight groups.",
        "Scene.repair_model_scope.full.desc": "Prepare for export and merge or remove bones. Use Safe Rig Repair to retain the original bones.",
        "Scene.repair_model_scope.safe.label": "Safe Rig Repair",
        "Scene.repair_model_scope.safe.desc": "Keep the original bones and IK/FK. Correct game-rig viewport shapes without rewriting bind axes.",
        "Scene.repair_model_scope.vrchat.label": "VRChat Repair",
        "Scene.repair_model_scope.vrchat.desc": "Prepare shaders and skin binding for Unity Humanoid FBX export",
        "Scene.repair_model_scope.vrm.label": "VRM Repair",
        "Scene.repair_model_scope.vrm.desc": "Configure VRM Humanoid and preserve existing VRM expressions",
        "Scene.repair_model_scope.animation.label": "Animation (Base + Full Extensions)",
        "Scene.repair_model_scope.animation.desc": "Build a simple humanoid control backbone, then complete animation branches and facial controls. Preserve independent original weights and authored rigs.",
        "FixArmature.target.object_mode": "Switch to Object Mode before starting this repair.",
        "FixArmature.mmd.physics_policy": "This mode removes the model's PMX rigid bodies and joints.",
        "FixArmature.mmd.physics_only": "Removed MMD rigid bodies, joints and associated helpers.",
        "FixArmature.animation.result": "Animation workflow prepared; restored %d missing skin bindings. See the console for reduction and controller counts.",
        "FixArmature.vrm.incomplete": "VRM mapped %d bones. Review %d mapping issues in the console.",
        "FixArmature.vrm.result": "VRM Humanoid mapping validated with %d assigned bones",
        "FixArmature.vrchat.result": "Prepared %d meshes. Use Export VRChat FBX for Unity Humanoid.",
        "ExportModel.vrchat.label": "Export VRChat FBX",
        "ExportModel.vrchat.no_visible_mesh": "The selected avatar has no visible mesh to export.",
        "ExportModel.vrchat.texture_files.label": "Include Unity Texture Folder",
        "ExportModel.vrchat.texture_files.desc": "Embed textures and write matching files beside the FBX in a .fbm folder",
        "ExportModel.vrchat.texture_files.done": "Exported FBX with %d texture file(s) for Unity",
        "Scene.repair_model_scope.axes.label": "Bone Axes Only",
        "Scene.repair_model_scope.axes.desc": "Align verified humanoid and FBX accessory bones on a rig with no pose, constraints or animation",
        "FixArmature.axes.protected": "Bone axes kept because this rig has constraints, animation or a pose",
        "FixArmature.axes.result": "Aligned %d of %d verified joint axes",
        "Scene.repair_model_scope.simple.label": "Simple Skeleton (No Controllers)",
        "Scene.repair_model_scope.simple.desc": "Keep main and essential deform bones; remove IK/FK controls and merge helper weights",
        "Scene.repair_model_scope.simple.no_controls": "Simple Skeleton removes IK/FK bones and constraints",
        "Scene.repair_model_scope.armature.label": "Skeleton Conversion",
        "Scene.repair_model_scope.armature.desc": "Standardize names, hierarchy and binding for export. This can merge or remove bones.",
        "Scene.repair_model_scope.weights.label": "Weight & Bone Conversion",
        "Scene.repair_model_scope.weights.desc": "Repair vertex groups and binding. This mode can also rename, merge or remove bones.",
        "Scene.repair_model_scope.materials.label": "Materials & FBX Axis Check",
        "Scene.repair_model_scope.materials.desc": "Repair shaders and UVs, and check verified rest axes on FBX/XPS rigs",
        "Scene.repair_model_scope.cleanup.label": "Object Cleanup & FBX Axis Check",
        "Scene.repair_model_scope.cleanup.desc": "Remove unused objects and VRM spring physics; check verified FBX/XPS rest axes",
        "Scene.repair_model_scope.custom.label": "Custom",
        "Scene.repair_model_scope.custom.desc": "Use the individual repair switches below",
        "Scene.repair_model_type.label": "Model Type",
        "Scene.repair_model_type.desc": "Choose the model family used by model specific repair steps",
        "Scene.repair_model_type.auto.label": "Auto Detect",
        "Scene.repair_model_type.auto.desc": "Select one repair profile using the imported file type or the rig's own metadata",
        "ExportModel.unity_humanoid.label": "Unity Humanoid Export Rig",
        "ExportModel.unity_humanoid.desc": "Standardize MMD humanoid names and joint chains on the FBX export copy while keeping the working rig",
        "Scene.repair_model_type.mmd.label": "MMD PMX PMD",
        "Scene.repair_model_type.mmd.desc": "Prefer MMD morph shader and bone handling",
        "Scene.repair_model_type.vrm.label": "VRM",
        "Scene.repair_model_type.vrm.desc": "Prefer VRM mesh and shapekey handling",
        "Scene.repair_model_type.source.label": "Source Engine",
        "Scene.repair_model_type.source.desc": "Prefer Source Engine cleanup and shapekey handling",
        "Scene.repair_model_type.fbx_xps.label": "FBX XPS Unreal",
        "Scene.repair_model_type.fbx_xps.desc": "Prefer transform and orientation repair for FBX XPS style rigs",
        "Scene.repair_model_type.generic.label": "Generic",
        "Scene.repair_model_type.generic.desc": "Use generic repair steps without source specific cleanup",
        "Scene.repair_preserve_ik.label": "Preserve IK",
        "Scene.repair_preserve_ik.desc": "Protect IK bones targets and IK constraints during repair",
        "Scene.repair_preserve_fk.label": "Preserve FK Controls",
        "Scene.repair_preserve_fk.desc": "Protect FK and control bones during repair",
        "Scene.repair_preserve_constraints.label": "Preserve Constraints",
        "Scene.repair_preserve_constraints.desc": "Protect bones used by existing constraints",
        "ModelSettings.section.geometry": "Optional Geometry Changes",
        "Scene.repair_separate_mmd_overlays.label": "Separate Coincident MMD Faces",
        "Scene.repair_separate_mmd_overlays.desc": "Separate coincident MMD layers; this can add vertices",
        "Scene.repair_remove_duplicate_shadows.label": "Remove Duplicate Hair Shadows",
        "Scene.repair_remove_duplicate_shadows.desc": "Remove textureless FBX hair-shadow geometry that duplicates another surface",
        "Scene.repair_apply_geometry_modifiers.label": "Apply Geometry Modifiers During Join",
        "Scene.repair_apply_geometry_modifiers.desc": "Allow mesh join to apply Mirror or Decimate and remove Subdivision; this can change geometry or shape keys",
        "Scene.repair_simple_join_meshes.label": "Join Compatible Meshes",
        "Scene.repair_simple_join_meshes.desc": "Reduce skinned renderer count in Simple Skeleton while keeping faces and vertices",
        "ConfigureVRMHumanoid.label": "Configure VRM Humanoid",
        "ConfigureVRMHumanoid.desc": "Assign a VRM humanoid and fill verified missing joints before native export",
        "ConfigureVRMHumanoid.missing_addon": "Enable the VRM format extension first",
        "ConfigureVRMHumanoid.result": "VRM Humanoid has %d mapped bones. Restored %d required joints and %d finger roots",
        "Scene.repair_rename_bones.label": "Rename Bones",
        "Scene.repair_rename_bones.desc": "Standardize bone names while preserving vertex group weights",
        "Scene.repair_weights.label": "Repair Weights",
        "Scene.repair_weights.desc": "Merge compatible vertex groups and repair armature binding",
        "Scene.repair_hierarchy.label": "Repair Hierarchy",
        "Scene.repair_hierarchy.desc": "Normalize common rig hierarchy; necessary parent maintenance after bone conversion always runs",
        "Scene.repair_shapekeys.label": "Repair Shape Keys",
        "Scene.repair_shapekeys.desc": "Clean and sort shape keys where supported",
        "Scene.repair_transforms.label": "Repair Transforms",
        "Scene.repair_transforms.desc": "Apply safe transform and zero length bone fixes",
        "Scene.repair_clean_objects.label": "Clean Objects",
        "Scene.repair_clean_objects.desc": "Remove unused objects and broken helper meshes",
        "Scene.repair_uvs.label": "Repair UVs",
        "Scene.repair_uvs.desc": "Replace invalid UV coordinates that can break textures",
        "Scene.repair_model_specific.label": "Model Specific Fixes",
        "Scene.repair_model_specific.desc": "Enable MMD VRM Source and FBX specific handling",
        "ImportAnyModel.error.vrmFailed": "This VRM could not be imported. The file may forbid editing (licence) or use an unsupported VRM version.",
    },
    "cn_CN": {
        "Scene.repair_blender_bone_display.label": "自动校正游戏骨架显示方向",
        "Scene.repair_blender_bone_display.desc": "修复后自动整理显示骨形，保留原绑定数据；请在姿态模式查看",
        "Scene.repair_generate_animation_controls.label": "自动生成缺失的 IK/FK 控制器",
        "Scene.repair_generate_animation_controls.desc": "为无动画控制链的骨架新增非变形控制层；已有控制器和动作的骨架保持原样",
        "AnimationControls.generate": "生成 IK/FK 动画控制器",
        "AnimationControls.panel": "动画绑定与控制器",
        "AnimationControls.prepare": "建立动画绑定与控制器",
        "AnimationControls.prepare_desc": "独立建立人体控制主干和完整动画扩展，保留原骨架与权重",
        "AnimationControls.workflow_hint": "基础人体＋头发、服装、面部完整控制",
        "FixArmature.invalid_hierarchy": "发现 %d 处主骨链层级错误，已停止绑定：%s",
        "AnimationControls.switch": "对齐并切换 IK/FK",
        "AnimationControls.remove": "移除生成的控制器",
        "AnimationControls.show_deform": "显示基础变形骨架",
        "AnimationControls.arm.L": "左手臂",
        "AnimationControls.arm.R": "右手臂",
        "AnimationControls.leg.L": "左腿",
        "AnimationControls.leg.R": "右腿",
        "AnimationControls.pose_hint": "姿态模式：仅显示当前生效的 IK/FK 手柄",
        "AnimationControls.extension_hint": "扩展完整保留；可按骨名查找或勾选对应分组",
        "AnimationControls.expression_group": "表情分组",
        "AnimationControls.expression_group.MOUTH": "嘴部／口型",
        "AnimationControls.expression_group.EYES": "眼睛／眨眼",
        "AnimationControls.expression_group.BROWS": "眉毛",
        "AnimationControls.expression_group.ALL": "全部原有表情",
        "AnimationControls.collection.Expressions": "口型与表情控制面板",
        "AnimationControls.search": "查找动画控制器",
        "AnimationControls.search_desc": "按原骨名搜索头发、衣服、面部或身体控制器，并显示对应分组",
        "AnimationControls.expressions": "口型／表情控制器",
        "AnimationControls.expression_filter": "查找表情",
        "AnimationControls.expression_hint": "使用下方滑块；右键滑块可插入关键帧",
        "AnimationControls.expression_more": "共 %d 项，先显示 12 项；输入名称查找其他表情",
        "AnimationControls.structure_counts": "基础人体 %d 根＋完整扩展 %d 根",
        "AnimationControls.legacy_reduced": "旧文件已融合过骨骼；请从原始模型重修以恢复完整分支",
        "AnimationControls.collection.Accessories": "发饰、头发和服装控制器",
        "AnimationControls.collection.Face": "面部 FK 控制器",
        "AnimationControls.collection.Eyes": "眼睛目标（移动中央目标控制双眼）",
        "AnimationControls.select_gaze": "选择眼睛控制器",
        "AnimationControls.select_gaze_desc": "选中双眼或单眼目标，在视口使用 G 移动视线",
        "AnimationControls.no_gaze": "未识别可靠的双眼骨，请使用保留的面部 FK 控制器。",
        "AnimationControls.eye.BOTH": "双眼总控",
        "AnimationControls.eye.L": "左眼目标",
        "AnimationControls.eye.R": "右眼目标",
        "AnimationControls.generated": "控制器就绪：%d 根控制骨、%d 条 IK/FK 四肢链",
        "AnimationControls.kept_authored": "保留原有控制链、姿态或动画，未叠加第二套控制层",
        "AnimationControls.missing_limb": "此骨架缺少所选四肢的可靠控制链，未执行切换",
        "ModelSettings.section.protection": "保护",
        "ModelSettings.section.custom": "修复项目",
        "Scene.repair_model_scope.label": "修复范围",
        "Scene.repair_model_scope.desc": "按要修改的数据选模式，查看该模式的影响范围。",
        "RepairModes.details": "模式详情",
        "RepairModes.group.local": "局部修复",
        "RepairModes.group.preserve": "保留原骨架",
        "RepairModes.group.animation": "简单动画与控制器",
        "RepairModes.group.platform": "平台导出准备",
        "RepairModes.group.convert": "骨架转换与减骨",
        "RepairModes.group.advanced": "高级与兼容模式",
        "RepairModes.custom.skeleton": "骨骼与蒙皮",
        "RepairModes.custom.mesh": "网格、材质与形态键",
        "RepairModes.custom.objects": "对象与变换",
        "RepairModes.effect.targeted": "检查骨名、蒙皮绑定、材质和 UV",
        "RepairModes.effect.names": "只改已确认的骨名和对应权重组名",
        "RepairModes.effect.surface": "修正材质和无效 UV",
        "RepairModes.effect.shape_order": "可能调整现有形态键的顺序",
        "RepairModes.effect.shape_cleanup": "可能整理形态键和清理无效项",
        "RepairModes.effect.keep_rig": "保留骨数、父子层级和 IK/FK",
        "RepairModes.effect.keep_source_rig": "保留原绑定骨架、父子层级和原有动画",
        "RepairModes.effect.simple_animation": "基础人体主干＋完整头发、服装、面部扩展；保留原权重",
        "RepairModes.effect.generate_controls": "缺少控制链时新增 Blender IK/FK 控制器；已有控制链保持原样",
        "RepairModes.effect.keep_physics": "保留 PMX 刚体和关节",
        "RepairModes.effect.vrchat": "准备 Unity Humanoid FBX",
        "RepairModes.effect.vrm": "配置 VRM 人形映射，保留表情",
        "RepairModes.effect.binding": "补回缺失的蒙皮绑定",
        "RepairModes.effect.axes": "校正已确认的静置骨轴",
        "RepairModes.effect.axes_guard": "有姿态、约束或动画时跳过骨轴修复",
        "RepairModes.effect.possible_axes": "游戏资产仅整理显示方向，保留原绑定骨轴",
        "RepairModes.effect.protect_controls": "保留骨骼并检查已有 IK/FK 约束",
        "RepairModes.effect.helpers": "辅助骨可能重挂到对应 IK 关节",
        "RepairModes.effect.merge_weights": "合并辅助骨和对应蒙皮权重",
        "RepairModes.effect.drop_controls": "会移除 IK/FK 控制与约束",
        "RepairModes.effect.convert_rig": "可能改名、合并或删除骨骼",
        "RepairModes.effect.reset_pose": "转换骨架时会重置当前姿态",
        "RepairModes.effect.cleanup": "清理无用对象和普通空父对象",
        "RepairModes.effect.merge_meshes": "可能合并网格对象",
        "RepairModes.effect.geometry": "已开启的选项可能改变顶点或面",
        "RepairModes.effect.mmd_physics": "PMX 会删除模型刚体和关节",
        "RepairModes.effect.vrm_physics": "VRM 会移除弹簧、碰撞体和无绑定的物理末端骨",
        "RepairModes.effect.display_axes": "只校正姿态模式下的骨形显示，保留绑定和导出骨轴",
        "Scene.repair_model_scope.display_axes.label": "修改 Blender 显示朝向",
        "Scene.repair_model_scope.display_axes.desc": "在姿态模式沿关节链显示朝向错误的骨形，保留骨架数据",
        "Scene.repair_clear_axis_display.label": "恢复原始骨骼显示",
        "Scene.repair_clear_axis_display.desc": "重新运行此模式可撤销 CATS 添加的骨形",
        "Scene.repair_clear_vrm_physics.label": "清理 VRM 弹簧物理",
        "Scene.repair_clear_vrm_physics.desc": "移除所选模型的弹簧、碰撞体和无绑定的物理末端骨",
        "FixArmature.display_axes.result": "姿态模式已校正 %d 根骨骼的显示朝向，检查了 %d 个关节",
        "FixArmature.display_axes.clear": "已恢复 %d 根骨骼的原始显示，检查了 %d 个关节",
        "Scene.repair_model_scope.surface.label": "只修材质和 UV",
        "Scene.repair_model_scope.surface.desc": "只修明确的材质异常和无效 UV。保留骨架、网格和 PMX 物理。",
        "FixArmature.surface.result": "已修正 %d 处材质输入或连线、%d 个 UV 分量。",
        "FixArmature.components.result": "按勾选项修正 %d 个骨名、%d 个 UV 分量、%d 个材质输入。",
        "RepairModes.effect.uvs": "只修无效 UV 坐标",
        "RepairModes.effect.materials": "只修可确认的材质问题",
        "Scene.repair_model_scope.full.label": "完整修复（导出，可能删骨）",
        "Scene.repair_model_scope.targeted.label": "按问题修复（默认）",
        "Scene.repair_model_scope.targeted.desc": "只修能确认的骨名、缺失绑定、无效 UV 和已知材质问题。",
        "Scene.repair_model_scope.names.label": "仅标准化骨名",
        "Scene.repair_model_scope.names.desc": "只统一已确认的关节名称，并同步已有的权重组名称。",
        "FixArmature.targeted.result": "修正 %d 个骨名、%d 个绑定、%d 个 UV 分量、%d 个材质输入。MMD 物理清理 %d。",
        "FixArmature.names.result": "已统一 %d 个确认关节的名称及其权重组名称。",
        "Scene.repair_model_scope.full.desc": "为导出整理模型，可能合并或删除骨骼。需保留原骨骼时请选择安全骨架修复。",
        "Scene.repair_model_scope.safe.label": "安全骨架修复（保骨）",
        "Scene.repair_model_scope.safe.desc": "保留原骨骼与 IK/FK，游戏资产仅整理视图骨形，不改写绑定轴",
        "Scene.repair_model_scope.vrchat.label": "VRChat 修复",
        "Scene.repair_model_scope.vrchat.desc": "修复材质与蒙皮，准备 Unity Humanoid FBX 导出",
        "Scene.repair_model_scope.vrm.label": "VRM 修复",
        "Scene.repair_model_scope.vrm.desc": "配置 VRM 人形映射，保留已有 VRM 表情",
        "Scene.repair_model_scope.animation.label": "动画（基础人体＋完整扩展）",
        "Scene.repair_model_scope.animation.desc": "先建立简单人体控制主干，再接入完整衣服、头发、面部扩展；保留原有独立权重和作者绑定",
        "FixArmature.target.object_mode": "请先切换到物体模式再运行修复。",
        "FixArmature.mmd.physics_policy": "此模式会删除模型的 PMX 刚体和关节。",
        "FixArmature.mmd.physics_only": "已删除 MMD 刚体、关节和关联辅助对象。",
        "FixArmature.animation.result": "动画准备完成，补回 %d 个蒙皮绑定；精简骨数和控制器数量见控制台",
        "FixArmature.vrm.incomplete": "已配置 %d 个 VRM 骨骼槽，控制台有 %d 个映射问题可核对。",
        "FixArmature.vrm.result": "VRM 人形映射通过检查，已配置 %d 个骨骼槽",
        "FixArmature.vrchat.result": "已准备 %d 个网格。请使用「导出 VRChat FBX」进入 Unity 流程。",
        "ExportModel.vrchat.label": "导出 VRChat FBX",
        "ExportModel.vrchat.no_visible_mesh": "当前角色没有可导出的可见网格。",
        "ExportModel.vrchat.texture_files.label": "附带 Unity 贴图文件夹",
        "ExportModel.vrchat.texture_files.desc": "内嵌贴图，同时在 FBX 旁的 .fbm 文件夹写出 Unity 可读取的贴图",
        "ExportModel.vrchat.texture_files.done": "已导出 FBX 和 %d 张 Unity 贴图",
        "Scene.repair_model_scope.axes.label": "仅校正骨轴（保骨）",
        "Scene.repair_model_scope.axes.desc": "校正有明确依据的人形骨与 FBX 辅助骨，适用于无约束、无动画且处于静置的骨架",
        "FixArmature.axes.protected": "骨架已有约束、动画或姿势，已保留原轴向",
        "FixArmature.axes.result": "已校正 %d 根骨轴，共检查 %d 个关节",
        "Scene.repair_model_scope.simple.label": "简单骨架（不生成控制器）",
        "Scene.repair_model_scope.simple.desc": "保留主骨架和必要形变骨，移除 IK/FK 控制骨并融合辅助骨权重",
        "Scene.repair_model_scope.simple.no_controls": "简单骨架会移除 IK/FK 骨骼和约束",
        "Scene.repair_model_scope.armature.label": "骨架转换",
        "Scene.repair_model_scope.armature.desc": "为导出规范骨骼命名、层级和绑定，可能合并或删除骨骼",
        "Scene.repair_model_scope.weights.label": "权重与骨骼转换",
        "Scene.repair_model_scope.weights.desc": "修复顶点组和绑定，可能改名、合并或删除骨骼。",
        "Scene.repair_model_scope.materials.label": "材质与 FBX 骨轴检查",
        "Scene.repair_model_scope.materials.desc": "修复材质、着色器和异常 UV，并检查 FBX/XPS 的静置骨轴",
        "Scene.repair_model_scope.cleanup.label": "对象清理与 FBX 骨轴检查",
        "Scene.repair_model_scope.cleanup.desc": "清理无用对象和 VRM 弹簧物理，检查 FBX/XPS 的静置骨轴",
        "Scene.repair_model_scope.custom.label": "自定义",
        "Scene.repair_model_scope.custom.desc": "使用下方单独修复开关",
        "Scene.repair_model_type.label": "模型类型",
        "Scene.repair_model_type.desc": "选择模型专用修复参考的模型类型",
        "Scene.repair_model_type.auto.label": "自动识别",
        "Scene.repair_model_type.auto.desc": "根据导入格式或当前骨架的元数据选择模型专用修复",
        "ExportModel.unity_humanoid.label": "Unity 人形骨架",
        "ExportModel.unity_humanoid.desc": "在 MMD 的 FBX 导出副本中整理人形骨名和主骨链，保留工作场景的原绑定",
        "Scene.repair_model_type.mmd.label": "MMD PMX PMD",
        "Scene.repair_model_type.mmd.desc": "优先使用 MMD 表情 材质和骨骼处理",
        "Scene.repair_model_type.vrm.label": "VRM",
        "Scene.repair_model_type.vrm.desc": "优先使用 VRM 网格和表情键处理",
        "Scene.repair_model_type.source.label": "Source 引擎",
        "Scene.repair_model_type.source.desc": "优先使用 Source 引擎清理和表情键处理",
        "Scene.repair_model_type.fbx_xps.label": "FBX XPS Unreal",
        "Scene.repair_model_type.fbx_xps.desc": "优先修复 FBX XPS 类骨架的变换和朝向",
        "Scene.repair_model_type.generic.label": "通用",
        "Scene.repair_model_type.generic.desc": "使用通用修复步骤",
        "Scene.repair_preserve_ik.label": "保留 IK",
        "Scene.repair_preserve_ik.desc": "修复时保护 IK 骨骼 目标和 IK 约束",
        "Scene.repair_preserve_fk.label": "保留 FK 控制",
        "Scene.repair_preserve_fk.desc": "修复时保护 FK 和控制骨",
        "Scene.repair_preserve_constraints.label": "保留约束",
        "Scene.repair_preserve_constraints.desc": "保护现有约束正在使用的骨骼",
        "ModelSettings.section.geometry": "可选几何修改",
        "Scene.repair_separate_mmd_overlays.label": "分离 MMD 重叠面",
        "Scene.repair_separate_mmd_overlays.desc": "分离处在同一位置的 MMD 面层，可能增加顶点",
        "Scene.repair_remove_duplicate_shadows.label": "移除重复头发阴影",
        "Scene.repair_remove_duplicate_shadows.desc": "仅移除与其他表面重复且没有贴图的 FBX 头发阴影几何",
        "Scene.repair_apply_geometry_modifiers.label": "合并网格时处理几何修改器",
        "Scene.repair_apply_geometry_modifiers.desc": "允许合并时应用镜像或精简并移除细分，可能改变几何或形态键",
        "Scene.repair_simple_join_meshes.label": "合并兼容网格",
        "Scene.repair_simple_join_meshes.desc": "在简易骨架模式下减少蒙皮渲染器数量，保留顶点和面",
        "ConfigureVRMHumanoid.label": "配置 VRM 人形",
        "ConfigureVRMHumanoid.desc": "配置 VRM 人形映射，并补齐可确认的主骨和手指近节，供原生 VRM 导出使用",
        "ConfigureVRMHumanoid.missing_addon": "请先启用 VRM format 扩展",
        "ConfigureVRMHumanoid.result": "VRM 人形已映射 %d 根骨骼，补齐必需骨 %d 根、手指近节 %d 根",
        "Scene.repair_rename_bones.label": "重命名骨骼",
        "Scene.repair_rename_bones.desc": "标准化骨骼名称并保留顶点组权重",
        "Scene.repair_weights.label": "修复权重",
        "Scene.repair_weights.desc": "合并兼容顶点组并修复骨架绑定",
        "Scene.repair_hierarchy.label": "修复层级",
        "Scene.repair_hierarchy.desc": "额外规范常见骨架层级；转换删并骨后的必要父级维护始终执行",
        "Scene.repair_shapekeys.label": "修复表情键",
        "Scene.repair_shapekeys.desc": "清理并排序支持的表情键",
        "Scene.repair_transforms.label": "修复变换",
        "Scene.repair_transforms.desc": "应用安全变换和零长度骨修复",
        "Scene.repair_clean_objects.label": "清理对象",
        "Scene.repair_clean_objects.desc": "移除无用对象和异常辅助网格",
        "Scene.repair_uvs.label": "修复 UV",
        "Scene.repair_uvs.desc": "修复可能破坏贴图的异常 UV 坐标",
        "Scene.repair_model_specific.label": "模型专用修复",
        "Scene.repair_model_specific.desc": "启用 MMD VRM Source 和 FBX 专用处理",
        "ImportAnyModel.error.vrmFailed": "该 VRM 无法导入：文件可能禁止编辑（版权保护）或使用了不受支持的 VRM 版本。",
    },
}


def apply_maintained_translation_overrides(language):
    for key, value in maintained_translation_overrides["en_US"].items():
        dictionary.setdefault(key, value)

    localized = maintained_translation_overrides.get(language)
    if localized:
        dictionary.update(localized)


def normalize_language(language, available_languages=None):
    if not language:
        return "en_US"

    if available_languages and language in available_languages:
        return language

    normalized = str(language).replace("-", "_")
    alias = language_aliases.get(normalized.lower())
    if alias:
        return alias

    if available_languages and normalized in available_languages:
        return normalized

    return normalized


def load_translations():
    global dictionary, languages
    dictionary = {}
    languages = ["auto"]

    # Check the settings which translation to load
    language = get_language_from_settings()

    with open(translations_file, 'r', encoding="utf8") as csv_file:
        csv_reader = csv.DictReader(csv_file, delimiter=',')
        if not csv_reader:
            return

        fieldnames = csv_reader.fieldnames or []
        language = normalize_language(language, fieldnames)
        if language not in fieldnames:
            language = "en_US"

        for i, row in enumerate(csv_reader):
            # print(row)
            text = row.get(language)
            if not text:
                text = row.get('en_US')
            dictionary[row['name']] = text

            # get all current languages
            if i == 0:
                for key in row.keys():
                    if '_' in key:
                        languages.append(key)

    apply_maintained_translation_overrides(language)
    check_missing_translations()


def t(phrase: str, *args, **kwargs):
    # Translate the given phrase into Blender's current language.
    output = dictionary.get(phrase)
    if output is None:
        if verbose:
            print('Warning: Unknown phrase: ' + phrase)
        return phrase

    try:
        return output.format(*args, **kwargs)
    except (IndexError, KeyError, ValueError) as e:
        if verbose:
            print('Warning: Could not format phrase: ' + phrase + ' (' + str(e) + ')')
        return output


def check_missing_translations():
    for key, value in dictionary.items():
        if not value and verbose:
            print('Translations en_US: Value missing for key: ' + key)


def get_languages_list(self, context):
    choices = []

    for language in languages:
        # 1. Will be returned by context.scene
        # 2. Will be shown in lists
        # 3. will be shown in the hover description (below description)
        choices.append((language, language_labels.get(language, language), language))

    bpy.types.Object.Enum = choices
    return bpy.types.Object.Enum


def update_ui(self, context):
    from . import settings
    if settings.update_settings_data():
        reload_scripts()


def get_language_from_settings():
    """Select a language even when preferences are missing or unreadable during registration."""
    try:
        with open(settings_file, encoding="utf8") as file:
            settings_data = json.load(file)
    except FileNotFoundError:
        print("SETTINGS FILE NOT FOUND!")
        return
    except (json.JSONDecodeError, UnicodeDecodeError):
        print("ERROR FOUND IN SETTINGS FILE")
        return

    if not isinstance(settings_data, dict) or not settings_data:
        print("NO DATA IN SETTINGS FILE")
        return

    lang = settings_data.get("ui_lang")
    if not isinstance(lang, str) or not lang or "auto" in lang.lower():
        return normalize_language(locale)

    return normalize_language(lang)


def reload_scripts():
    for mod in addon_utils.modules():
        if getattr(mod, 'bl_info', {}).get('name') == 'Cats Blender Plugin':
            # importlib.reload(mod)
            # bpy.ops.wm.addon_enable(module=mod.__name__)
            # bpy.ops.preferences.addon_disable(module=mod.__name__)
            # bpy.ops.preferences.addon_enable(module=mod.__name__)
            bpy.ops.script.reload()
            break


load_translations()


@register_wrap
class DownloadTranslations(bpy.types.Operator):
    bl_idname = 'cats_translations.download_latest'
    bl_label = t('DownloadTranslations.label')
    bl_description = t('DownloadTranslations.desc')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        self.report({'INFO'}, t('DownloadTranslations.disabled'))
        return {'CANCELLED'}

        # Download csv
        print('DOWNLOAD FILE')
        try:
            ssl._create_default_https_context = ssl._create_unverified_context
            urllib.request.urlretrieve(translation_download_link, translations_file)
        except urllib.error.URLError:
            print("TRANSLATIONS FILE COULD NOT BE DOWNLOADED")
            self.report({'ERROR'}, "TRANSLATIONS FILE COULD NOT BE DOWNLOADED, check your internet connection")
            return {'CANCELLED'}
        print('DOWNLOAD FINISHED')

        reload_scripts()

        self.report({'INFO'}, "Successfully downloaded the translations")
        return {'FINISHED'}
