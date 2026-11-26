"""Translate supported skeletal naming conventions for geometric checks without renaming bones."""

import re
from unicodedata import normalize

from . import common as Common


_CENTRAL = {
    'Spine1': 'Chest', 'Spine2': 'Upper Chest', 'UpperChest': 'Upper Chest',
    'Root_M': 'Hips', 'Spine1_M': 'Spine', 'Spine2_M': 'Chest', 'Chest_M': 'Upper Chest',
    'Head_M': 'Head', 'Neck_M': 'Neck', '頭': 'Head', '首': 'Neck',
}
_SIDED = {
    'Shoulder': 'shoulder', 'Arm': 'arm', 'UpperArm': 'arm', 'ForeArm': 'elbow',
    'Forearm': 'elbow', 'LowerArm': 'elbow', 'Hand': 'wrist', 'UpLeg': 'leg',
    'UpperLeg': 'leg', 'Leg': 'knee', 'LowerLeg': 'knee', 'Foot': 'ankle',
    'ToeBase': 'toe', 'Toes': 'toe',
}
_SUFFIXED = {
    'Scapula': 'shoulder', 'Shoulder': 'arm', 'Elbow': 'elbow', 'Wrist': 'wrist',
    'Hip': 'leg', 'Knee': 'knee', 'Ankle': 'ankle', 'Toes': 'toe',
    'UpperArm': 'arm', 'LowerArm': 'elbow', 'Hand': 'wrist',
    'UpperLeg': 'leg', 'LowerLeg': 'knee', 'Foot': 'ankle', 'foot': 'ankle', 'Toe': 'toe',
    '肩': 'shoulder', '腕': 'arm', 'ひじ': 'elbow', '手首': 'wrist',
    '足': 'leg', 'ひざ': 'knee', '足首': 'ankle', 'つま先': 'toe',
}
_FINGER_STEMS = {
    'Thumb': 'Thumb', 'Index': 'IndexFinger', 'Middle': 'MiddleFinger',
    'Ring': 'RingFinger', 'Little': 'LittleFinger', 'Pinky': 'LittleFinger',
    '親指': 'Thumb', '人指': 'IndexFinger', '人差指': 'IndexFinger', '中指': 'MiddleFinger',
    '薬指': 'RingFinger', '小指': 'LittleFinger',
}
_SIDED_NAME = re.compile(r'^(Left|Right)([A-Za-z]+)$')
_SUFFIXED_NAME = re.compile(r'^([^._]+)[._]([LR])$')
_HAND_FINGER = re.compile(r'^(Left|Right)Hand(Thumb|Index|Middle|Ring|Little|Pinky)([123])$')
_LOCAL_FINGER = re.compile(r'^(ThumbFinger|PinkyFinger|親指|人指|人差指|中指|薬指|小指)([0123])[._]([LR])$')
_ANATOMICAL_FINGER = re.compile(
    r'^(Thumb|Index|Middle|Ring|Little)(InterProxima|Proximal?|Intermediate|Distal)[._]([LR])$')


def canonical_axis_joint(name):
    """Match exact joint aliases so weapon sockets and twist helpers stay outside the main chain."""
    name = normalize('NFKC', name).split(':')[-1]
    if name.startswith('mixamorig_'):
        name = name.removeprefix('mixamorig_')
    biped = Common.biped_bone_name(name)
    if biped is not None:
        return biped
    if name in _CENTRAL:
        return _CENTRAL[name]
    match = _SIDED_NAME.fullmatch(name)
    if match and match[2] in _SIDED:
        return f'{match[1]} {_SIDED[match[2]]}'
    match = _SUFFIXED_NAME.fullmatch(name)
    if match and match[1] in _SUFFIXED:
        return f'{"Left" if match[2] == "L" else "Right"} {_SUFFIXED[match[1]]}'
    match = _HAND_FINGER.fullmatch(name)
    if match:
        return f'{_FINGER_STEMS[match[2]]}{int(match[3]) - (match[2] == "Thumb")}_{match[1][0]}'
    match = _LOCAL_FINGER.fullmatch(name)
    if match:
        label, segment, side = match.groups()
        if label == 'ThumbFinger':
            return f'Thumb{int(segment) - 1}_{side}'
        if label == 'PinkyFinger':
            return f'LittleFinger{segment}_{side}'
        return f'{_FINGER_STEMS[label]}{segment}_{side}'
    match = _ANATOMICAL_FINGER.fullmatch(name)
    if match:
        finger, segment, side = match.groups()
        position = 2 if segment == 'Intermediate' else 3 if segment == 'Distal' else 1
        return f'{_FINGER_STEMS[finger]}{position - (finger == "Thumb")}_{side}'
    return name
