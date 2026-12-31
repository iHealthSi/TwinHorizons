// The Live2D models of NEXT HORIZON: shown with the game's own code (core/Live2D), so the page needs nothing from Live2D and a model that works here works in the game.
// A mod can hold other pictures for a model, or a whole model: one for a girl of the game, or one with a new name.
using System.IO.Compression;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using TwinHorizons.Live2D;
using TwinHorizons.ToolData;

namespace ModKit;

public sealed partial class Models(Game g)
{
    private const string Root = "assets-converted/l2d/";
    private const int MostFrames = 900;
    private Dictionary<string, string>? outfits;
    [GeneratedRegex("^[A-Za-z0-9_-]{1,60}$")] private static partial Regex Name();

    private Dictionary<string, string> Outfits()
    {
        if (outfits != null) return outfits;
        var all = new Dictionary<string, string>();
        foreach (var c in g.List("charactercard")) all.TryAdd($"girl{c.GetProperty("Detail").GetInt32():00}_l2d{c.GetProperty("Particular").GetInt32():00}", g.Text("item." + c.GetProperty("DescriptionIndex").GetString()) ?? "");
        foreach (var c in g.List("itemlist"))
            if (c.GetProperty("Genre").GetInt32() == 19 && int.TryParse(c.GetProperty("ExtParam1").GetString(), out int girl) && int.TryParse(c.GetProperty("ExtParam2").GetString(), out int suit)) all.TryAdd($"girl{girl:00}_l2d{suit:00}", g.Text("item." + c.GetProperty("DescriptionIndex").GetString()) ?? "");
        return outfits = all;
    }

    /// <summary>Every model of the installed game, the base bodies "l2d00" included: the tools unlock everything.</summary>
    public object List()
    {
        var mods = Mods.Read(g.Mods).Where(m => m.Problem == null).ToList(); var names = new SortedDictionary<string, bool>(StringComparer.OrdinalIgnoreCase);
        if (Directory.Exists(g.Models)) foreach (string d in Directory.EnumerateDirectories(g.Models)) if (File.Exists(Path.Combine(d, "model.json"))) names[Path.GetFileName(d)] = true;
        foreach (string f in mods.SelectMany(m => m.Files.Keys)) if (f.StartsWith(Root, StringComparison.OrdinalIgnoreCase) && f.EndsWith("/model.json", StringComparison.OrdinalIgnoreCase)) names.TryAdd(f[Root.Length..].Split('/')[0], false);
        return names.Select(n =>
        {
            var m = Regex.Match(n.Key, @"^girl(\d+)_"); string girl = m.Success ? g.Girls.GetValueOrDefault(int.Parse(m.Groups[1].Value)) ?? "Girl " + int.Parse(m.Groups[1].Value) : "Others";
            return new { name = n.Key, girl, title = n.Key.EndsWith("_l2d00") ? "Base body" : Outfits().GetValueOrDefault(n.Key) is { Length: > 0 } t ? t : m.Success ? "Model " + n.Key[(n.Key.IndexOf("_l2d") + 4)..] : n.Key, own = n.Value, mods = mods.Where(x => x.Files.Keys.Any(f => f.StartsWith(Root + n.Key + "/", StringComparison.OrdinalIgnoreCase))).Select(x => x.Id) };
        }).OrderBy(x => x.girl == "Others").ToList();
    }

    // ---- one model ----

    /// <summary>A file of a model as it is with this mod.</summary>
    private string? At(string name, Mods.Mod? m, string rel)
    {
        string place = Root + name + "/" + rel.Replace('\\', '/');
        if (rel.Contains("..") || Path.IsPathRooted(rel)) return null;
        if (m != null && m.Files.TryGetValue(place, out string? own)) return own;
        string file = Path.Combine(g.Models, name, rel.Replace('/', Path.DirectorySeparatorChar));
        return File.Exists(file) ? file : null;
    }
    private static string Good(string name) => Name().IsMatch(name) ? name : throw new Refusal("A model's name has only letters, digits, - and _.");

    private (Live2dRuntime Run, JsonObject About) Load(string name, Mods.Mod? m)
    {
        var about = JsonNode.Parse(DataFile.Bytes(At(Good(name), m, "model.json") ?? throw new Refusal("There is no model " + name)))!.AsObject();
        return (Build((string)about["model3"]!, f => At(name, m, f) is { } at ? DataFile.Bytes(at) : null), about);
    }

    private static Live2dRuntime Build(string model3, Func<string, byte[]?> read)
    {
        string? Text(string f) => read(f) is { } b ? System.Text.Encoding.UTF8.GetString(b).TrimStart('\ufeff') : null;
        var about = Model3Json.Parse(Text(model3) ?? throw new Refusal("The model has no " + model3));
        var moc = new Moc3Model(Moc3Reader.Read(read(about.MocFile) ?? throw new Refusal("The model has no " + about.MocFile)));
        var run = new Live2dRuntime(moc, about, Text);
        if (Text("start.json") is { } start)
        {
            using var d = JsonDocument.Parse(start);
            void Set(string part, string[] ids, float[] to) { if (d.RootElement.TryGetProperty(part, out var values)) for (int i = 0; i < ids.Length; i++) if (values.TryGetProperty(ids[i], out var v)) to[i] = v.GetSingle(); }
            Set("Parameters", moc.ParameterIds, run.BaseValues); Set("Parts", moc.PartIds, run.BasePartOpacities);
        }
        return run;
    }

    public object Open(string name, string mod)
    {
        var m = mod == "" ? null : ModEdit.Find(g, mod); var (run, about) = Load(name, m); var moc = run.Moc;
        var sequences = Sequences(name, about);
        return new
        {
            name, sequences, touches = Touches(name, sequences), expressions = run.Model3.ExpressionFiles.Select(f => Path.GetFileNameWithoutExtension(f).Replace(".exp3", "")), stand = (string?)about["stand"], motions = (about["motions"] as JsonObject)?.Select(x => new { name = x.Key, length = (double?)x.Value?["length"] ?? 0 }),
            textures = run.Model3.TextureFiles.Select(t => new { file = t, changed = m?.Files.ContainsKey(Root + name + "/" + t) == true }),
            whole = m?.Files.ContainsKey(Root + name + "/model.json") == true,
            meshes = Enumerable.Range(0, moc.DrawableCount).Select(i => new { id = i < moc.DrawableIds.Length ? moc.DrawableIds[i] : "mesh " + i, texture = moc.DrawableTextureIndices[i], blend = (int)moc.DrawableBlendModes[i], flags = moc.DrawableConstantFlags[i], count = moc.DrawableVertexCounts[i], uv = moc.DrawableUvs[i], index = moc.DrawableIndices[i], masks = moc.DrawableMasks[i].Where(x => x >= 0) }),
        };
    }

    /// <summary>A motion as pictures of the meshes, little-endian floats. For each picture: opacity of each mesh (0 when it is not drawn), its place in the order, then x and y of all points.</summary>
    public byte[] Frames(string name, string mod, string motion, int fps, Dictionary<string,string>? options = null)
    {
        fps = Math.Clamp(fps, 5, 60);
        var (run, about) = Load(name, mod == "" ? null : ModEdit.Find(g, mod));
        if (motion != "" && !run.TryPlayMotionByName("All/" + motion, true, out _) && !run.TryPlayMotionByName(motion, true, out _)) throw new Refusal("The model has no motion " + motion);
        ApplyOptions(run, options);
        double length = (double?)about["motions"]?[motion]?["length"] ?? 2; int frames = Math.Clamp((int)Math.Round(length * fps), 1, MostFrames);
        for (int i = 0; i < fps; i++) run.Update(1f / fps);     // hair and cloth come to rest first
        if (motion != "" && !run.TryPlayMotionByName("All/" + motion, true, out _)) run.TryPlayMotionByName(motion, true, out _);
        int meshes = run.Moc.DrawableCount, points = run.Moc.DrawableVertexCounts.Sum(); var all = new float[frames * (2 * meshes + 2 * points)]; int at = 0;
        for (int f = 0; f < frames; f++)
        {
            var now = run.Update(f == 0 ? 0 : 1f / fps);
            foreach (var d in now) all[at++] = d.Active ? d.Opacity : 0;
            foreach (var d in now) all[at++] = d.RenderOrder;
            for (int i = 0; i < meshes; i++) { now[i].Vertices.AsSpan(0, 2 * run.Moc.DrawableVertexCounts[i]).CopyTo(all.AsSpan(at)); at += 2 * run.Moc.DrawableVertexCounts[i]; }
        }
        return System.Runtime.InteropServices.MemoryMarshal.AsBytes(all.AsSpan()).ToArray();
    }

    public Reply Texture(string name, string mod, string file)
    {
        string at = At(Good(name), mod == "" ? null : ModEdit.Find(g, mod), file) ?? throw new Refusal("There is no picture " + file);
        if (Path.GetExtension(at).ToLowerInvariant() is not (".png" or ".jpg")) throw new Refusal("This is no picture.");
        return new Reply(200, "image/png", File.ReadAllBytes(at), Path.GetFileName(name + "-" + Path.GetFileName(file)));
    }

    /// <summary>Width and height of a PNG, or null when it is none.</summary>
    private static (int W, int H)? Size(byte[] png) => png.Length > 24 && png.AsSpan(0, 8).SequenceEqual(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 })
        ? (System.Buffers.Binary.BinaryPrimitives.ReadInt32BigEndian(png.AsSpan(16)), System.Buffers.Binary.BinaryPrimitives.ReadInt32BigEndian(png.AsSpan(20))) : null;

    public object Replace(string name, string mod, string file, byte[] png)
    {
        var m = ModEdit.Find(g, mod); var (run, _) = Load(name, m);
        if (!run.Model3.TextureFiles.Contains(file)) throw new Refusal("The model has no picture " + file);
        if (Size(png) is not { } now) throw new Refusal("This is no PNG picture.");
        if (now.W is <= 0 or > 16384 || now.H is <= 0 or > 16384) throw new Refusal("This picture is too large.");
        string? warning = At(name, null, file) is { } old && Size(File.ReadAllBytes(old)) is { } was && was.W * now.H != was.H * now.W ? $"The picture has another shape ({now.W} x {now.H}) than the game's ({was.W} x {was.H}): it will be stretched." : null;
        string to = ModEdit.Place(m, Root + name + "/" + file);
        Directory.CreateDirectory(Path.GetDirectoryName(to)!); Mods.Write(to, png);
        return new { warning };
    }

    /// <summary>Takes what a mod has for a model out again.</summary>
    public object Remove(string name, string mod)
    {
        var m = ModEdit.Find(g, mod); string stem = Root + Good(name) + "/"; int n = 0;
        foreach (var (rel, file) in m.Files) if (rel.StartsWith(stem, StringComparison.OrdinalIgnoreCase)) { File.Delete(file); n++; }
        return new { removed = n };
    }

    // ---- a whole model from Cubism ----

    /// <summary>The zip holds what Cubism Editor writes for a program: .model3.json, .moc3, the pictures and the .motion3.json files.</summary>
    public object Import(string name, string mod, byte[] zip)
    {
        var m = ModEdit.Find(g, mod); Good(name);
        var files = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase); long all = 0;
        ZipArchive z; try { z = new ZipArchive(new MemoryStream(zip)); } catch (InvalidDataException) { throw new Refusal("This is no zip file."); }
        using (z)
            foreach (var e in z.Entries.Where(e => e.Name != ""))
            {
                if ((all += e.Length) > 1L << 30 || files.Count > 5000) throw new Refusal("This model is too large.");
                using var s = e.Open(); var b = new MemoryStream(); s.CopyTo(b); files[e.FullName.Replace('\\', '/')] = b.ToArray();
            }
        var heads = files.Keys.Where(f => f.EndsWith(".model3.json", StringComparison.OrdinalIgnoreCase)).ToList();
        if (heads.Count != 1) throw new Refusal(heads.Count == 0 ? "The zip has no .model3.json file. Export the model from Cubism for a program (\"moc3\")." : "The zip has more than one model.");
        string stem = heads[0][..(heads[0].LastIndexOf('/') + 1)], model3 = heads[0][stem.Length..];
        byte[]? Read(string f) => f.Contains("..") ? null : files.GetValueOrDefault(stem + f.Replace('\\', '/'));
        Live2dRuntime run;
        try { run = Build(model3, Read); run.Update(0); }
        catch (Refusal) { throw; }
        catch (Exception e) when (e is not OutOfMemoryException) { throw new Refusal("The game cannot read this model: " + e.Message); }
        var used = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { model3, run.Model3.MocFile };
        foreach (string t in run.Model3.TextureFiles) { if (Read(t) is not { } png || Size(png) == null) throw new Refusal("The zip lacks the picture " + t + " (PNG)."); used.Add(t); }
        if (run.Model3.TextureFiles.Count == 0) throw new Refusal("The model has no pictures.");
        foreach (string? f in run.Model3.ExpressionFiles.Append(run.Model3.PhysicsFile).Append(run.Model3.PoseFile)) if (f != null && Read(f) != null) used.Add(f);

        // Every motion file counts, also those that the .model3.json does not name; the game asks for a motion by the name of its file.
        var motions = new JsonObject(); var list = new JsonArray();
        foreach (string f in files.Keys.Where(f => f.StartsWith(stem) && f.EndsWith(".motion3.json", StringComparison.OrdinalIgnoreCase)).Select(f => f[stem.Length..]).Order(StringComparer.Ordinal))
        {
            JsonElement meta; try { meta = JsonSerializer.Deserialize<JsonElement>(Read(f)!).GetProperty("Meta"); } catch (Exception e) when (e is JsonException or KeyNotFoundException or InvalidOperationException) { throw new Refusal("The motion " + f + " is damaged."); }
            string motion = Path.GetFileName(f)[..^".motion3.json".Length];
            motions[motion] = new JsonObject { ["file"] = f, ["length"] = meta.GetProperty("Duration").GetDouble(), ["loop"] = meta.TryGetProperty("Loop", out var l) && l.ValueKind == JsonValueKind.True };
            list.Add(new JsonObject { ["File"] = f }); used.Add(f);
        }
        var head = JsonNode.Parse(System.Text.Encoding.UTF8.GetString(Read(model3)!).TrimStart('\ufeff'))!.AsObject();
        head["FileReferences"]!["Motions"] = new JsonObject { ["All"] = list };

        // What the game knows of the model that this one stands in for: its places in the windows, and the motions that scenes ask for.
        var old = At(name, null, "model.json") is { } was ? JsonNode.Parse(DataFile.Bytes(was))!.AsObject() : null; var moc = run.Moc.Data; double ppu = moc.CanvasPixelsPerUnit;
        string? stand = old != null && motions.ContainsKey((string?)old["stand"] ?? "") ? (string?)old["stand"] : motions.Select(x => x.Key).FirstOrDefault(k => k.Contains("stand", StringComparison.OrdinalIgnoreCase) || k.Contains("idle", StringComparison.OrdinalIgnoreCase)) ?? motions.Select(x => x.Key).FirstOrDefault();
        var about = new JsonObject
        {
            ["version"] = 1, ["model3"] = model3, ["bundle"] = "", ["stand"] = stand, ["canvas"] = new JsonArray((double)moc.CanvasWidth, (double)moc.CanvasHeight), ["origin"] = new JsonArray((double)moc.CanvasOriginX, (double)moc.CanvasOriginY), ["ppu"] = ppu,
            ["scale"] = old?["scale"]?.DeepClone() ?? new JsonArray(1.0, 1.0), ["position"] = old?["position"]?.DeepClone() ?? new JsonArray(0.0, 0.0), ["motions"] = motions, ["cartoon"] = new JsonObject(), ["expressions"] = new JsonArray(), ["warnings"] = new JsonArray(),
        };
        var start = new JsonObject { ["Parameters"] = new JsonObject(run.Moc.ParameterIds.Zip(run.Moc.ParameterDefaultValues).DistinctBy(x => x.First).Select(x => KeyValuePair.Create(x.First, (JsonNode?)(double)x.Second))), ["Parts"] = new JsonObject(run.Moc.PartIds.Distinct().Select(x => KeyValuePair.Create(x, (JsonNode?)1.0))) };

        var write = used.ToDictionary(f => f, f => Read(f)!, StringComparer.OrdinalIgnoreCase); byte[] Json(JsonNode n) => JsonSerializer.SerializeToUtf8Bytes(n, new JsonSerializerOptions { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping });
        write[model3] = Json(head); write["model.json"] = Json(about); write["start.json"] = Json(start);
        foreach (string f in write.Keys) ModEdit.Place(m, Root + name + "/" + f);      // all of them are allowed, before the first is written
        Remove(name, mod);
        foreach (var (f, b) in write) { string to = ModEdit.Place(m, Root + name + "/" + f); Directory.CreateDirectory(Path.GetDirectoryName(to)!); Mods.Write(to, b); }
        var lost = (old?["motions"] as JsonObject)?.Select(x => x.Key).Where(k => !motions.ContainsKey(k)).ToList() ?? new();
        return new { name, motions = motions.Count, missing = lost, isNew = old == null };
    }
}
