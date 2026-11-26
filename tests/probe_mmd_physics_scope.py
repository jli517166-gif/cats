"""Ensure repairing one PMX never deletes rigid bodies from another staged model."""
from pathlib import Path
import sys

import bpy

source, bell, zhe = sys.argv[sys.argv.index("--") + 1:]
sys.path.insert(0, source)
for module in ("bl_ext.user_default.mmd_tools", "cats"):
    assert bpy.ops.preferences.addon_enable(module=module) == {"FINISHED"}, module
from cats.tools.mmd_physics import model_physics

for obj in tuple(bpy.context.scene.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
rigs = []
for model in map(Path, (bell, zhe)):
    previous = set(bpy.context.scene.objects)
    assert bpy.ops.mmd_tools.import_model(files=[{"name": model.name}], directory=str(model.parent),
                                         scale=0.08, types={"MESH", "ARMATURE", "MORPHS", "PHYSICS"}) == {"FINISHED"}
    armatures = [obj for obj in set(bpy.context.scene.objects) - previous if obj.type == "ARMATURE"]
    assert len(armatures) == 1, armatures
    rigs.append(armatures[0])

primary, other = rigs
old_length = tuple(map(len, model_physics(other)))
old_ids = tuple({obj.as_pointer() for obj in group} for group in model_physics(other))
scene = bpy.context.scene
unrelated = bpy.data.collections.new("RigidBody unrelated fixture")
scene.collection.children.link(unrelated)
prop = bpy.data.objects.new("Unrelated collision reference", None)
unrelated.objects.link(prop)
scene.armature = primary.name
scene.repair_model_scope = "FULL"
for name in ("repair_preserve_ik", "repair_preserve_fk", "repair_preserve_constraints"):
    setattr(scene, name, False)
bpy.context.view_layer.objects.active = primary
assert bpy.ops.cats_armature.fix() == {"FINISHED"}
assert tuple(map(len, model_physics(primary))) == (0, 0)
assert tuple({obj.as_pointer() for obj in group} for group in model_physics(other)) == old_ids
assert unrelated.objects.get(prop.name) == prop
print("PHYSICS_MODEL_ISOLATION", old_length, "preserved", flush=True)
