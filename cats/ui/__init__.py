if "bpy" not in locals():
    # print('STARTUP UI!!')
    import bpy
    from . import main
    from . import repair_modes
    from . import armature
    from . import animation
    from . import manual
    from . import custom
    from . import decimation
    from . import eye_tracking
    from . import visemes
    from . import bone_root
    from . import optimization
    from . import bake
    from . import copy_protection
    from . import settings_updates
    # REMOVED: from . import supporter
    # REMOVED: from . import credits
else:
    # print('RELOAD UI!!')
    import importlib
    importlib.reload(main)
    from . import repair_modes
    importlib.reload(repair_modes)
    importlib.reload(armature)
    if 'animation' in locals():
        importlib.reload(animation)
    else:
        from . import animation
    importlib.reload(manual)
    importlib.reload(custom)
    importlib.reload(decimation)
    importlib.reload(eye_tracking)
    importlib.reload(visemes)
    importlib.reload(bone_root)
    importlib.reload(optimization)
    importlib.reload(bake)
    importlib.reload(copy_protection)
    importlib.reload(settings_updates)
    # REMOVED: importlib.reload(supporter)
    # REMOVED: importlib.reload(credits)

