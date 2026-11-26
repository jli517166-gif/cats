"""Exercise an overflow merge with a surviving deform bone and a non-skin mask."""
from math import isclose
import inspect
import sys

import bpy

source, expected = sys.argv[sys.argv.index("--") + 1:]
sys.path.insert(0, source)
assert bpy.ops.preferences.addon_enable(module="cats") == {"FINISHED"}
from cats.tools.simple_skeleton import _merge_mesh_weights

mesh_data = bpy.data.meshes.new("Weight overflow fixture")
mesh_data.from_pydata([(0, 0, 0), (1, 0, 0)], [], [])
mesh = bpy.data.objects.new("Weighted test mesh", mesh_data)
bpy.context.scene.collection.objects.link(mesh)
for name, first, second in (("Helper", 0.8, 0.2), ("Main", 0.8, 0.5),
                            ("Other", 0.4, 0.3), ("Mask", 0.65, 0.7)):
    group = mesh.vertex_groups.new(name=name)
    group.add([0], first, "REPLACE")
    group.add([1], second, "REPLACE")

args = (mesh, {"Helper": "Main"})
if "deform_names" in inspect.signature(_merge_mesh_weights).parameters:
    args += ({"Main", "Other", "Helper"},)
assert _merge_mesh_weights(*args) == 1
main = mesh.vertex_groups["Main"]
other = mesh.vertex_groups["Other"]
mask = mesh.vertex_groups["Mask"]
ratio = main.weight(0) / (main.weight(0) + other.weight(0))
assert isclose(ratio, float(expected), abs_tol=1e-6), ratio
assert isclose(main.weight(1), 0.7, abs_tol=1e-6)
assert isclose(other.weight(1), 0.3, abs_tol=1e-6)
assert isclose(mask.weight(0), 0.65, abs_tol=1e-6)
assert isclose(mask.weight(1), 0.7, abs_tol=1e-6)
print("OVERFLOW_RATIO", ratio, flush=True)
