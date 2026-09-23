"""Release gate: prove the installed CATS package imports and fixes the supplied PMX."""

import os
import sys
import time

import bpy


argv = sys.argv[sys.argv.index("--") + 1 :]
model_path = os.path.abspath(argv[0])
expected_install = os.path.normcase(os.path.abspath(argv[1]))

print("RELEASE_SMOKE blender_version=%r background=%r" % (bpy.app.version, bpy.app.background))
print("RELEASE_SMOKE model=%s" % model_path)

enable_result = bpy.ops.preferences.addon_enable(module="cats")
print("RELEASE_SMOKE addon_enable=%s" % sorted(enable_result))
if enable_result != {"FINISHED"}:
    raise SystemExit("RELEASE_SMOKE_FAIL addon_enable did not return FINISHED")

import cats

module_path = os.path.normcase(os.path.abspath(cats.__file__))
print("RELEASE_SMOKE cats_module=%s" % module_path)
print("RELEASE_SMOKE cats_version=%r" % (cats.bl_info["version"],))
if not module_path.startswith(expected_install + os.sep):
    raise SystemExit("RELEASE_SMOKE_FAIL wrong installed module: %s" % module_path)

import_result = bpy.ops.cats_importer.import_any_model(filepath=model_path)
print("RELEASE_SMOKE import_result=%s" % sorted(import_result))
if import_result != {"FINISHED"}:
    raise SystemExit("RELEASE_SMOKE_FAIL PMX import did not return FINISHED")

started = time.perf_counter()
fix_result = bpy.ops.cats_armature.fix()
elapsed = time.perf_counter() - started
print("RELEASE_SMOKE fix_result=%s elapsed_seconds=%.3f" % (sorted(fix_result), elapsed))
if fix_result != {"FINISHED"}:
    raise SystemExit("RELEASE_SMOKE_FAIL Fix Model did not return FINISHED")

print("RELEASE_PMX_SMOKE_RESULT=PASS")
