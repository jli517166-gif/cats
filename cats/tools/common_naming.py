"""CATS common helpers for the naming domain.

Implementations are moved verbatim from tools.common; tools.common re-exports
the public compatibility surface used by existing operators.
"""

def fix_armature_names(armature_name=None):
    if not armature_name:
        armature_name = bpy.context.scene.armature
    base_armature = get_armature(armature_name=bpy.context.scene.merge_armature_into)
    merge_armature = get_armature(armature_name=bpy.context.scene.merge_armature)

    # Armature should be named correctly (has to be at the end because of multiple armatures)
    armature = get_armature(armature_name=armature_name)
    armature.name = 'Armature'
    if not armature.data.name.startswith('Armature'):
        Translate.update_dictionary(armature.data.name)
        armature.data.name = 'Armature (' + Translate.translate(armature.data.name, add_space=True)[0] + ')'

    # Reset the armature lists
    try:
        bpy.context.scene.armature = armature.name
    except TypeError:
        pass

    try:
        if base_armature:
            bpy.context.scene.merge_armature_into = base_armature.name
    except TypeError:
        pass

    try:
        if merge_armature:
            bpy.context.scene.merge_armature = merge_armature.name
    except TypeError:
        pass


def _fold_fullwidth_ascii(text):
    folded = []
    for char in str(text):
        code = ord(char)
        if code == 0x3000:
            folded.append(' ')
        elif 0xFF01 <= code <= 0xFF5E:
            folded.append(chr(code - 0xFEE0))
        else:
            folded.append(char)
    return ''.join(folded)


def _control_bone_key(name):
    key = _fold_fullwidth_ascii(name).casefold()
    key = re.sub(r'[\s\-.|:]+', '_', key)
    return key.strip('_')


def is_ik_fk_control_bone_name(name, preserve_ik=True, preserve_fk=True, preserve_controls=True):
    key = _control_bone_key(name)
    compact = key.replace('_', '')
    if not compact:
        return False

    ik_tokens = ('ik', 'legik')
    fk_tokens = ('fk',)
    control_tokens = (
        'ctrl', 'ctl', 'control', 'controller', 'dummy',
        'target', 'pole', 'parentnode', 'controlnode', 'root', 'center',
        'centre', 'groove', 'waistcancel', 'handdummy',
        '全ての親', '全親', '親', '操作', '補助', 'グルーブ',
    )
    if preserve_ik and any(token in key or token in compact for token in ik_tokens):
        return True
    if preserve_fk and any(token in key or token in compact for token in fk_tokens):
        return True
    if preserve_controls and any(token in key or token in compact for token in control_tokens):
        return True
    return False


def normalize_standard_bone_suffixes(armature=None):
    """Give bones like ``Head 1`` / ``Head_1`` / ``Head.001`` their standard name.

    Plenty of rigs (VRoid exports for example) carry a stray number on a standard bone. The repair
    then neither renames nor reparents it, and the model ends up without a ``Head`` bone at all -
    which breaks the standard hierarchy, the eye/viseme tools and the VRChat upload. Only standard
    names that are still free are taken.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    set_active(armature)
    switch('EDIT')
    edit_bones = armature.data.edit_bones
    standard = set(Bones.dont_delete_these_bones)
    existing = set(name for name in (_safe_bone_name(bone) for bone in edit_bones) if name)
    renamed = 0
    for bone in list(edit_bones):
        name = _safe_bone_name(bone)
        if name is None:
            continue
        base = re.sub(r'[\s_.]?\d+$', '', name)
        if base == name or base not in standard or base in existing:
            continue
        rename_bone_preserve_weights(bone, base, armature=armature)
        existing.add(base)
        renamed += 1
    if renamed:
        print('Renamed %d standard bone(s) that carried a stray number.' % renamed)
    return renamed


def rescue_limb_chain_names(armature=None):
    """Give the missing elbow/knee/arm/leg bones their standard name by walking the chain.

    Rigs that stack several bones on the same joint (the limb bone plus twist, fix and dummy
    helpers - very common in game rips) can end up with the standard names spread over helpers, or
    with no "Left elbow" / "Left leg" at all. Starting from the wrist and the ankle (which are
    almost always named correctly) and walking up gives exactly the forearm and upper limb bones;
    helper bones are stepped over.
    """
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    set_active(armature)
    switch('EDIT')
    edit_bones = armature.data.edit_bones
    renamed = 0

    for start_name, targets in LIMB_CHAINS:
        start = edit_bones.get(start_name)
        if start is None:
            continue
        current = start.parent
        for target in targets:
            existing = edit_bones.get(target)
            if existing is not None:
                # already named correctly - carry on from there
                current = existing.parent
                continue
            while current is not None and HELPER_BONE_PATTERN.search(_safe_bone_name(current) or ''):
                current = current.parent
            if current is None:
                break
            bone_name = _safe_bone_name(current)
            if bone_name is None:
                current = current.parent
                continue
            rename_bone_preserve_weights(current, target, armature=armature)
            renamed += 1
            renamed_bone = edit_bones.get(target)
            current = renamed_bone.parent if renamed_bone is not None else None

    if renamed:
        print('Named %d missing limb bone(s) from the chain (elbow/knee/arm/leg).' % renamed)
    return renamed


def biped_bone_name(name):
    """Identify Biped joints without coalescing distinct segments of a finger."""
    if not name:
        return None
    match = BIPED_RE.match(name.strip())
    if match is None:
        return None

    rest = match.group(1).strip().replace('_', ' ').strip()
    if not rest:
        return None

    words = rest.split()
    side = None
    if words and words[0].lower() in BIPED_SIDES:
        side = BIPED_SIDES[words.pop(0).lower()]
    keyword = ''.join(words).lower()
    if not keyword:
        return None

    finger_match = re.match(r'^finger(\d)(\d*)$', keyword)
    if finger_match is not None:
        finger = BIPED_FINGERS.get('finger' + finger_match.group(1))
        if finger is None or side is None:
            return None
        suffix = finger_match.group(2)
        if suffix not in ('', '1', '2'):
            return None
        segment = int(suffix or 0)
        if finger == 'Thumb':
            return 'Thumb%d_%s' % (segment, 'L' if side == 'Left' else 'R')
        return '%s%d_%s' % (finger, segment + 1, 'L' if side == 'Left' else 'R')

    target = BIPED_KEYWORDS.get(keyword)
    if target is None:
        return None
    if target in ('Hips', 'Spine', 'Chest', 'Upper Chest', 'Neck', 'Head'):
        return target
    if side is None:
        return None
    return '%s %s' % (side, target)


def rename_biped_bones(armature=None):
    """Give 3ds Max Biped bones their standard names so the rest of the repair applies to them."""
    if not armature:
        armature = get_armature()
    if not armature or armature.type != 'ARMATURE':
        return 0

    set_active(armature)
    switch('EDIT')
    renamed = 0
    for edit_bone in list(armature.data.edit_bones):
        name = _safe_bone_name(edit_bone)
        standard = biped_bone_name(name)
        if not standard or standard == name:
            continue
        if standard in armature.data.edit_bones:
            continue  # never steal a name that another bone already uses
        rename_bone_preserve_weights(edit_bone, standard, armature=armature)
        renamed += 1
    if renamed:
        print('Renamed %d Biped bone(s) to standard names.' % renamed)
    return renamed


__all__ = ['fix_armature_names', '_fold_fullwidth_ascii', '_control_bone_key', 'is_ik_fk_control_bone_name', 'normalize_standard_bone_suffixes', 'rescue_limb_chain_names', 'biped_bone_name', 'rename_biped_bones']

def _wire_common(namespace):
    """Bind the completed common namespace after circular-safe import."""
    globals().update(namespace)
