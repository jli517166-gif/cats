"""Plan a small humanoid control backbone plus complete animation branches before generating any controls."""
import ast
import re
import bpy
from . import common as Common, compat as Compat


def _path_bone(path):
    """Read only an RNA bone subscript because facial drivers may use a quoted bone name rather than bone_target."""
    match = re.match(r'''pose\.bones\[("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')\]''', path)
    return ast.literal_eval(match[1]) if match else None


def referenced_bones(rig):
    """Keep unweighted anchors and expression inputs because no skin weights does not imply no animation purpose."""
    result, ids = set(), set()
    for obj in bpy.data.objects:
        if obj.parent == rig and obj.parent_type == 'BONE' and obj.parent_bone:
            result.add(obj.parent_bone)
        owners = (obj, *obj.pose.bones) if obj.pose else (obj,)
        for owner in owners:
            for constraint in owner.constraints:
                for target, subtarget in (('target', 'subtarget'), ('pole_target', 'pole_subtarget')):
                    if getattr(constraint, target, None) == rig:
                        result.add(getattr(constraint, subtarget, ''))
        ids.add(obj)
        if obj.data:
            ids.add(obj.data)
            if getattr(obj.data, 'shape_keys', None):
                ids.add(obj.data.shape_keys)
    for data in ids:
        for curve in Compat.iter_drivers(data):
            for variable in curve.driver.variables:
                for target in variable.targets:
                    if target.id == rig:
                        result.add(target.bone_target or _path_bone(target.data_path))
    return result.intersection(rig.data.bones.keys())


def plan(rig, primary):
    """Retain every independent skin/reference channel before reduction; names and numbering never prove redundancy."""
    bones = rig.data.bones
    weighted = {name for mesh in Common.get_meshes_objects(armature_name=rig.name, check=False)
                for name in Common.get_used_vertex_group_names(mesh)
                if name in bones and bones[name].use_deform}
    references = referenced_bones(rig)
    connectors = {b.name for name in primary for b in bones[name].parent_recursive} - primary
    extensions = (weighted | references) - primary
    for name in tuple(extensions):
        for parent in bones[name].parent_recursive:
            if parent.name in primary or parent.name in connectors:
                break
            extensions.add(parent.name)
    branches = {}
    for name in sorted(extensions):
        root = bones[name]
        while root.parent and root.parent.name in extensions:
            root = root.parent
        key = root.name
        branch = branches.setdefault(key, {'root': key, 'parent': root.parent.name if root.parent else None, 'bones': []})
        branch['bones'].append(name)
    result = {'version': 1, 'source_bones': len(bones), 'base': sorted(primary),
              'extensions': sorted(extensions), 'weighted': sorted(weighted),
              'references': sorted(references), 'connectors': sorted(connectors),
              'branches': list(branches.values()), 'removed_weighted_bones': 0}
    print('Animation structure: %d base joint(s), %d extension joint(s) in %d branch(es), %d referenced anchor(s); preserved %d/%d weighted bone(s).'
          % (len(primary), len(extensions), len(branches), len(references), len(weighted), len(weighted)))
    return result
