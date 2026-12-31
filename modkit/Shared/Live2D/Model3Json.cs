// Model3Json: parser for Cubism model3.json (no Godot types).
// Reads FileReferences (moc, textures, motions by group, expressions,
// physics, pose), Groups (eye blink / lip sync parameter ids) and
// HitAreas. File contents are supplied by a resolver delegate so the
// caller decides where bytes come from (Godot res:// or filesystem).
using System;
using System.Collections.Generic;
using System.Text.Json;

namespace TwinHorizons.Live2D;

public sealed class HitAreaData
{
    public string Id = "";
    public string Name = "";
    public string DrawableId = "";
}

public sealed class Model3Data
{
    public string MocFile = "";
    public List<string> TextureFiles = new();
    public Dictionary<string, List<string>> MotionFiles = new();
    public List<string> ExpressionFiles = new();
    public string? PhysicsFile;
    public string? PoseFile;
    public List<HitAreaData> HitAreas = new();
    public List<string> EyeBlinkParameterIds = new();
    public List<string> LipSyncParameterIds = new();
}

public static class Model3Json
{
    public static Model3Data Parse(string json)
    {
        var data = new Model3Data();
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        if (!root.TryGetProperty("FileReferences", out var refs)) return data;

        if (refs.TryGetProperty("Moc", out var moc)) data.MocFile = moc.GetString() ?? "";
        if (refs.TryGetProperty("Textures", out var tex))
            foreach (var t in tex.EnumerateArray()) data.TextureFiles.Add(t.GetString() ?? "");
        if (refs.TryGetProperty("Motions", out var motions))
        {
            foreach (var group in motions.EnumerateObject())
            {
                var list = new List<string>();
                foreach (var entry in group.Value.EnumerateArray())
                    if (entry.TryGetProperty("File", out var f)) list.Add(f.GetString() ?? "");
                data.MotionFiles[group.Name] = list;
            }
        }
        if (refs.TryGetProperty("Expressions", out var exprs))
            foreach (var e in exprs.EnumerateArray())
                if (e.TryGetProperty("File", out var f)) data.ExpressionFiles.Add(f.GetString() ?? "");
        if (refs.TryGetProperty("Physics", out var phys)) data.PhysicsFile = phys.GetString();
        if (refs.TryGetProperty("Pose", out var pose)) data.PoseFile = pose.GetString();

        if (root.TryGetProperty("HitAreas", out var hits))
        {
            foreach (var h in hits.EnumerateArray())
            {
                data.HitAreas.Add(new HitAreaData
                {
                    Id = GetStr(h, "Id"),
                    Name = GetStr(h, "Name"),
                    DrawableId = GetStr(h, "DrawableId"),
                });
            }
        }
        if (root.TryGetProperty("Groups", out var groups))
        {
            foreach (var g in groups.EnumerateArray())
            {
                string name = GetStr(g, "Name");
                var target = name == "EyeBlink" ? data.EyeBlinkParameterIds
                    : name == "LipSync" ? data.LipSyncParameterIds
                    : null;
                if (target == null) continue;
                if (g.TryGetProperty("Ids", out var ids))
                    foreach (var id in ids.EnumerateArray()) target.Add(id.GetString() ?? "");
            }
        }
        return data;
    }

    private static string GetStr(JsonElement el, string name) =>
        el.TryGetProperty(name, out var v) ? v.GetString() ?? "" : "";
}
