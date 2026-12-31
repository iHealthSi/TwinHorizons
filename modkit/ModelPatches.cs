using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using TwinHorizons.ToolData;

namespace ModKit;

/// <summary>The old viewer's base-body patches, as writes into a mod: the game's own files stay untouched.</summary>
public sealed partial class Models
{
    private static readonly JsonSerializerOptions PatchJson = new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    public sealed record DonorRow(string Model, double Cover, int ParamExtra, int PartExtra, int Clips);

    /// <summary>The donor rule of the old tool: within a hair of the best parameter cover, the fewest extra parameters and parts, then the most clips.</summary>
    public static string? PickDonor(List<DonorRow> rows)
    {
        var ok = rows.Where(r => r.Clips >= 10).ToList();
        if (ok.Count == 0) return null;
        double top = ok.Max(r => r.Cover);
        return ok.Where(r => r.Cover >= top - 0.01 - 1e-9)
            .OrderBy(r => r.ParamExtra).ThenBy(r => r.PartExtra).ThenByDescending(r => r.Clips)
            .ThenBy(r => int.TryParse(r.Model[(r.Model.IndexOf("_l2d") + 4)..], out int n) ? n : int.MaxValue)
            .First().Model;
    }

    private static int CountSegments(JsonArray s)
    {
        int n = 0, i = 2;
        while (i < s.Count) { i += (int)s[i]! == 1 ? 7 : 3; n++; }
        return n;
    }

    private static int CountPoints(JsonArray s)
    {
        int n = 1, i = 2;
        while (i < s.Count) { int type = (int)s[i]!; n += type == 1 ? 3 : 1; i += type == 1 ? 7 : 3; }
        return n;
    }

    /// <summary>A base body ("l2d00") plays almost nothing of its own. This puts the clips of the girl's closest outfit into the mod: curves for parameters the base body lacks are dropped, the rest holds are kept from its own stand clip, and its own clip stays as "&lt;name&gt;_own".</summary>
    public object PatchClips(string name, string mod)
    {
        Good(name);
        if (!name.EndsWith("_l2d00")) throw new Refusal("This patch is for a base body (l2d00).");
        var m = ModEdit.Find(g, mod);
        var (baseRun, baseAbout) = Load(name, null);
        var baseParams = baseRun.Moc.ParameterIds.ToHashSet();
        var baseParts = baseRun.Moc.PartIds.ToHashSet();

        var startParams = new Dictionary<string, double>(); var startParts = new Dictionary<string, double>();
        if (At(name, null, "start.json") is { } startFile)
        {
            var start = JsonNode.Parse(DataFile.Bytes(startFile))!.AsObject();
            if (start["Parameters"] is JsonObject ps) foreach (var (k, v) in ps) startParams[k] = (double?)v ?? 0;
            if (start["Parts"] is JsonObject pt) foreach (var (k, v) in pt) startParts[k] = (double?)v ?? 0;
        }
        foreach (var (id, v) in baseRun.Moc.ParameterIds.Zip(baseRun.Moc.ParameterDefaultValues)) startParams.TryAdd(id, v);
        foreach (string id in baseRun.Moc.PartIds) startParts.TryAdd(id, 1);

        string prefix = name[..name.IndexOf("_l2d", StringComparison.Ordinal)];
        var rows = new List<DonorRow>();
        var donorAbouts = new Dictionary<string, JsonObject>();
        if (Directory.Exists(g.Models))
            foreach (string dir in Directory.EnumerateDirectories(g.Models, prefix + "_l2d*").OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
            {
                string donor = Path.GetFileName(dir);
                if (donor == name || !File.Exists(Path.Combine(dir, "model.json"))) continue;
                try
                {
                    var (run, dAbout) = Load(donor, null);
                    var motions = dAbout["motions"] as JsonObject;
                    rows.Add(new(donor,
                        baseParams.Count == 0 ? 0 : (double)baseParams.Count(run.Moc.ParameterIds.Contains) / baseParams.Count,
                        run.Moc.ParameterIds.Distinct().Count(id => !baseParams.Contains(id)),
                        run.Moc.PartIds.Distinct().Count(id => !baseParts.Contains(id)),
                        motions?.Count ?? 0));
                    donorAbouts[donor] = dAbout;
                }
                catch (Refusal) { }
            }
        string? donorName = PickDonor(rows) ?? throw new Refusal("No other model of this girl has 10 clips to borrow.");
        var donorAbout = donorAbouts[donorName];

        // The base look: its own stand clip at time 0, where it differs from the start value.
        var rest = new List<(string Target, string Id, double Value)>();
        var baseMotions = baseAbout["motions"] as JsonObject ?? new JsonObject();
        if ((string?)baseAbout["stand"] is { } stand && baseMotions[stand]?["file"] is { } standFile && At(name, null, (string)standFile!) is { } standPath)
        {
            var motion = JsonNode.Parse(DataFile.Bytes(standPath))!.AsObject();
            foreach (var curve in (motion["Curves"] as JsonArray ?? new JsonArray()).OfType<JsonObject>())
            {
                string target = (string)curve["Target"]!, id = (string)curve["Id"]!;
                double v = (double)(curve["Segments"] as JsonArray)![1]!;
                double sv = (target == "Parameter" ? startParams : startParts).GetValueOrDefault(id, double.NaN);
                if (!double.IsNaN(sv) && Math.Abs(v - sv) > 1e-4) rest.Add((target, id, v));
            }
        }

        var writes = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
        var newMotions = new JsonObject();
        var renamed = new List<string>();
        int kept = 0, dropped = 0, restAdded = 0;
        var donorMotions = donorAbout["motions"] as JsonObject ?? new JsonObject();
        foreach (var (motionName, info) in donorMotions)
        {
            if (info?["file"] is not { } fileNode || At(donorName, null, (string)fileNode!) is not { } path) continue;
            var motion = JsonNode.Parse(DataFile.Bytes(path))!.AsObject();
            motion.Remove("_unknownBindings");
            var curves = new List<JsonObject>();
            foreach (var curve in (motion["Curves"] as JsonArray ?? new JsonArray()).OfType<JsonObject>())
            {
                string target = (string)curve["Target"]!, id = (string)curve["Id"]!;
                if (target == "Parameter" ? baseParams.Contains(id) : target == "PartOpacity" && baseParts.Contains(id)) { curves.Add((JsonObject)curve.DeepClone()); kept++; }
                else dropped++;
            }
            if (curves.Count == 0) continue;
            var driven = curves.Select(c => ((string)c["Target"]!, (string)c["Id"]!)).ToHashSet();
            double duration = (double?)motion["Meta"]?["Duration"] ?? 0;
            foreach (var (target, id, v) in rest)
                if (!driven.Contains((target, id)))
                {
                    curves.Add(new JsonObject { ["Target"] = target, ["Id"] = id, ["Segments"] = new JsonArray(0.0, v, 0, duration, v) });
                    restAdded++;
                }
            var sorted = curves.OrderBy(c => (string)c["Target"]! switch { "Model" => 0, "Parameter" => 1, "PartOpacity" => 2, _ => 3 }).ToList();
            motion["Curves"] = new JsonArray(sorted.Select(c => (JsonNode?)c.DeepClone()).ToArray());
            var meta = motion["Meta"]!.AsObject();
            meta["CurveCount"] = sorted.Count;
            meta["TotalSegmentCount"] = sorted.Sum(c => CountSegments((JsonArray)c["Segments"]!));
            meta["TotalPointCount"] = sorted.Sum(c => CountPoints((JsonArray)c["Segments"]!));
            string rel = "motions/" + Path.GetFileName((string)fileNode!);
            writes[rel] = Encoding.UTF8.GetBytes(motion.ToJsonString(PatchJson));
            if (baseMotions.ContainsKey(motionName))
            {
                string ownRel = "motions/" + motionName + "_own.motion3.json";
                if (baseMotions[motionName]?["file"] is { } ownFile && At(name, null, (string)ownFile!) is { } ownPath)
                {
                    writes[ownRel] = File.ReadAllBytes(ownPath);
                    newMotions[motionName + "_own"] = new JsonObject { ["file"] = ownRel, ["length"] = (double?)baseMotions[motionName]!["length"] ?? 0, ["loop"] = (bool?)baseMotions[motionName]!["loop"] ?? false };
                    renamed.Add(motionName);
                }
            }
            newMotions[motionName] = new JsonObject { ["file"] = rel, ["length"] = (double?)info["length"] ?? duration, ["loop"] = (bool?)info["loop"] ?? false };
        }
        if (newMotions.Count == 0) throw new Refusal("The donor's clips hold nothing this base body can play.");

        var about = JsonNode.Parse(DataFile.Bytes(At(name, m, "model.json")!))!.AsObject();
        if (about["motions"] is not JsonObject merged) about["motions"] = merged = new JsonObject();
        foreach (var (k, v) in newMotions) merged[k] = v.DeepClone();
        writes["model.json"] = JsonSerializer.SerializeToUtf8Bytes(about, PatchJson);
        foreach (var (rel, bytes) in writes)
        {
            string to = ModEdit.Place(m, Root + name + "/" + rel);
            Directory.CreateDirectory(Path.GetDirectoryName(to)!);
            Mods.Write(to, bytes);
        }
        return new { applied = true, donor = donorName, clips = newMotions.Count - renamed.Count, curvesKept = kept, curvesDropped = dropped, restAdded, renamed };
    }
}
