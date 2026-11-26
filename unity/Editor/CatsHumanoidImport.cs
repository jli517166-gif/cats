using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

internal sealed class CatsHumanoidImport : AssetPostprocessor
{
    [Serializable]
    private sealed class Mapping
    {
        public int version;
        public string chest;
    }

    private static readonly HashSet<string> Pending = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    private const string MappingSuffix = ".cats-humanoid.json";

    // The marker limits automatic settings to FBX files explicitly exported by CATS.
    private static Mapping ReadMapping(string assetPath)
    {
        var path = Path.ChangeExtension(assetPath, MappingSuffix);
        if (!File.Exists(path))
            return null;
        var text = File.ReadAllText(path);
        // CATS writes an empty object when no confirmed chest assignment can be exported.
        if (text.Trim() == "{}")
            return new Mapping();
        var mapping = JsonUtility.FromJson<Mapping>(text);
        return mapping != null && mapping.version == 1 ? mapping : null;
    }

    // Preserve CATS' child order because the SDK examines the first child of each limb.
    private void OnPreprocessModel()
    {
        if (ReadMapping(assetPath) == null)
            return;
        ApplySettings((ModelImporter)assetImporter);
    }

    // Match the same importer settings if the marker arrives after the FBX.
    private static void ApplySettings(ModelImporter importer)
    {
        importer.animationType = ModelImporterAnimationType.Human;
        importer.avatarSetup = ModelImporterAvatarSetup.CreateFromThisModel;
        importer.sortHierarchyByName = false;
        importer.isReadable = true;
    }

    // Wait for Unity to build an Avatar so the established automatic mappings can be retained.
    private static void OnPostprocessAllAssets(string[] imported, string[] deleted, string[] moved, string[] movedFrom)
    {
        foreach (var path in imported.Concat(moved))
        {
            if (path.EndsWith(MappingSuffix, StringComparison.OrdinalIgnoreCase))
            {
                var fbx = path.Substring(0, path.Length - MappingSuffix.Length) + ".fbx";
                if (File.Exists(fbx))
                    Pending.Add(fbx);
            }
            else if (path.EndsWith(".fbx", StringComparison.OrdinalIgnoreCase) && ReadMapping(path) != null)
                Pending.Add(path);
        }
        if (Pending.Count == 0)
            return;
        EditorApplication.delayCall -= ApplyPending;
        EditorApplication.delayCall += ApplyPending;
    }

    // Wait outside the import callback so a single guarded reimport never nests asset refresh.
    private static void ApplyPending()
    {
        var assets = Pending.ToArray();
        Pending.Clear();
        foreach (var asset in assets)
            RepairChest(asset);
    }

    // Add Chest only when Unity omitted it and the same rig confirms its neck and shoulder branches.
    internal static bool RepairChest(string assetPath)
    {
        var mapping = ReadMapping(assetPath);
        if (mapping == null || !(AssetImporter.GetAtPath(assetPath) is ModelImporter importer))
            return false;
        if (importer.animationType != ModelImporterAnimationType.Human ||
            importer.avatarSetup != ModelImporterAvatarSetup.CreateFromThisModel ||
            importer.sortHierarchyByName || !importer.isReadable)
        {
            ApplySettings(importer);
            importer.SaveAndReimport();
            Debug.Log($"CATS configured 1 Humanoid FBX importer for {assetPath}.");
        }
        if (string.IsNullOrWhiteSpace(mapping.chest))
            return false;
        var model = AssetDatabase.LoadAssetAtPath<GameObject>(assetPath);
        var animator = model ? model.GetComponent<Animator>() : null;
        if (!animator || !animator.avatar || !animator.avatar.isValid || !animator.isHuman)
            return false;
        if (animator.GetBoneTransform(HumanBodyBones.Chest))
            return false;
        var spine = animator.GetBoneTransform(HumanBodyBones.Spine);
        var upper = animator.GetBoneTransform(HumanBodyBones.UpperChest);
        if (!spine)
            return false;
        var candidates = spine.Cast<Transform>().Where(bone => bone.name == mapping.chest).ToArray();
        if (candidates.Length != 1)
            return false;
        var chest = candidates[0];
        var attachment = upper ? upper : chest;
        if ((upper && upper.parent != chest) ||
            new[] { HumanBodyBones.Neck, HumanBodyBones.LeftShoulder, HumanBodyBones.RightShoulder }.Any(human =>
            {
                var bone = animator.GetBoneTransform(human);
                return !bone || bone.parent != attachment;
            }))
            return false;

        var description = animator.avatar.humanDescription;
        description.human = description.human.Where(bone => bone.humanName != "Chest").Append(new HumanBone
        {
            humanName = "Chest",
            boneName = chest.name,
            limit = new HumanLimit { useDefaultValues = true }
        }).ToArray();
        importer.humanDescription = description;
        importer.SaveAndReimport();
        var updated = AssetDatabase.LoadAssetAtPath<GameObject>(assetPath).GetComponent<Animator>();
        var mapped = updated.GetBoneTransform(HumanBodyBones.Chest);
        if (!updated.avatar.isValid || !mapped || mapped.name != mapping.chest)
            throw new InvalidOperationException($"CATS failed to apply the Chest mapping to {assetPath}");
        Debug.Log($"CATS mapped 1 omitted Humanoid Chest slot for {assetPath}.");
        return true;
    }
}
