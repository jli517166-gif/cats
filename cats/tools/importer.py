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

# Code author: Hotox
# Repo: https://github.com/michaeldegroot/cats-blender-plugin

import os
import bpy
import copy
import zipfile
import platform
import webbrowser
import addon_utils
import bpy_extras.io_utils

from .. import globs
from . import armature_manual
from . import common as Common
from . import model_profile
from . import settings as Settings
from . import fbx_patch as Fbx_patch
from .fbx_materials import fbx_materials
from . import humanoid_export
from . import unity_texture_package
from . import vrm_setup
from .fbx_humanoid_order import prioritize_limb_children
from .common import version_2_79_or_older
from .register import register_wrap
from .translations import t

mmd_tools_installed = False
try:
    import mmd_tools_local
    mmd_tools_installed = True
except:
    pass

current_blender_version = str(bpy.app.version[:2])[1:-1].replace(', ', '.')

# In blender 2.79 this string gets cut off after char 63, so don't go over that limit
# Bug Report: https://blender.stackexchange.com/questions/110788/file-browser-filter-not-working-correctly
#             <                                                               > Don't go outside these brackets
formats_279 = '*.pm*;*.xps;*.mesh;*.ascii;*.smd;*.qc;*.fbx;*.dae;*.vrm;*.zip'
formats = '*.pmx;*.pmd;*.xps;*.mesh;*.ascii;*.smd;*.qc;*.qci;*.vta;*.dmx;*.fbx;*.dae;*.vrm;*.zip'
format_list = formats.replace('*.', '').split(';')
zip_files = {}


@register_wrap
class ImportAnyModel(bpy.types.Operator, bpy_extras.io_utils.ImportHelper):
    bl_idname = 'cats_importer.import_any_model'
    bl_label = t('ImportAnyModel.label')
    if version_2_79_or_older():
        bl_description = t('ImportAnyModel.desc2.79')
    else:
        bl_description = t('ImportAnyModel.desc2.8')
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    files = bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    directory = bpy.props.StringProperty(maxlen=1024, subtype='FILE_PATH', options={'HIDDEN', 'SKIP_SAVE'})

    filter_glob = bpy.props.StringProperty(default=formats_279 if version_2_79_or_older() else formats, options={'HIDDEN'})
    text1 = bpy.props.BoolProperty(
        name=t('ImportAnyModel.importantInfo.label'),
        description=t('ImportAnyModel.importantInfo.desc'),
        default=False
    )

    def execute(self, context):
        global zip_files
        zip_files = {}
        has_zip_file = False

        Common.remove_unused_objects()

        # Make sure that the first layer is visible
        if hasattr(context.scene, 'layers'):
            context.scene.layers[0] = True

        # Save all current objects to check which armatures got added by the importer
        pre_import_objects = [obj for obj in bpy.data.objects if obj.type == 'ARMATURE']

        # Import the files using their corresponding importer
        if self.directory:
            for f in self.files:
                file_name = f.name
                self.import_file(self.directory, file_name)
                if file_name.lower().endswith('.zip'):
                    has_zip_file = True
        # If this operator is called with no directory but a filepath argument, import that
        elif self.filepath:
            file_name = os.path.basename(self.filepath)
            print(self.filepath)
            self.import_file(os.path.dirname(self.filepath), file_name)
            # a zip passed through filepath has to start the extraction step as well,
            # otherwise nothing at all is imported
            if file_name.lower().endswith('.zip'):
                has_zip_file = True

        if has_zip_file:
            if not zip_files:
                Common.show_error(4, [t('ImportAnyModel.error.emptyZip')])

            # Import all models from zip files that contain only one importable model
            remove_keys = []
            for zip_path, files in copy.deepcopy(zip_files).items():
                context.scene.zip_content = zip_path + ' ||| ' + files[0]
                if len(files) == 1:
                    ImportAnyModel.extract_file()
                    remove_keys.append(zip_path)

            # Remove the models from zip file list that got already imported
            for key in remove_keys:
                zip_files.pop(key)

            # Only if a zip contains more than one model, open the zip model selection popup
            if zip_files.keys():
                bpy.ops.cats_importer.zip_popup('INVOKE_DEFAULT')

        # Create list of armatures that got added during import, select them in cats and fix their bone orientations if necessary
        fix_armatures_post_import(pre_import_objects)

        return {'FINISHED'}

    @staticmethod
    def import_file(directory, file_name):
        """Remember the real format on each newly imported rig, including archive members."""
        profile = model_profile.imported_profile(file_name)
        existing = {obj for obj in bpy.data.objects if obj.type == 'ARMATURE'} if profile else set()
        ImportAnyModel._import_file(directory, file_name)
        if profile:
            imported = [obj for obj in bpy.data.objects if obj.type == 'ARMATURE' and obj not in existing]
            for armature in imported:
                armature[model_profile.IMPORT_PROFILE] = profile
            print('Recorded %s import profile for %d rig(s).' % (profile, len(imported)))

    @staticmethod
    def _import_file(directory, file_name):
        """Dispatch using the file suffix before associating the resulting armature with it."""
        file_path = os.path.join(directory, file_name)
        file_ending = file_name.split('.')[-1].lower()

        # MMD
        if file_ending == 'pmx' or file_ending == 'pmd':
            try:
                bpy.ops.mmd_tools.import_model('EXEC_DEFAULT',
                                               files=[{'name': file_name}],
                                               directory=directory,
                                               scale=0.08,
                                               types={'MESH', 'ARMATURE', 'MORPHS'},
                                               log_level='WARNING')
            except AttributeError:
                bpy.ops.mmd_tools.import_model('INVOKE_DEFAULT')
            except (TypeError, ValueError):
                bpy.ops.mmd_tools.import_model('INVOKE_DEFAULT')

        # XNALara
        elif file_ending == 'xps' or file_ending == 'mesh' or file_ending == 'ascii':
            try:
                if version_2_79_or_older():
                    bpy.ops.xps_tools.import_model('EXEC_DEFAULT',
                                                   filepath=file_path,
                                                   colorizeMesh=False)
                else:
                    bpy.ops.xps_tools.import_model('EXEC_DEFAULT',
                                                   filepath=file_path)
            except AttributeError:
                bpy.ops.cats_importer.install_xps('INVOKE_DEFAULT')

        # Source Engine
        elif file_ending == 'smd' or file_ending == 'qc' or file_ending == 'qci' or file_ending == 'vta' or file_ending == 'dmx':
            try:
                bpy.ops.import_scene.smd('EXEC_DEFAULT',
                                         files=[{'name': file_name}],
                                         directory=directory)
            except AttributeError:
                bpy.ops.cats_importer.install_source('INVOKE_DEFAULT')

        # FBX
        elif file_ending == 'fbx':

            # Enable fbx if it isn't enabled yet
            fbx_is_enabled = addon_utils.check('io_scene_fbx')[1]
            if not fbx_is_enabled:
                addon_utils.enable('io_scene_fbx')

            try:
                bpy.ops.import_scene.fbx('EXEC_DEFAULT',
                                         filepath=file_path,
                                         automatic_bone_orientation=False,  # Is true better? There are issues with True
                                         use_prepost_rot=False,
                                         use_anim=False)
            except (TypeError, ValueError):
                bpy.ops.import_scene.fbx('INVOKE_DEFAULT')
            except RuntimeError as e:
                if 'unsupported, must be 7100 or later' in str(e):
                    Common.show_error(6.2, [t('ImportAnyModel.error.unsupportedFBX')])
                print(str(e))

        # VRM
        elif file_ending == 'vrm':
            pre_import_armatures = [obj for obj in bpy.data.objects if obj.type == 'ARMATURE']
            pre_import_meshes = [obj for obj in bpy.data.objects if obj.type == 'MESH']

            try:
                import_result = bpy.ops.import_scene.vrm('EXEC_DEFAULT',
                                                         filepath=file_path)
            except (TypeError, ValueError):
                bpy.ops.import_scene.vrm('INVOKE_DEFAULT')
                return
            except AttributeError:
                bpy.ops.cats_importer.install_vrm('INVOKE_DEFAULT')
                return

            post_import_armatures = [obj for obj in bpy.data.objects if obj.type == 'ARMATURE' and obj not in pre_import_armatures]
            post_import_meshes = [obj for obj in bpy.data.objects if obj.type == 'MESH' and obj not in pre_import_meshes]

            if len(post_import_armatures) == 0 and len(post_import_meshes) == 0:
                # The VRM add-on cancels (instead of raising) when a file forbids editing because
                # of its licence or uses an unsupported VRM version. Without this message the
                # import just looked like nothing happened at all.
                print('VRM import of %s returned %s and imported nothing.' % (file_name, import_result))
                try:
                    Common.show_error(6.2, [t('ImportAnyModel.error.vrmFailed'), file_name])
                except Exception as e:
                    print('Could not show the VRM import error: ' + str(e))

            if len(post_import_armatures) != 1:
                return

            # Set imported vrm armature as the parent for the imported meshes
            post_import_armature = post_import_armatures[0]
            for mesh in post_import_meshes:
                mesh.parent = post_import_armature

        # DAE
        elif file_ending == 'dae':
            try:
                bpy.ops.wm.collada_import('EXEC_DEFAULT',
                                          filepath=file_path,
                                          fix_orientation=True,
                                          auto_connect=True)
            except (TypeError, ValueError):
                bpy.ops.wm.collada_import('INVOKE_DEFAULT')

        # ZIP
        elif file_ending == 'zip':
            with zipfile.ZipFile(file_path, 'r') as zipObj:
                global zip_files

                # Check content of zip for importable models
                for content in zipObj.namelist():
                    content_name = os.path.basename(content)
                    content_format = content_name.split('.')[-1]
                    if content_format.lower() in format_list:
                        if not zip_files.get(file_path):
                            zip_files[file_path] = []
                        zip_files[file_path].append(content)

    @staticmethod
    def extract_file():
        zip_id = bpy.context.scene.zip_content.split(' ||| ')
        zip_path = zip_id[0]
        zip_extract_path = '.'.join(zip_path.split('.')[:-1])
        model_path = encode_str(zip_id[1])
        model_path_full = os.path.join(zip_extract_path, model_path)
        model_dir = os.path.dirname(model_path_full)
        model_file_name = os.path.basename(model_path_full)

        # Extract the
        with zipfile.ZipFile(zip_path, 'r') as zipObj:
            for member in zipObj.infolist():
                member.filename = encode_str(member.filename)
                zipObj.extract(member, path=zip_extract_path)

        ImportAnyModel.import_file(model_dir, model_file_name)


def fix_bone_orientations(armature):
    Common.unselect_all()
    Common.set_active(armature)
    Common.switch('EDIT')

    fix_bones = True

    # Check if all the bones are pointing in the same direction
    for bone in armature.data.edit_bones:
        equal_axis_count = 0
        if bone.head[0] == bone.tail[0]:
            equal_axis_count += 1
        if bone.head[1] == bone.tail[1]:
            equal_axis_count += 1
        if bone.head[2] == bone.tail[2]:
            equal_axis_count += 1

        # If the bone points to more than one direction, don't fix the armatures bones
        if equal_axis_count < 2:
            fix_bones = False

    if fix_bones:
        Common.fix_bone_orientations(armature)
    Common.switch('OBJECT')


def fix_armatures_post_import(pre_import_objects):
    arm_added_during_import = [obj for obj in bpy.data.objects if obj.type == 'ARMATURE' and obj not in pre_import_objects]
    for armature in arm_added_during_import:
        print('Added: ', armature.name)
        bpy.context.scene.armature = armature.name
        fix_bone_orientations(armature)

        # Set better bone view
        # NOTE: mmd_tools aliases Object.draw_type to Object.display_type, so the legacy
        # 'WIRE' value would hide every bone in the 3D view on Blender 2.80+.
        if version_2_79_or_older() and hasattr(armature, 'draw_type'):
            armature.draw_type = 'WIRE'
        elif getattr(armature, 'display_type', None) == 'WIRE':
            armature.display_type = 'SOLID'
        if version_2_79_or_older():
            armature.show_x_ray = True
        else:
            armature.show_in_front = True


@register_wrap
class ZipPopup(bpy.types.Operator):
    bl_idname = "cats_importer.zip_popup"
    bl_label = t('ZipPopup.label')
    bl_description = t('ZipPopup.desc')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        # Save all current objects to check which armatures got added by the importer
        pre_import_objects = [obj for obj in bpy.data.objects if obj.type == 'ARMATURE']

        # Import the file
        ImportAnyModel.extract_file()

        # Create list of armatures that got added during import, select them in cats and fix their bone orientations if necessary
        fix_armatures_post_import(pre_import_objects)

        return {'FINISHED'}

    def invoke(self, context, event):
        dpi_value = Common.get_user_preferences().system.dpi
        return context.window_manager.invoke_props_dialog(self, width=dpi_value * 6)

    def check(self, context):
        # Important for changing options
        return False

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)

        row = col.row(align=True)
        row.scale_y = 0.9
        row.label(text=t('ZipPopup.selectModel1'))
        row = col.row(align=True)
        row.scale_y = 0.9
        row.label(text=t('ZipPopup.selectModel2'))

        col.separator()
        row = col.row(align=True)
        row.scale_y = 1.3
        row.prop(context.scene, 'zip_content')


def get_zip_content(self, context):
    choices = []

    for zip_path, files in zip_files.items():
        for file_path in files:
            file_id = zip_path + ' ||| ' + file_path
            file_name = os.path.basename(file_path)
            zip_name = os.path.basename(zip_path)

            # 1. Will be returned by context.scene
            # 2. Will be shown in lists
            # 3. will be shown in the hover description (below description)
            choices.append((
                file_id,
                encode_str(file_name),
                t('get_zip_content.choose', model=encode_str(file_name), zipName=encode_str(zip_name))))

    if len(choices) == 0:
        choices.append(('None', 'None', 'None'))

    bpy.types.Object.Enum = sorted(choices, key=lambda x: tuple(x[0].lower()))
    return bpy.types.Object.Enum


def encode_str(s):
    try:
        s = s.encode('cp437').decode('cp932')
    except UnicodeEncodeError:
        pass
    return s


@register_wrap
class ModelsPopup(bpy.types.Operator):
    bl_idname = "cats_importer.model_popup"
    bl_label = t('ModelsPopup.label')
    bl_description = t('ModelsPopup.desc')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        dpi_value = Common.get_user_preferences().system.dpi
        return context.window_manager.invoke_props_dialog(self, width=dpi_value * 3)

    def check(self, context):
        # Important for changing options
        return True

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)

        row = col.row(align=True)
        row.scale_y = 1.3
        row.operator(ImportMMD.bl_idname)
        row.operator(ImportXPS.bl_idname)
        row = col.row(align=True)
        row.scale_y = 1.3
        row.operator(ImportSource.bl_idname)
        row.operator(ImportFBX.bl_idname)
        row = col.row(align=True)
        row.scale_y = 1.3
        row.operator(ImportVRM.bl_idname)


@register_wrap
class ImportMMD(bpy.types.Operator):
    bl_idname = 'cats_importer.import_mmd'
    bl_label = t('ImportMMD.label')
    bl_description = t('ImportMMD.desc')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        Common.remove_unused_objects()

        # Make sure that the first layer is visible
        if hasattr(context.scene, 'layers'):
            context.scene.layers[0] = True

        if not mmd_tools_installed:
            bpy.ops.cats_importer.enable_mmd('INVOKE_DEFAULT')
            return {'FINISHED'}

        try:
            bpy.ops.mmd_tools.import_model('INVOKE_DEFAULT',
                                           scale=0.08,
                                           types={'MESH', 'ARMATURE', 'MORPHS'},
                                           log_level='WARNING')
        except AttributeError:
            bpy.ops.cats_importer.enable_mmd('INVOKE_DEFAULT')
        except (TypeError, ValueError):
            bpy.ops.mmd_tools.import_model('INVOKE_DEFAULT')

        return {'FINISHED'}


@register_wrap
class ImportXPS(bpy.types.Operator):
    bl_idname = 'cats_importer.import_xps'
    bl_label = t('ImportXPS.label')
    bl_description = t('ImportXPS.desc')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        Common.remove_unused_objects()

        # Make sure that the first layer is visible
        if hasattr(context.scene, 'layers'):
            context.scene.layers[0] = True

        try:
            if version_2_79_or_older():
                bpy.ops.xps_tools.import_model('INVOKE_DEFAULT', colorizeMesh=False)
            else:
                bpy.ops.xps_tools.import_model('INVOKE_DEFAULT')
        except AttributeError:
            bpy.ops.cats_importer.install_xps('INVOKE_DEFAULT')

        return {'FINISHED'}


@register_wrap
class ImportSource(bpy.types.Operator):
    bl_idname = 'cats_importer.import_source'
    bl_label = t('ImportSource.label')
    bl_description = t('ImportSource.desc')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        Common.remove_unused_objects()

        # Make sure that the first layer is visible
        if hasattr(context.scene, 'layers'):
            context.scene.layers[0] = True

        try:
            bpy.ops.import_scene.smd('INVOKE_DEFAULT')
        except AttributeError:
            bpy.ops.cats_importer.install_source('INVOKE_DEFAULT')

        return {'FINISHED'}


@register_wrap
class ImportFBX(bpy.types.Operator):
    bl_idname = 'cats_importer.import_fbx'
    bl_label = t('ImportFBX.label')
    bl_description = t('ImportFBX.desc')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        Common.remove_unused_objects()

        # Make sure that the first layer is visible
        if hasattr(context.scene, 'layers'):
            context.scene.layers[0] = True

        # Enable fbx if it isn't enabled yet
        fbx_is_enabled = addon_utils.check('io_scene_fbx')[1]
        if not fbx_is_enabled:
            addon_utils.enable('io_scene_fbx')

        try:
            bpy.ops.import_scene.fbx('INVOKE_DEFAULT',
                                     automatic_bone_orientation=False,
                                     use_prepost_rot=False,
                                     use_anim=False)
        except (TypeError, ValueError):
            bpy.ops.import_scene.fbx('INVOKE_DEFAULT')

        return {'FINISHED'}


@register_wrap
class ConfigureVRMHumanoid(bpy.types.Operator):
    """Keep authored VRM mappings and fill verified gaps before the native exporter runs."""

    bl_idname = 'cats_importer.configure_vrm_humanoid'
    bl_label = t('ConfigureVRMHumanoid.label')
    bl_description = t('ConfigureVRMHumanoid.desc')
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        """Wait for Object Mode so existing rig editing and selection are undisturbed."""
        armature = Common.get_armature()
        return armature is not None and armature.mode == 'OBJECT'

    def execute(self, context):
        """Use native auto assignment for blank rigs and keep established mappings."""
        armature = Common.get_armature()
        extension = getattr(armature.data, 'vrm_addon_extension', None)
        if extension is None:
            self.report({'WARNING'}, t('ConfigureVRMHumanoid.missing_addon'))
            return {'CANCELLED'}
        result, counts = vrm_setup.configure_humanoid(armature)
        if result == {'FINISHED'}:
            self.report({'INFO'}, t('ConfigureVRMHumanoid.result') % counts)
        return result


@register_wrap
class ImportVRM(bpy.types.Operator):
    bl_idname = 'cats_importer.import_vrm'
    bl_label = t('ImportVRM.label')
    bl_description = t('ImportVRM.desc')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        Common.remove_unused_objects()

        # Make sure that the first layer is visible
        if hasattr(context.scene, 'layers'):
            context.scene.layers[0] = True

        try:
            bpy.ops.import_scene.vrm('INVOKE_DEFAULT')
        except AttributeError:
            bpy.ops.cats_importer.install_vrm('INVOKE_DEFAULT')

        return {'FINISHED'}


@register_wrap
class InstallXPS(bpy.types.Operator):
    bl_idname = "cats_importer.install_xps"
    bl_label = t('InstallXPS.label')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        dpi_value = Common.get_user_preferences().system.dpi
        return context.window_manager.invoke_props_dialog(self, width=dpi_value * 4.5)

    def check(self, context):
        # Important for changing options
        return True

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)

        # row = col.row(align=True)
        # row.label(text="The plugin 'XPS Tools' is required for this function.")
        col.separator()
        row = col.row(align=True)
        row.label(text=t('InstallX.pleaseInstall1'))
        row = col.row(align=True)
        row.label(text=t('InstallX.pleaseInstall2'))
        col.separator()
        col.separator()
        row = col.row(align=True)
        row.label(text=t('InstallX.pleaseInstall3', blenderVersion=current_blender_version), icon="INFO")
        col.separator()
        row = col.row(align=True)
        row.operator(XpsToolsButton.bl_idname, icon=globs.ICON_URL)


@register_wrap
class InstallSource(bpy.types.Operator):
    bl_idname = "cats_importer.install_source"
    bl_label = t('InstallSource.label')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        dpi_value = Common.get_user_preferences().system.dpi
        return context.window_manager.invoke_props_dialog(self, width=dpi_value * 4.5)

    def check(self, context):
        # Important for changing options
        return True

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)

        # row = col.row(align=True)
        # row.label(text="The plugin 'Source Tools' is required for this function.")
        col.separator()
        row = col.row(align=True)
        row.label(text=t('InstallX.pleaseInstall1'))
        row = col.row(align=True)
        row.label(text=t('InstallX.pleaseInstall2'))
        col.separator()
        col.separator()
        row = col.row(align=True)
        row.label(text=t('InstallX.pleaseInstall3', blenderVersion=current_blender_version), icon="INFO")
        col.separator()
        row = col.row(align=True)
        row.operator(SourceToolsButton.bl_idname, icon=globs.ICON_URL)


@register_wrap
class InstallVRM(bpy.types.Operator):
    bl_idname = "cats_importer.install_vrm"
    bl_label = t('InstallVRM.label')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        dpi_value = Common.get_user_preferences().system.dpi
        return context.window_manager.invoke_props_dialog(self, width=dpi_value * 4.5)

    def check(self, context):
        # Important for changing options
        return True

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)

        # row = col.row(align=True)
        # row.label(text="The plugin 'VRM Importer' is required for this function.")
        col.separator()
        row = col.row(align=True)
        row.label(text=t('InstallX.pleaseInstall1'))
        row = col.row(align=True)
        row.label(text=t('InstallX.pleaseInstallTesting'))
        col.separator()
        row = col.row(align=True)
        row.label(text=t('InstallX.pleaseInstall2'))
        col.separator()
        row = col.row(align=True)
        row.operator(VrmToolsButton.bl_idname, icon=globs.ICON_URL)


@register_wrap
class EnableMMD(bpy.types.Operator):
    bl_idname = "cats_importer.enable_mmd"
    bl_label = t('EnableMMD.label')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        dpi_value = Common.get_user_preferences().system.dpi
        return context.window_manager.invoke_props_dialog(self, width=dpi_value * 4)

    def check(self, context):
        # Important for changing options
        return True

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)

        row = col.row(align=True)
        row.label(text=t('EnableMMD.required1'))
        row = col.row(align=True)
        row.label(text=t('EnableMMD.required2'))


# def popup_install_xps(self, context):
#     layout = self.layout
#     col = layout.column(align=True)
#
#     row = col.row(align=True)
#     row.label(text="The plugin 'XPS Tools' is required for this function.")
#     col.separator()
#     row = col.row(align=True)
#     row.label(text="If it is not enabled please enable it in your User Preferences.")
#     row = col.row(align=True)
#     row.label(text="If it is not installed please click here to download it and then install it manually.")
#     col.separator()
#     row = col.row(align=True)
#     row.operator('importer.download_xps_tools', icon=globs.ICON_URL)
#
#
# def popup_install_source(self, context):
#     layout = self.layout
#     col = layout.column(align=True)
#
#     row = col.row(align=True)
#     row.label(text="The plugin 'Blender Source Tools' is required for this function.")
#     col.separator()
#     row = col.row(align=True)
#     row.label(text="If it is not enabled please enable it in your User Preferences.")
#     row = col.row(align=True)
#     row.label(text="If it is not installed please click here to download it and then install it manually.")
#     col.separator()
#     row = col.row(align=True)
#     row.operator('importer.download_source_tools', icon=globs.ICON_URL)
#
#
# def popup_install_vrm(self, context):
#     layout = self.layout
#     col = layout.column(align=True)
#
#     row = col.row(align=True)
#     row.label(text="The plugin 'VRM Importer' is required for this function.")
#     col.separator()
#     row = col.row(align=True)
#     row.label(text="If it is not enabled please enable it in your User Preferences.")
#     row = col.row(align=True)
#     row.label(text="Currently you have to select 'Testing' in the addons settings")
#     row = col.row(align=True)
#     row.label(text="If it is not installed please click here to download it and then install it manually.")
#     col.separator()
#     row = col.row(align=True)
#     row.operator('importer.download_vrm', icon=globs.ICON_URL)


@register_wrap
class XpsToolsButton(bpy.types.Operator):
    bl_idname = 'cats_importer.download_xps_tools'
    bl_label = t('XpsToolsButton.label')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        webbrowser.open(t('XpsToolsButton.URL'))

        self.report({'INFO'}, t('XpsToolsButton.success'))
        return {'FINISHED'}


@register_wrap
class SourceToolsButton(bpy.types.Operator):
    bl_idname = 'cats_importer.download_source_tools'
    bl_label = t('SourceToolsButton.label')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        webbrowser.open(t('SourceToolsButton.URL'))

        self.report({'INFO'}, t('SourceToolsButton.success'))
        return {'FINISHED'}


@register_wrap
class VrmToolsButton(bpy.types.Operator):
    bl_idname = 'cats_importer.download_vrm'
    bl_label = t('VrmToolsButton.label')
    bl_options = {'INTERNAL'}

    def execute(self, context):
        if Common.version_2_79_or_older():
            webbrowser.open(t('VrmToolsButton.URL_2.79'))
        else:
            webbrowser.open(t('VrmToolsButton.URL_2.8'))

        self.report({'INFO'}, t('VrmToolsButton.success'))
        return {'FINISHED'}


# Export checks
_meshes_count = 0
_tris_count = 0
_mat_list = []
_broken_shapes = []
_textures_found = False
_eye_meshes_not_named_body = []

max_mats = 4
max_tris = 70000
max_meshes_light = 2
max_meshes_hard = 8


def _vrchat_avatar_objects(context, armature_name):
    """Limit the VRChat path to one posed rig's visible meshes in a multi-avatar scene."""
    rig = context.view_layer.objects.get(armature_name)
    if rig is None or rig.type != 'ARMATURE':
        return ()
    meshes = Common.get_meshes_objects(armature_name=rig.name, check=False)
    return (rig, *(mesh for mesh in meshes
                   if context.view_layer.objects.get(mesh.name) == mesh and mesh.visible_get()
                   and getattr(mesh, 'mmd_type', None) != 'RIGID_BODY'))


@register_wrap
class ExportModel(bpy.types.Operator, bpy_extras.io_utils.ExportHelper):
    bl_idname = 'cats_importer.export_model'
    bl_label = t('ExportModel.label')
    bl_description = t('ExportModel.desc')
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    action = bpy.props.EnumProperty(
        items=(('CHECK', '', 'Please Ignore'),
               ('NO_CHECK', '', 'Please Ignore')))

    filename_ext = '.fbx'
    filter_glob = bpy.props.StringProperty(default='*.fbx', options={'HIDDEN'})
    use_selection = bpy.props.BoolProperty(name='Selected Objects', default=False)
    use_visible = bpy.props.BoolProperty(name='Visible Objects', default=False)
    bake_anim = bpy.props.BoolProperty(name='Bake Animation', default=False)
    embed_textures = bpy.props.BoolProperty(name='Embed Textures', default=False)
    unity_humanoid = bpy.props.BoolProperty(
        name=t('ExportModel.unity_humanoid.label'), description=t('ExportModel.unity_humanoid.desc'), default=False)
    vrchat_armature = bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    unity_texture_files = bpy.props.BoolProperty(
        name=t('ExportModel.vrchat.texture_files.label'),
        description=t('ExportModel.vrchat.texture_files.desc'), default=True)

    def draw(self, context):
        """Expose common export choices without requiring a second FBX file dialog."""
        if self.vrchat_armature:
            self.layout.prop(self, 'unity_texture_files')
            row = self.layout.row()
            row.active = not self.unity_texture_files
            row.prop(self, 'embed_textures')
            return
        for name in ('use_selection', 'use_visible', 'bake_anim', 'embed_textures'):
            self.layout.prop(self, name)
        row = self.layout.row()
        row.enabled = not self.bake_anim
        row.prop(self, 'unity_humanoid')

    def invoke(self, context, event):
        """Run preflight before the file dialog so warnings still precede export."""
        return self._run_export(context, choose_path=True)

    def execute(self, context):
        return self._run_export(context, choose_path=not self.filepath)

    def _run_export(self, context, *, choose_path):
        """Keep file selection separate from export even when Blender remembers a path."""
        target_objects = ()
        if self.vrchat_armature:
            target_objects = _vrchat_avatar_objects(context, self.vrchat_armature)
            if len(target_objects) < 2:
                self.report({'WARNING'}, t('ExportModel.vrchat.no_visible_mesh'))
                return {'CANCELLED'}
        meshes = target_objects[1:] if target_objects else Common.get_meshes_objects(check=False)

        # Check for warnings
        if not target_objects and self.action != 'NO_CHECK':
            global _meshes_count, _tris_count, _mat_list, _broken_shapes, _textures_found, _eye_meshes_not_named_body

            # Reset export checks
            _meshes_count = 0
            _tris_count = 0
            _mat_list = []
            _broken_shapes = []
            _textures_found = False
            _eye_meshes_not_named_body = []

            body_extists = False
            for mesh in meshes:
                if mesh.name == 'Body':
                    body_extists = True
                    break

            # Check for export warnings
            for mesh in meshes:
                # Check mesh count
                _meshes_count += 1

                # Check tris count
                _tris_count += len(mesh.data.polygons)

                # Check material count
                for mat_slot in mesh.material_slots:
                    if mat_slot and mat_slot.material and mat_slot.material.users and mat_slot.material.name not in _mat_list:
                        _mat_list.append(mat_slot.material.name)

                        # Check if any textures are found
                        if version_2_79_or_older():
                            if not _textures_found:
                                for tex_slot in mat_slot.material.texture_slots:
                                    if tex_slot and tex_slot.texture and tex_slot.texture.image:
                                        tex_path = bpy.path.abspath(tex_slot.texture.image.filepath)
                                        if os.path.isfile(tex_path):
                                            _textures_found = True
                                            break
                        else:
                            _textures_found = True
                            # TODO

                if Common.has_shapekeys(mesh):
                    # Check if there are broken shapekeys
                    for shapekey in mesh.data.shape_keys.key_blocks[1:]:
                        vert_count = 0
                        for vert in shapekey.data:
                            vert_count += 1
                            for coord in vert.co:
                                if coord >= 10000:
                                    _broken_shapes.append(shapekey.name)
                                    vert_count = 1000
                                    break
                            # Only check the first 10 vertices of this shapekey
                            if vert_count == 1000:
                                break

                    # Check if there are meshes with eye tracking, but are not named Body
                    if not body_extists:
                        for shapekey in mesh.data.shape_keys.key_blocks[1:]:
                            if mesh.name not in _eye_meshes_not_named_body:
                                if shapekey.name.startswith(('vrc.blink', 'vrc.lower')):
                                    _eye_meshes_not_named_body.append(mesh.name)
                                    break

            # Check if a warning should be shown
            if _meshes_count > max_meshes_light \
                    or _tris_count > max_tris \
                    or len(_mat_list) > max_mats \
                    or len(_broken_shapes) > 0 \
                    or not _textures_found and Settings.get_embed_textures()\
                    or len(_eye_meshes_not_named_body) > 0:
                bpy.ops.cats_importer.display_error('INVOKE_DEFAULT')
                return {'FINISHED'}

        # Continue if there are no errors or the check was skipped

        # Monkey patch FBX exporter again to import empty shape keys
        Fbx_patch.patch_fbx_exporter()

        # Check if copy protection is enabled
        mesh_smooth_type = 'OFF'
        protected_export = False
        for mesh in meshes:
            if protected_export:
                break
            if Common.has_shapekeys(mesh):
                for shapekey in mesh.data.shape_keys.key_blocks:
                    if shapekey.name == 'Basis Original':
                        protected_export = True
                        break
        if protected_export:
            mesh_smooth_type = 'FACE'

        embed_textures = (
            self.embed_textures if self.properties.is_property_set('embed_textures') else Settings.get_embed_textures()
        )
        if choose_path:
            if bpy.app.background:
                self.report({'ERROR'}, 'FBX export requires a file path in background mode.')
                return {'CANCELLED'}
            self.action = 'NO_CHECK'  # The file-browser callback should perform only the actual export.
            self.embed_textures = embed_textures
            return bpy_extras.io_utils.ExportHelper.invoke(self, context, None)

        objects = target_objects or (context.selected_objects if self.use_selection else context.view_layer.objects)
        if self.use_visible and not target_objects:
            objects = [obj for obj in objects if obj.visible_get()]
        texture_files = bool(target_objects) and self.unity_texture_files
        embed_textures = embed_textures or texture_files
        filepath = bpy.path.ensure_ext(bpy.path.abspath(self.filepath), self.filename_ext)
        # Native export must finish before the temporary material graph is removed.
        try:
            unity_rest_export = bool(target_objects) or (self.unity_humanoid and not self.bake_anim)
            with humanoid_export.export_scene(
                context, objects, unity_rest_export, dedicated_vrchat=bool(target_objects)
            ) as (
                    export_objects, copied), fbx_materials(export_objects), prioritize_limb_children(unity_rest_export), \
                    unity_texture_package.staged_fbx(filepath, texture_files) as output:
                if texture_files:
                    unity_texture_package.check_source_names(export_objects)
                # Static target exports use an override, so the file dialog
                # and exporter never alter the user's object selection.
                override = {'selected_objects': list(export_objects)} if target_objects and not copied else {}
                with context.temp_override(**override):
                    result = bpy.ops.export_scene.fbx(
                        'EXEC_DEFAULT', filepath=output,
                        object_types={'EMPTY', 'ARMATURE', 'MESH', 'OTHER'},
                        use_selection=(self.use_selection or bool(target_objects)) and not copied,
                        use_visible=self.use_visible and not target_objects and not copied,
                        use_mesh_modifiers=False, add_leaf_bones=False, bake_anim=self.bake_anim and not target_objects,
                        apply_scale_options='FBX_SCALE_ALL',
                        path_mode='COPY' if embed_textures else 'AUTO', embed_textures=embed_textures,
                        mesh_smooth_type=mesh_smooth_type)
                if unity_rest_export and result == {'FINISHED'}:
                    humanoid_export.write_chest_mapping(output, export_objects)
                if texture_files and result == {'FINISHED'}:
                    count = unity_texture_package.publish(output, filepath)
                    self.report({'INFO'}, t('ExportModel.vrchat.texture_files.done') % count)
                if target_objects and result == {'FINISHED'}:
                    print('Exported 1 VRChat armature and %d visible mesh(es).' % (len(meshes),))
                return result
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
            self.report({'ERROR'}, 'FBX export failed: %s' % error)
            return {'CANCELLED'}


@register_wrap
class ErrorDisplay(bpy.types.Operator):
    bl_idname = "cats_importer.display_error"
    bl_label = t('ErrorDisplay.label')
    bl_options = {'INTERNAL'}

    tris_count = 0
    mat_list = []
    mat_count = 0
    meshes_count = 0
    broken_shapes = []
    textures_found = False
    eye_meshes_not_named_body = []

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        global _meshes_count, _tris_count, _mat_list, _broken_shapes, _textures_found, _eye_meshes_not_named_body
        self.meshes_count = _meshes_count
        self.tris_count = _tris_count
        self.mat_list = _mat_list
        self.mat_count = len(_mat_list)
        self.broken_shapes = _broken_shapes
        self.textures_found = _textures_found
        self.eye_meshes_not_named_body = _eye_meshes_not_named_body

        dpi_value = Common.get_user_preferences().system.dpi
        
        width = int(dpi_value * 6.1)

        return context.window_manager.invoke_props_dialog(self, width=width)

    def check(self, context):
        # Important for changing options
        return True

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)

        if self.tris_count > max_tris:
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.polygons1'), icon='ERROR')
            col.separator()

            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.polygons2', number=str(self.tris_count)))
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.polygons3'))
            col.separator()
            col.separator()
            col.separator()

        # if self.mat_count > 10:
        #     row = col.row(align=True)
        #     row.scale_y = 0.75
        #     row.label(text="Too many materials!", icon='ERROR')
        #     col.separator()
        #
        #     row = col.row(align=True)
        #     row.scale_y = 0.75
        #     row.label(text="You have " + str(self.mat_count) + " materials on this model! (max 10)")
        #     row = col.row(align=True)
        #     row.scale_y = 0.75
        #     row.label(text="You should create a texture atlas before you export this model.")
        #     col.separator()
        #     row = col.row(align=True)
        #     row.scale_y = 0.75
        #     row.label(text="The Auto Atlas in CATS is now better and easier than ever, so please make use of it.")
        #     col.separator()
        #     col.separator()
        #     col.separator()

        if self.mat_count > max_mats:
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.materials1'), icon='INFO')
            col.separator()

            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.materials2', number=str(self.mat_count)))
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.materials3'))
            col.separator()
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.materials4'))
            col.separator()
            col.separator()
            col.separator()

        if self.meshes_count > max_meshes_light:
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.meshes1'), icon='ERROR')
            col.separator()

            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.meshes2', number=str(self.meshes_count)))
            col.separator()
            row = col.row(align=True)
            row.scale_y = 0.75
            if self.meshes_count <= max_meshes_hard:
                row.label(text=t('ErrorDisplay.meshes3'))
            else:
                row.label(text=t('ErrorDisplay.meshes3_alt'))
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.meshes4'))
            col.separator()
            row = col.row(align=True)
            row.scale_y = 1
            row.operator(armature_manual.JoinMeshes.bl_idname, text=t('ErrorDisplay.JoinMeshes.label'), icon='AUTOMERGE_ON')
            col.separator()
            col.separator()
            col.separator()

        if self.broken_shapes:
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.brokenShapekeys1'), icon='ERROR')
            col.separator()

            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.brokenShapekeys2', number=str(len(self.broken_shapes))))
            col.separator()

            for shapekey in self.broken_shapes:
                row = col.row(align=True)
                row.scale_y = 0.75
                row.label(text="  - " + shapekey)

            col.separator()
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.brokenShapekeys3'))
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.brokenShapekeys4'))
            col.separator()
            col.separator()
            col.separator()

        if not self.textures_found and Settings.get_embed_textures():
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.textures1'), icon='ERROR')
            col.separator()

            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.textures2'))
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.textures3'))
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.textures4'))
            col.separator()
            col.separator()
            col.separator()

        if len(self.eye_meshes_not_named_body) == 1:
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.eyes1'), icon='ERROR')
            col.separator()

            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.eyes2', naéme=self.eye_meshes_not_named_body[0]))
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t( 'ErrorDisplay.eyes3'))
            col.separator()
            col.separator()
            col.separator()

        elif len(self.eye_meshes_not_named_body) > 1:
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.eyes1'), icon='ERROR')
            col.separator()

            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.eyes2_alt'))
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.eyes3_alt'))
            row = col.row(align=True)
            row.scale_y = 0.75
            row.label(text=t('ErrorDisplay.eyes4_alt'))
            col.separator()
            col.separator()
            col.separator()

        row = col.row(align=True)
        row.operator(ExportModel.bl_idname, text=t('ErrorDisplay.continue'), icon=globs.ICON_EXPORT).action = 'NO_CHECK'
