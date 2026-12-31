using System.IO.Compression;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using TwinHorizons.Live2D;
using TwinHorizons.ToolData;

namespace ModKit;

public sealed partial class Models
{
    public Reply Archive(string name, string mod)
    {
        var m = mod == "" ? null : ModEdit.Find(g, mod);
        var (run, about) = Load(name, m);
        var model = run.Model3;
        var parts = model.TextureFiles.Concat(model.MotionFiles.Values.SelectMany(x => x))
            .Concat(model.ExpressionFiles).Append(model.MocFile).Append((string)about["model3"]!)
            .Append(model.PhysicsFile).Append(model.PoseFile).Append("start.json");
        using var bytes = new MemoryStream();
        using (var zip = new ZipArchive(bytes, ZipArchiveMode.Create, true))
        {
            foreach (var part in parts.OfType<string>().Distinct(StringComparer.OrdinalIgnoreCase))
            {
                if (part.Contains(':') || part.Contains('\\') || part.Split('/').Any(s => s is "" or "." or ".."))
                    throw new Refusal("Invalid model file name.");
                if (At(name, m, part) is not { } path) continue;
                using var dest = zip.CreateEntry(part).Open();
                dest.Write(DataFile.Bytes(path));
            }
        }
        return Reply.File(bytes.ToArray(), name + ".zip", "application/zip");
    }

    // These two legacy tables have two header lines rather than the usual three.
    private IEnumerable<string[]> Actions(string file)
    {
        string path = DataFile.Real(Path.Combine(g.Settings, "live2d", file + ".txt"));
        return File.Exists(path) ? DataFile.Text(path).Split('\n').Skip(2).Select(x => x.TrimEnd('\r').Split('\t')) : [];
    }

    private Dictionary<string, object> Sequences(string name, JsonObject about)
    {
        var result = new Dictionary<string, object>();
        var match = Regex.Match(name, @"^(girl(\d+))_l2d(\d+)$");
        if (!match.Success || about["motions"] is not JsonObject motions) return result;
        string prefix = match.Groups[1].Value + "_";
        if (!int.TryParse(match.Groups[2].Value, out int girl) || !int.TryParse(match.Groups[3].Value, out int suit)) return result;
        var clips = new Dictionary<string,string>();
        foreach (var row in Actions("motions").Where(x => x.Length >= 3 && int.TryParse(x[0], out int id) && id == girl))
        {
            if (!motions.ContainsKey(row[2])) continue;
            if (row.Length <= 4 || row[4].Length == 0) clips.TryAdd(row[1], row[2]);
            else if (row[4].Split(',', ';').Any(v => int.TryParse(v.Trim().Trim('[', ']'), out int s) && s == suit)) clips[row[1]] = row[2];
        }
        foreach (var row in Actions("sequence").Where(x => x[0].StartsWith(prefix, StringComparison.Ordinal)))
        {
            // Each step holds its alternatives with their weights ("name,500;other,500"); the page picks one at random each time.
            var steps = row.Skip(2).Where(cell => cell.Trim() != "").Select(cell => cell.Split(';')
                .Select(alt => { var p = alt.Split(','); return clips.TryGetValue(p[0].Trim(), out string? clip) ? new { clip, weight = p.Length > 1 && int.TryParse(p[1], out int w) ? w : 1 } : null; })
                .Where(o => o != null).Cast<object>().ToArray()).Where(s => s.Length > 0).ToArray();
            if (steps.Length > 0) result[row[0][prefix.Length..]] = steps;
        }
        return result;
    }

    /// <summary>The tap zones of this outfit from live2d/action.txt: a box in model coordinates and the sequence it plays.</summary>
    private object[] Touches(string name, Dictionary<string, object> sequences)
    {
        var match = Regex.Match(name, @"^(girl(\d+))_l2d(\d+)$");
        if (!match.Success || !int.TryParse(match.Groups[2].Value, out int girl) || !int.TryParse(match.Groups[3].Value, out int suit)) return Array.Empty<object>();
        string prefix = match.Groups[1].Value + "_";
        var rows = Actions("action").Where(x => x.Length > 15 && int.TryParse(x[0], out int id) && id == girl && x[1].StartsWith("touch_")).ToList();
        var result = new List<object>();
        foreach (var group in rows.GroupBy(x => x[1]))
        {
            var row = group.FirstOrDefault(x => x[3].Split(',', ';').Any(v => int.TryParse(v.Trim().Trim('[', ']'), out int d) && (d == suit || d == suit + 8000)))
                ?? group.FirstOrDefault(x => x[3].Trim() == "") ?? group.First();
            double[]? box = null;
            var nums = Regex.Matches(row[5], @"-?\d+(?:\.\d+)?").Select(m => double.Parse(m.Value)).ToList();
            if (nums.Count == 4) box = nums.ToArray();
            string band = row[15].Split(',')[0].Trim();
            string key = band.StartsWith(prefix) ? band[prefix.Length..] : band;
            object? steps = sequences.GetValueOrDefault(key) ?? sequences.GetValueOrDefault(key + "_normal");
            if (box != null && steps != null) result.Add(new { action = group.Key, box, steps });
        }
        return result.ToArray();
    }

    private static void ApplyOptions(Live2dRuntime run, Dictionary<string,string>? options)
    {
        if (options == null) return;
        run.PhysicsEnabled = options.GetValueOrDefault("physics") != "off";
        run.BlinkEnabled = options.GetValueOrDefault("blink") == "on";
        run.BreathEnabled = options.GetValueOrDefault("breath") != "off";
        if (options.TryGetValue("expression", out var expression) && expression != "") run.StartExpression(expression);
        float Axis(string key) => int.TryParse(options.GetValueOrDefault(key), out int value) ? Math.Clamp(value, -100, 100) / 100f : 0;
        float x = Axis("x"), y = Axis("y");
        run.Look = new Dictionary<string,float> {
            ["PARAM_ANGLE_X"] = x * 30, ["PARAM_ANGLE_Y"] = y * 30, ["PARAM_EYE_BALL_X"] = x, ["PARAM_EYE_BALL_Y"] = y,
            ["ParamAngleX"] = x * 30, ["ParamAngleY"] = y * 30, ["ParamEyeBallX"] = x, ["ParamEyeBallY"] = y
        };
    }
}
