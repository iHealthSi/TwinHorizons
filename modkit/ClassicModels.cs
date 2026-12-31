// Installed data only. Never expose a caller-supplied path to the filesystem.
using System.Text.Json;
using System.Security.Cryptography;
using System.Runtime.Loader;
using TwinHorizons.ToolData;

namespace ModKit;

public sealed partial class Models
{
    sealed class Entry(string id, string kind, string title)
    {
        public string Id => id;
        public string Kind => kind;
        public string Title => title;
        public object? Info { get; set; }
        public readonly Dictionary<string, Func<Reply>> Files = new(StringComparer.OrdinalIgnoreCase);
        public void File(string key, string path, string type = "image/png") =>
            Files[key] = () => new Reply(200, type, DataFile.Bytes(path));
    }

    private Dictionary<string, Entry>? catalogue;
    private readonly object catalogueGate = new();
    private Dictionary<string, Entry> Catalogue()
    {
        lock (catalogueGate)
        {
            if (catalogue != null) return catalogue;
            Dictionary<string, Entry> entries = new();
            void Add(Entry e) => entries[e.Id] = e;
#if CLASSIC_RUNTIME
                FirstModels(Add);
#endif
            SecondModels(Add);
            return catalogue = entries;
        }
    }

    public object ClassicList() => Catalogue().Values.OrderBy(e => e.Title).ToArray();
    public Reply ClassicFile(string id, string file) =>
        Catalogue().TryGetValue(id, out var entry) && entry.Files.TryGetValue(file, out var read)
            ? read() : throw new Refusal("This model or file is not in the catalogue.");

#if CLASSIC_RUNTIME
    private static readonly object RuntimeGate = new();
    private static bool loaded;
    private void LoadRuntime()
    {
        lock (RuntimeGate)
        {
            if (loaded) return;
            string? path = new[] { "program", "data/program", "library/bin/Debug", "library/bin/ExportRelease", "build/portable/data/program" }
                .Select(rel => Path.Combine(g.Folder, rel.Replace('/', Path.DirectorySeparatorChar), "Live2DUnity.dll")).FirstOrDefault(File.Exists);
            if (path == null) throw new Refusal("Choose the installed game with the FIRST HORIZON model library.");
            var bytes = File.ReadAllBytes(path);
            if (Convert.ToHexString(SHA256.HashData(bytes)) != "AB5787A048E3FF19DC0B1E1E9BDD029D3CF663AC75A097DF109E72A001217079")
                throw new Refusal("The installed model library is not a supported version.");
            // The library is loaded from a stream, so its own neighbours (the other libraries in program/) are found through this handler; an assembly the tools already loaded wins.
            string folder = Path.GetDirectoryName(path)!;
            AssemblyLoadContext.Default.Resolving += (ctx, name) =>
            {
                var already = ctx.Assemblies.FirstOrDefault(a => a.GetName().Name == name.Name);
                if (already != null) return already;
                string at = Path.Combine(folder, name.Name + ".dll");
                return File.Exists(at) ? ctx.LoadFromAssemblyPath(at) : null;
            };
            AssemblyLoadContext.Default.LoadFromStream(new MemoryStream(bytes));
            loaded = true;
        }
    }

    private void FirstModels(Action<Entry> add)
    {
        const string stem = "assets/content/artwork/live2d/";
        string ui = Path.Combine(g.First, "ui"), root = Path.Combine(ui, "text", stem);
        if (!Directory.Exists(root)) return;
        using var index = JsonDocument.Parse(DataFile.Bytes(Path.Combine(ui, "index.json")));
        var textures = index.RootElement.GetProperty("paths").EnumerateObject()
            .Where(x => x.Name.StartsWith(stem) && x.Name.EndsWith(".png")).ToDictionary(x => x.Name, x => x.Value[0]);
        foreach (string dir in Directory.EnumerateDirectories(root))
        {
            string name = Path.GetFileName(dir), config = Path.Combine(dir, name + ".model.json");
            if (!File.Exists(config)) continue;
            using var doc = JsonDocument.Parse(DataFile.Text(config));
            var model = doc.RootElement;
            string? Find(string? rel)
            {
                if (string.IsNullOrEmpty(rel) || rel.Contains("..") || rel.Contains('\\') || rel.Contains(':') || rel.StartsWith('/')) return null;
                string file = Path.Combine(dir, rel.ToLowerInvariant());
                return File.Exists(file) ? file : File.Exists(file + ".bytes") ? file + ".bytes" : null;
            }
            foreach (var outfit in model.GetProperty("models").EnumerateObject())
            {
                var data = outfit.Value;
                if (Find(data.Text("model")) is not string moc) continue;
                var entry = new Entry("first/" + name + "/" + outfit.Name, "classic", name + " · " + outfit.Name);
                List<string> pages = new();
                foreach (var t in data.GetProperty("textures").EnumerateArray())
                {
                    string key = stem + name + "/" + t.GetString()!.ToLowerInvariant();
                    if (!textures.TryGetValue(key, out var tex)) break;
                    string file = Path.Combine(ui, "tex", "bundles__assets_content_artwork_live2d_" + name, tex[1].GetInt64() + ".png");
                    if (!File.Exists(file)) break;
                    string page = $"page{pages.Count}.png";
                    pages.Add(page);
                    entry.File(page, file);
                }
                if (pages.Count == 0 || pages.Count != data.GetProperty("textures").GetArrayLength()) continue;
                string? physics = data.TryGetProperty("physics", out var phys) ? Find(phys.GetString()) : null;
                bool custom = data.TryGetProperty("custom_params", out var customParams) && customParams.ValueKind is JsonValueKind.True;
                List<object[]> defaults = new();
                if (model.TryGetProperty("default_params", out var ps))
                    foreach (var p in ps.EnumerateArray())
                    {
                        int number = p.TryGetProperty("model", out var dress) ? dress.GetInt32() : 0;
                        if (custom ? number.ToString() == outfit.Name : number <= 0)
                            defaults.Add([p.Text("id"), p.GetProperty("value").GetSingle()]);
                    }
                var job = JsonSerializer.SerializeToElement(new { moc, defaults });
                Reply Render(string? motion, string? expression)
                {
                    LoadRuntime();
                    return new Reply(200, motion == null ? "application/json" : "application/octet-stream",
                        Classic.Pose.Render(job, physics!, motion!, expression!));
                }
                entry.Files["base.json"] = () => Render(null, null);
                var paths = new Dictionary<string, string>();
                foreach (var item in model.GetProperty("motions").EnumerateArray())
                    if (Find(item.Text("file")) is string path) paths.TryAdd(item.Text("name"), path);
                if (paths.Count == 0) continue;
                string stand = new[] { "Mstand", "Mnormal" }.FirstOrDefault(paths.ContainsKey) ?? paths.Keys.First();
                var clips = new Dictionary<string, object>();
                void AddClip(string label, string motion, string? expression)
                {
                    string file = $"clip{clips.Count}.bin";
                    if (clips.TryAdd(label, new { file })) entry.Files[file] = () => Render(motion, expression);
                }
                foreach (var (label, path) in paths) AddClip(label, path, null);
                if (model.TryGetProperty("expressions", out var expressions))
                    foreach (var item in expressions.EnumerateArray())
                        if (Find(item.Text("file")) is string path) AddClip("Expression · " + item.Text("name"), paths[stand], path);
                double canvasH = model.TryGetProperty("canvas", out var cv) && cv.GetArrayLength() > 1 ? cv[1].GetDouble() : 1500;
                var (idle, touches) = ClassicBehaviour(name, paths.Keys.ToHashSet(), canvasH);
                entry.Info = new { clips, extract = new { pages, stand }, idle, touches };
                add(entry);
            }
        }
    }

    private Dictionary<string, List<(string Name, int Weight)>>? classicLoops;
    private List<Row>? classicActions;

    /// <summary>The idle sequence and touch reactions of a classic model, from the game's live2daction tables (first affection band), as the old viewer read them.</summary>
    private (List<List<string>> Idle, List<object> Touches) ClassicBehaviour(string npc, HashSet<string> clips, double height)
    {
        var idle = new List<List<string>>();
        var touches = new List<object>();
        try
        {
            // These two tables carry their column names on the first line, not the third.
            List<Row> RawTable(string rel)
            {
                string file = Path.Combine(g.First, "setting", rel.Replace('/', Path.DirectorySeparatorChar));
                if (!File.Exists(file)) return new();
                var lines = DataFile.Text(file).Replace("\r", "").Split('\n');
                var names = new Dictionary<string, int>();
                var head = lines[0].Split('\t');
                for (int i = 0; i < head.Length; i++) if (head[i].Trim() is { Length: > 0 } n) names.TryAdd(n, i);
                return lines.Skip(1).Where(l => l.Trim() != "").Select(l => new Row(names, l.Split('\t'))).ToList();
            }
            classicLoops ??= RawTable("live2daction/loop_list.txt").Where(r => r["key"] != "").ToDictionary(r => r["key"].Trim(),
                r => Enumerable.Range(1, 25).Select(i => r[$"action{i}"].Split(',').Select(x => x.Trim()).ToArray())
                    .Where(p => p.Length > 0 && p[0] != "").Select(p => (p[0], p.Length > 1 && int.TryParse(p[1], out int w) ? w : 1)).ToList());
            classicActions ??= RawTable("live2daction/action_list.txt");
            string band = classicActions.FirstOrDefault().Names?.Keys.FirstOrDefault(k => System.Text.RegularExpressions.Regex.IsMatch(k, @"^\[\d+,\d+\]$")) ?? "";
            if (band == "") return (idle, touches);
            List<string> Options(List<(string Name, int W)> items)
            {
                var out_ = new List<string>();
                foreach (var (n, w) in items)
                {
                    List<(string Name, int Weight)> one = new() { (n, w) };
                    IEnumerable<(string Name, int Weight)> entries = n.StartsWith("L")
                        ? (classicLoops.TryGetValue(n, out var sub) ? sub : new()) : one;
                    foreach (var (c, weight) in entries)
                    {
                        if (!clips.Contains(c)) continue;
                        for (int i = 0; i < Math.Max(1, weight); i++) out_.Add(c);
                    }
                }
                return out_;
            }
            List<string> Cells(string loopKey) => classicLoops.TryGetValue(loopKey, out var cells) ? Options(cells) : new();
            var mine = classicActions.Where(r => r["name"].Trim() == npc && r["action"].Trim() != "").GroupBy(r => r["action"].Trim()).ToDictionary(x => x.Key, x => x.First());
            Row? main = mine.TryGetValue("ui_main_loop", out var m1) ? m1 : mine.TryGetValue("ui_diy_loop", out var m2) ? m2 : null;
            if (main is Row row && classicLoops.TryGetValue(row[band].Trim(), out var loopCells))
                foreach (var cell in loopCells)
                {
                    var step = Options(new() { cell });
                    if (step.Count > 0) idle.Add(step);
                }
            foreach (var (action, r) in mine)
            {
                if (!System.Text.RegularExpressions.Regex.IsMatch(action, @"^(ui_coffee_)?touch_(head|face|nose|hand_[lr]|yanjing)$")) continue;
                var play = Cells(r[band].Trim());
                string region = r["region"].Trim();
                object? where = null;
                if (region.StartsWith("["))
                {
                    var b = System.Text.RegularExpressions.Regex.Matches(region, @"-?\d+(?:\.\d+)?").Select(m => double.Parse(m.Value)).ToList();
                    // The table holds [x, y, width, height] in model units, y up; the page wants [x0, y0, x1, y1].
                    if (b.Count == 4) where = new[] { b[0], b[1], b[0] + b[2], b[1] + b[3] };
                }
                else if (region != "") where = new Dictionary<string, string> { ["drawable"] = region };
                if (play.Count > 0 && where != null) touches.Add(new { action, region = where, clips = play.Distinct().ToList() });
            }
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or KeyNotFoundException) { }
        return (idle, touches);
    }

#endif

    private void SecondModels(Action<Entry> add)
    {
        string ui = Path.Combine(g.Folder, "assets-converted", "ui");
        if (!File.Exists(Path.Combine(ui, "assets.json"))) return;
        using var assets = JsonDocument.Parse(DataFile.Bytes(Path.Combine(ui, "assets.json")));
        var groups = new Dictionary<string, Entry>();
        foreach (var asset in assets.RootElement.EnumerateObject())
        {
            int split = asset.Name.IndexOf(".u|", StringComparison.Ordinal);
            if (split <= 0) continue;
            string group = asset.Name[..split], key = asset.Name[(split+3)..];
            if (!long.TryParse(key, out _) || !group.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '/' or '-')) continue;
            bool spine = group.StartsWith("2danimation/");
            if (!spine && !group.StartsWith("cardbig/") && !group.StartsWith("l2dcard/") && !group.StartsWith("poster/")) continue;
            string bundle = group.Replace("/", "__");
            var v = asset.Value;
            if (!v.TryGetProperty("t", out var t) || !v.TryGetProperty("n", out var n)) continue;
            string title = n.GetString()!;
            if (!groups.TryGetValue(group, out var e)) groups[group] = e = new Entry(group, "spine", group.Split('/').Last());
            if (t.GetString() == "TextAsset" && spine)
            {
                string text = Path.Combine(ui, "spine", bundle, key + ".txt");
                if (File.Exists(text)) e.File(title.EndsWith(".atlas") ? "atlas" : "skeleton", text, "text/plain");
            }
            if (t.GetString() != "Texture2D") continue;
            string file = Path.Combine(ui, "tex", bundle, key + ".png");
            if (!File.Exists(file)) continue;
            if (spine) e.File(title + ".png", file);
            else
            {
                var picture = new Entry(asset.Name, "static", title);
                picture.File("image.png", file);
                add(picture);
            }
        }
        foreach (var e in groups.Values)
            if (e.Files.ContainsKey("atlas") && e.Files.ContainsKey("skeleton"))
            {
                e.Info = new { spine = new { atlas = "atlas", skeleton = "skeleton" } };
                add(e);
            }
        TitleScreens(groups, ui, add);
    }

    // The login titles of spine_catalog.py's title config: Hall over its two pictures; Sky, Snow and Shards over
    // the login girls, the 2danimation/girl1002_2da01..03 Spine entries SecondModels found (those entries serve
    // the skeleton, the atlas and the pages through the title's base); and the earlier City title (bg_login02),
    // a sprite rig the game never placed on the login canvas, as the still picture of its backdrop. The scenes
    // keep the old scene.json format that web/screen.js refits and SpineModel draws; only fixed file aliases are
    // exposed through Entry.File, nothing is embedded or copied.
    private void TitleScreens(Dictionary<string, Entry> groups, string ui, Action<Entry> add)
    {
        const double FrameW = 1560.0, FrameH = 720.0, Wide = 16.0 / 9.0;    // the login canvas and the picture adapter
        const double LogoW = 848.0 * 0.68, LogoH = 292.0 * 0.68;            // the game logo at its login size and scale
        string Url(string id, string file) => "/api/classic/file?id=" + Uri.EscapeDataString(id) + "&file=" + file;
        // The one converted PNG of a bundle directory (its file name is numeric), with its size, or null.
        (string At, int W, int H)? Picture(string bundle)
        {
            string dir = Path.Combine(ui, "tex", bundle);
            if (!Directory.Exists(dir)) return null;
            string? at = Directory.EnumerateFiles(dir, "*.png")
                .FirstOrDefault(f => long.TryParse(Path.GetFileNameWithoutExtension(f), out _));
            return at != null && Size(DataFile.Bytes(at)) is { } wh ? (at, wh.W, wh.H) : null;
        }
        object Logo(string id, double x, double y) =>
            new { url = Url(id, "logo.png"), x, y, w = LogoW, h = LogoH, layer = "logo" };

        // Hall: Image1 (bg_login1) stretched over the screen; Image2 (bg_login2, the girls) at its measured rect.
        if (Picture("bg__bg_login1_png") is { } bg1 && Picture("bg__bg_login2_png") is { } bg2 && Picture("ui_tx__ui_login") is { } emblem)
        {
            var hall = new Entry("title/hall", "titles", "Hall");
            hall.File("bg1.png", bg1.At);
            hall.File("bg2.png", bg2.At);
            hall.File("logo.png", emblem.At);
            hall.Info = new
            {
                format = "title",
                scene = new
                {
                    frame = new[] { FrameW, FrameH },
                    back = new object[]
                    {
                        new { url = Url("title/hall", "bg1.png"), x = 0.0, y = 0.0, w = FrameW, h = FrameH, fit = "stretch" },
                        new { url = Url("title/hall", "bg2.png"), x = -23.0, y = -FrameH / 2 + 364.0, w = 1529.0, h = 765.0 }
                    },
                    front = new object[] { Logo("title/hall", -17.85, -36.0) }
                }
            };
            add(hall);
        }

        // Sky, Snow and Shards: the title picture covers the canvas, the logo keeps its corner, and the girl of
        // the layout table (suit = 2da number) stands at her place with her title clip preselected (extract.stand).
        void Animated(string id, string name, string bundle, int suit, string animation,
            double x, double y, double scale, Dictionary<string, double> bones, double logoX, double logoY)
        {
            string girl = "2danimation/girl1002_2da" + suit.ToString("00");
            if (!groups.TryGetValue(girl, out var entry) || !entry.Files.ContainsKey("skeleton") || !entry.Files.ContainsKey("atlas")) return;
            if (Picture(bundle) is not { } bg || Picture("ui_tx__ui_login") is not { } emblem) return;
            double k = Math.Max(FrameW / bg.W, FrameH / bg.H) * Math.Max(1.0, FrameW / FrameH / Wide);
            var title = new Entry(id, "titles", name);
            title.File("bg.png", bg.At);
            title.File("logo.png", emblem.At);
            title.Info = new
            {
                format = "title",
                @base = Url(girl, ""),                    // the girl entry serves the skeleton, the atlas and the pages
                spine = new { skeleton = "skeleton", atlas = "atlas" },
                extract = new { stand = animation },
                scene = new
                {
                    frame = new[] { FrameW, FrameH },
                    back = new object[]
                    {
                        new { url = Url(id, "bg.png"), x = 0.0, y = 0.0, w = bg.W * k, h = bg.H * k,
                              fit = "cover", src = new[] { bg.W, bg.H }, wide = Wide }
                    },
                    front = new object[] { Logo(id, logoX, logoY) },
                    spine = new { key = "girl1002/2da" + suit.ToString("00"), x, y, scale, animation, bones }
                }
            };
            add(title);
        }
        Animated("title/sky", "Sky", "bg__bg_login04_png", 2, "Mgirl01_stand", -15.5, -106.76, 1.33, new(), -317.0, 222.0);
        Animated("title/snow", "Snow", "bg__bg_login03_png", 1, "idle", -50.5, -42.5, 1.33,
            new() { ["ailin_zx"] = 1483.21, ["ailin_50"] = 1103.13, ["ailin_55"] = 1119.71 }, 300.0, 212.0);
        Animated("title/shards", "Shards", "bg__bg_login05_png", 3, "Mgirl09_stand", 0.0, 0.0, 0.83, new(), 300.0, 212.0);

        // The earlier title: bg_login02 on its own, still, as the game would set it on the rig's backdrop.
        if (Picture("bg__bg_login02_png") is { } old)
        {
            var city = new Entry("title/oldlogin", "titles", "City (old title)");
            city.File("image.png", old.At);
            city.Info = new { still = true };
            add(city);
        }
    }
}
