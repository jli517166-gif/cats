if "bpy" not in locals():
    # print('STARTUP TOOLS!!')
    import bpy
    from . import register
    from . import rig_hierarchy
    from . import bone_attachments
    from . import vrm_setup
    from . import animation_gaze
    from . import animation_structure
    from . import animation_expressions
    from . import animation_controls
    from . import animation_workflow
    from . import armature
    from . import bone_axis_repair
    from . import bone_axis_display
    from . import armature_bones
    from . import armature_manual
    from . import armature_custom
    from . import atlas
    from . import bonemerge
    from . import common
    from . import copy_protection
    # REMOVED: from . import credits
    from . import decimation
    from . import eyetracking
    from . import fbx_patch
    from . import importer
    from . import material
    from . import rootbone
    from . import bake
    from . import translations
    from . import shapekey
    # REMOVED: from . import supporter
    from . import translate
    from . import settings
    from . import viseme
else:
    # print('RELOAD TOOLS!!')
    import importlib
    importlib.reload(register)  # Has to be first
    importlib.reload(translations)
    # Blender reloads the package when a ZIP is replaced in a running editor.
    # The repair operator must see the updated axis module before it is registered.
    importlib.reload(bone_axis_repair)
    importlib.reload(bone_axis_display)
    from . import rig_hierarchy, vrm_setup, bone_attachments
    importlib.reload(rig_hierarchy)
    importlib.reload(bone_attachments)
    importlib.reload(vrm_setup)
    # Newly introduced modules may not be attributes of an older live CATS
    # package yet; import them before reloading during an in-place upgrade.
    from . import animation_structure, animation_expressions, animation_workflow
    importlib.reload(animation_gaze)
    importlib.reload(animation_structure)
    importlib.reload(animation_expressions)
    importlib.reload(animation_controls)
    importlib.reload(animation_workflow)
    importlib.reload(armature)
    importlib.reload(armature_bones)
    importlib.reload(armature_manual)
    importlib.reload(armature_custom)
    importlib.reload(atlas)
    importlib.reload(bonemerge)
    importlib.reload(common)
    importlib.reload(copy_protection)
    # REMOVED: importlib.reload(credits)
    importlib.reload(decimation)
    importlib.reload(eyetracking)
    importlib.reload(fbx_patch)
    importlib.reload(importer)
    importlib.reload(material)
    importlib.reload(rootbone)
    importlib.reload(bake)
    importlib.reload(settings)
    importlib.reload(shapekey)
    # REMOVED: importlib.reload(supporter)
    importlib.reload(translate)
    importlib.reload(viseme)

