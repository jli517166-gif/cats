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
        "ModelSettings.section.protection": "Protection",
        "ModelSettings.section.custom": "Repair Items",
        "Scene.repair_model_scope.label": "Repair Scope",
        "Scene.repair_model_scope.desc": "Choose the repair preset. Each preset checks rest axes on detected FBX/XPS rigs without animation, constraints, or poses.",
        "Scene.repair_model_scope.full.label": "Full Repair (Export)",
        "Scene.repair_model_scope.full.desc": "Prepare for export and merge or remove bones. Use Safe Rig Repair to retain the original bones.",
        "Scene.repair_model_scope.safe.label": "Safe Rig Repair",
        "Scene.repair_model_scope.safe.desc": "Keep the original bones and IK/FK. Correct verified rest axes on unanimated FBX/XPS rigs.",
        "Scene.repair_model_scope.vrchat.label": "VRChat Repair",
        "Scene.repair_model_scope.vrchat.desc": "Prepare shaders and skin binding for Unity Humanoid FBX export",
        "Scene.repair_model_scope.vrm.label": "VRM Repair",
        "Scene.repair_model_scope.vrm.desc": "Configure VRM Humanoid and preserve existing VRM expressions",
        "Scene.repair_model_scope.animation.label": "Animation Repair",
        "Scene.repair_model_scope.animation.desc": "Restore missing skin bindings and keep the original rig and actions",
        "FixArmature.target.object_mode": "Switch to Object Mode before starting this repair.",
        "FixArmature.mmd.physics_policy": "PMX/MMD repair removes rigid bodies and joints in every preset.",
        "FixArmature.mmd.physics_only": "Removed MMD rigid bodies, joints and associated helpers.",
        "FixArmature.animation.result": "Restored %d missing skin bindings and kept the animation rig",
        "FixArmature.vrm.incomplete": "VRM mapped %d bones. Review %d mapping issues in the console.",
        "FixArmature.vrm.result": "VRM Humanoid mapping validated with %d assigned bones",
        "FixArmature.vrchat.result": "Prepared %d meshes. Use Export VRChat FBX for Unity Humanoid.",
        "ExportModel.vrchat.label": "Export VRChat FBX",
        "ExportModel.vrchat.no_visible_mesh": "The selected avatar has no visible mesh to export.",
        "Scene.repair_model_scope.axes.label": "Bone Axes Only",
        "Scene.repair_model_scope.axes.desc": "Align verified humanoid and FBX accessory bones on a rig with no pose, constraints or animation",
        "FixArmature.axes.protected": "Bone axes kept because this rig has constraints, animation or a pose",
        "FixArmature.axes.result": "Aligned %d of %d verified joint axes",
        "Scene.repair_model_scope.simple.label": "Simple Skeleton",
        "Scene.repair_model_scope.simple.desc": "Keep main and essential deform bones; remove IK/FK controls and merge helper weights",
        "Scene.repair_model_scope.simple.no_controls": "Simple Skeleton removes IK/FK bones and constraints",
        "Scene.repair_model_scope.armature.label": "Armature Only",
        "Scene.repair_model_scope.armature.desc": "Standardize names, hierarchy and binding for export. This can merge or remove bones.",
        "Scene.repair_model_scope.weights.label": "Weights Only",
        "Scene.repair_model_scope.weights.desc": "Repair vertex groups and armature binding with minimal scene cleanup",
        "Scene.repair_model_scope.materials.label": "Materials Only",
        "Scene.repair_model_scope.materials.desc": "Repair shaders and UVs, and check verified rest axes on FBX/XPS rigs",
        "Scene.repair_model_scope.cleanup.label": "Cleanup Only",
        "Scene.repair_model_scope.cleanup.desc": "Remove unused objects and check verified rest axes on FBX/XPS rigs",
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
        "Scene.repair_hierarchy.desc": "Repair parent child relationships for common avatar rigs",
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
        "ModelSettings.section.protection": "保护",
        "ModelSettings.section.custom": "修复项目",
        "Scene.repair_model_scope.label": "修复范围",
        "Scene.repair_model_scope.desc": "选择修复预设。各预设均检查识别出的无动画、无约束、静置 FBX/XPS 骨架。",
        "Scene.repair_model_scope.full.label": "完整修复（导出，可能删骨）",
        "Scene.repair_model_scope.full.desc": "为导出整理模型，可能合并或删除骨骼。需保留原骨骼时请选择安全骨架修复。",
        "Scene.repair_model_scope.safe.label": "安全骨架修复（保骨）",
        "Scene.repair_model_scope.safe.desc": "保留原骨骼和 IK/FK，对无动画的 FBX/XPS 校正可验证的静置骨轴",
        "Scene.repair_model_scope.vrchat.label": "VRChat 修复",
        "Scene.repair_model_scope.vrchat.desc": "修复材质与蒙皮，准备 Unity Humanoid FBX 导出",
        "Scene.repair_model_scope.vrm.label": "VRM 修复",
        "Scene.repair_model_scope.vrm.desc": "配置 VRM 人形映射，保留已有 VRM 表情",
        "Scene.repair_model_scope.animation.label": "动画修复",
        "Scene.repair_model_scope.animation.desc": "补回缺失的蒙皮绑定，保留原骨架和动作",
        "FixArmature.target.object_mode": "请先切换到物体模式再运行修复。",
        "FixArmature.mmd.physics_policy": "所有修复模式都会删除 PMX/MMD 模型的刚体和关节。",
        "FixArmature.mmd.physics_only": "已删除 MMD 刚体、关节和关联辅助对象。",
        "FixArmature.animation.result": "已补回 %d 个蒙皮绑定，保留原动画骨架",
        "FixArmature.vrm.incomplete": "已配置 %d 个 VRM 骨骼槽，控制台有 %d 个映射问题可核对。",
        "FixArmature.vrm.result": "VRM 人形映射通过检查，已配置 %d 个骨骼槽",
        "FixArmature.vrchat.result": "已准备 %d 个网格。请使用「导出 VRChat FBX」进入 Unity 流程。",
        "ExportModel.vrchat.label": "导出 VRChat FBX",
        "ExportModel.vrchat.no_visible_mesh": "当前角色没有可导出的可见网格。",
        "Scene.repair_model_scope.axes.label": "仅校正骨轴（保骨）",
        "Scene.repair_model_scope.axes.desc": "校正有明确依据的人形骨与 FBX 辅助骨，适用于无约束、无动画且处于静置的骨架",
        "FixArmature.axes.protected": "骨架已有约束、动画或姿势，已保留原轴向",
        "FixArmature.axes.result": "已校正 %d 根骨轴，共检查 %d 个关节",
        "Scene.repair_model_scope.simple.label": "简单骨架",
        "Scene.repair_model_scope.simple.desc": "保留主骨架和必要形变骨，移除 IK/FK 控制骨并融合辅助骨权重",
        "Scene.repair_model_scope.simple.no_controls": "简单骨架会移除 IK/FK 骨骼和约束",
        "Scene.repair_model_scope.armature.label": "仅骨架",
        "Scene.repair_model_scope.armature.desc": "为导出规范骨骼命名、层级和绑定，可能合并或删除骨骼",
        "Scene.repair_model_scope.weights.label": "仅权重",
        "Scene.repair_model_scope.weights.desc": "修复顶点组和骨架绑定",
        "Scene.repair_model_scope.materials.label": "仅材质",
        "Scene.repair_model_scope.materials.desc": "修复材质、着色器和异常 UV，并检查 FBX/XPS 的静置骨轴",
        "Scene.repair_model_scope.cleanup.label": "仅清理",
        "Scene.repair_model_scope.cleanup.desc": "清理无用对象，并检查 FBX/XPS 的静置骨轴",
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
        "Scene.repair_hierarchy.desc": "修复常见模型骨架的父子层级",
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
