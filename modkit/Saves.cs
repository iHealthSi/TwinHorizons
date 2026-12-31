// Reads and updates local saves and the game's combined save exports.
using System.Globalization;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using TwinHorizons.ToolData;

namespace ModKit;

public sealed partial class Saves(Game g)
{
    private const string Mark = "twinHorizons";
    private static readonly JsonSerializerOptions Plain = new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    /// <summary>The save sections and their associated files.</summary>
    private sealed class Whole { public string Name = "", File = ""; public bool Live; public readonly Dictionary<string, JsonNode> Parts = new(); }
    private string ClassicState => Path.Combine(g.ClassicKey, "state.json");
    private (string Key, string File)[] Places =>
    [
        (g.MainKey, "state.json"), (g.ClassicKey, ClassicState),
        ("horizons", "horizons.json"), ("budget", "budget.json"),
        ("progress2", "progress.json"), ("progress1", Path.Combine(g.ClassicKey, "progress.json"))
    ];
    private readonly Dictionary<string, Whole> loaded = new();

    // ---- reading ----

    private string At(string name) => Path.Combine(g.SavesFolder, name.Replace('/', Path.DirectorySeparatorChar));

    public object List()
    {
        var all = new List<object>();
        if (File.Exists(At("state.json")) || File.Exists(At(ClassicState))) all.Add(Line("live", "The save of the game", new[] { "state.json", ClassicState }.Select(At).Where(File.Exists).Max(File.GetLastWriteTime)));
        foreach (var (id, w) in loaded) all.Add(Line(id, w.Name, DateTime.Now));
        if (Directory.Exists(At("backups")))
            foreach (var f in new DirectoryInfo(At("backups")).GetFiles("*.json").OrderByDescending(f => f.LastWriteTimeUtc).Take(60)) all.Add(Line("backup/" + f.Name, "Backup " + f.Name[..^5], f.LastWriteTime));
        return new { folder = g.SavesFolder, saves = all };
        object Line(string id, string name, DateTime at) => new { id, name, at = at.ToString("yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture), headline = Headline(id) };
    }

    private string Headline(string id)
    {
        try
        {
            var w = Get(id); var parts = new List<string>();
            if (w.Parts.TryGetValue(g.MainKey, out var a)) { var p = Player2(a); parts.Add($"NEXT: {(string?)p["name"] ?? "no name"}, level {Num(p["level"])}, {Rows(p["girls"]).Count()} girls, {Rows(p["inventory"]).Count(i => Num(i["genre"]) == 1)} cards"); }
            if (w.Parts.TryGetValue(g.ClassicKey, out var b)) { var p = (JsonObject)b["player"]!; parts.Add($"FIRST: {(string?)p["name"] ?? "no name"}, level {Num(p["level"])}, gold {Num(p["gold"])}"); }
            return string.Join(" · ", parts);
        }
        catch (Exception e) when (e is Refusal or IOException or InvalidOperationException or KeyNotFoundException) { return ""; }
    }

    private Whole Get(string id)
    {
        if (loaded.TryGetValue(id, out var w)) return w;
        if (id == "live")
        {
            w = new Whole { Name = "The save of the game", Live = true };
            foreach (var (key, file) in Places) if (File.Exists(At(file))) w.Parts[key] = Node(SafeFile.Text(At(file)));
            if (!w.Parts.ContainsKey(g.MainKey) && !w.Parts.ContainsKey(g.ClassicKey)) throw new Refusal("There is no save yet. Start the game once.");
            return Checked(w);
        }
        if (id.StartsWith("backup/") && Path.GetFileName(id) is var name && File.Exists(Path.Combine(At("backups"), name))) return Read(SafeFile.Text(Path.Combine(At("backups"), name)), name);
        throw new Refusal("This save is not there any more.");
    }

    private static JsonNode Node(string text)
    {
        try { return JsonNode.Parse(text.TrimStart('\ufeff')) ?? throw new Refusal("The save is empty."); } catch (JsonException) { throw new Refusal("The save is damaged."); }
    }

    private Whole Read(string text, string name)
    {
        var w = new Whole { Name = name };
        if (Node(text) is not JsonObject o) throw new Refusal("This file is no save of the game.");
        if (o[Mark] is { } mark)
        {
            if (mark.GetValueKind() != JsonValueKind.Number || (int)mark > 1) throw new Refusal("This save comes from a newer version of the game.");
            foreach (var (k, v) in o.ToList()) if (k != Mark && v != null) { o.Remove(k); w.Parts[k] = v; }
        }
        else w.Parts[o["game"]?.GetValueKind() == JsonValueKind.String ? g.ClassicKey : g.MainKey] = o;
        return Checked(w);
    }

    private Whole Checked(Whole w)
    {
        bool good = false;
        if (w.Parts.TryGetValue(g.MainKey, out var a)) { if (a is not JsonObject { } o || o["players"] is not JsonObject { Count: > 0 } p || p.First().Value is not JsonObject) throw new Refusal("This file is no save of the game."); if (o["schemaVersion"] is { } v && Num(v) > 1) throw new Refusal("This save comes from a newer version of the game."); good = true; }
        if (w.Parts.TryGetValue(g.ClassicKey, out var b)) { if (b is not JsonObject { } o || (string?)o["game"] != g.ClassicKey || o["player"] is not JsonObject || o["items"] is not JsonArray || o["stages"] is not JsonObject) throw new Refusal("This file is no save of the game."); if (Num(o["schema"]) > 1) throw new Refusal("This save comes from a newer version of the game."); good = true; }
        return good ? w : throw new Refusal("This file is no save of the game.");
    }

    public object Load(byte[] body, string name)
    {
        var w = Read(Encoding.UTF8.GetString(body), name == "" ? "Opened file" : Path.GetFileName(name));
        Directory.CreateDirectory(At("backups"));
        string clean = new string(w.Name.Where(c => char.IsLetterOrDigit(c) || c is '-' or '_' or '.').ToArray());
        if (clean.Length > 40) clean = clean[..40];
        string file = $"imported-{DateTime.Now:yyyyMMdd-HHmmss-fffffff}-{(clean == "" ? "save" : clean)}.json";
        SafeFile.Write(Path.Combine(At("backups"), file), Pack(w));
        string id = "backup/" + file;
        loaded[id] = w;
        return new { id };
    }

    /// <summary>Puts a backup or opened save back into the game's files. The save that is there now is kept as a backup first.</summary>
    public object Restore(string id)
    {
        if (id == "live") throw new Refusal("The live save is already the game's save.");
        var w = Get(id);
        var copy = new Whole { Name = w.Name, Live = true };
        foreach (var (k, v) in w.Parts) copy.Parts[k] = v.DeepClone();
        Whole old;
        try { old = Get("live"); }
        catch (Refusal) { old = new Whole { Name = "The save of the game", Live = true }; }
        var log = new List<string>();
        WriteLive(old, copy, log, whole: true);
        loaded.Remove(id);
        return new { id = "live", log };
    }

    public byte[] Export(string id) => Encoding.UTF8.GetBytes(Pack(Get(id)));

    private static string Pack(Whole w)
    {
        var s = new StringBuilder("{\"" + Mark + "\":1");
        foreach (var (k, v) in w.Parts) s.Append(",\n").Append(JsonSerializer.Serialize(k)).Append(":").Append(v.ToJsonString(Plain));
        return s.Append('}').ToString();
    }

    // ---- what the page shows ----

    private static long Num(JsonNode? n) => n?.GetValueKind() == JsonValueKind.Number ? n.AsValue().TryGetValue(out long l) ? l : n.AsValue().TryGetValue(out int i) ? i : (long)n.AsValue().GetValue<double>() : 0;
    private static JsonObject Player2(JsonNode s) => (JsonObject)s["players"]!.AsObject().First().Value!;
    private static IEnumerable<JsonObject> Rows(JsonNode? n) => n is JsonArray a ? a.OfType<JsonObject>() : Array.Empty<JsonObject>();
    private static string Card(JsonObject i) => $"{Num(i["genre"])}-{Num(i["detail"])}-{Num(i["particular"])}-{Num(i["templateLevel"])}";

    public object Open(string id)
    {
        var w = Get(id);
        return new { id, name = w.Name, live = w.Live, mode = Mode(w), next = w.Parts.TryGetValue(g.MainKey, out var a) ? Next(a) : null, first = w.Parts.TryGetValue(g.ClassicKey, out var b) ? First(b) : null };
    }

    private object Next(JsonNode s)
    {
        var p = Player2(s); var n = names2 ??= new Names2(g);
        var money = Rows(p["money"]).GroupBy(m => (int)Num(m["id"])).ToDictionary(m => m.Key, m => Num(m.First()["count"]));
        var stars = Rows(p["levels"]).GroupBy(l => Num(l["id"])).ToDictionary(l => l.Key, l => Num(l.First()["star"]));
        var owned = Rows(p["inventory"]).Where(i => Num(i["genre"]) == 1).Select(Card).ToHashSet();
        return new
        {
            name = (string?)p["name"], level = Num(p["level"]), exp = Num(p["exp"]), proficiency = Num(p["fightPower"]), expCaps = n.Exp, outfits = NextOutfits(p, n), unlocks = n.Unlocks, mostLevel = n.Exp.Keys.DefaultIfEmpty(1).Max(),
            money = n.Money.Select(m => new { id = m.Key, name = m.Value.Name, count = money.GetValueOrDefault(m.Key), most = m.Value.Most, main = main2.Contains(m.Key) }).OrderBy(m => m.main ? 0 : 1).ThenBy(m => m.main ? Array.IndexOf(main2, m.id) : 0).ThenBy(m => m.name),
            girls = Rows(p["girls"]).Select(x => new { id = Num(x["girlId"]), name = g.Girls.GetValueOrDefault((int)Num(x["girlId"])) ?? "Girl " + Num(x["girlId"]), mood = x["vigor"] == null ? 100 : Num(x["vigor"]), level = Num(x["level"]), most = Num(x["girlId"]) > 200 ? n.LinkTop : n.GirlTop }).OrderBy(x => x.id),
            cards = Rows(p["inventory"]).Where(i => Num(i["genre"]) == 1).Select(i => { n.Cards.TryGetValue(Card(i), out var c); return new { guid = Num(i["guid"]), key = Card(i), name = c.Name ?? "Card " + Card(i), rarity = c.Rarity, caps = c.Caps ?? Names2.Caps, level = Num(i["enhanceLevel"]), stage = Num(i["breakLevel"]), skills = i["cardSkillLevels"] is JsonArray k ? k.Select(Num).ToArray() : new long[] { 1, 1, 1, 1 } }; }).OrderBy(c => c.key, Numbers.Order),
            more = n.Cards.Where(c => !owned.Contains(c.Key)).Select(c => new { key = c.Key, name = c.Value.Name, rarity = c.Value.Rarity }).OrderBy(c => c.key, Numbers.Order),
            caps = Names2.Caps,
            chapters = n.Stages.GroupBy(x => (x.Chapter, x.Difficulty)).Select(c => new { key = $"{c.Key.Chapter}-{c.Key.Difficulty}", name = c.Key.Chapter == 100 ? "Fantasy Oath" : g.Text("ui.chapter.normal." + c.Key.Chapter) ?? "Chapter " + c.Key.Chapter, difficulty = c.Key.Difficulty switch { 1 => "Normal", 2 => "Hard", 3 => "Challenge", _ => "" }, stages = c.Select(x => new { id = x.Id, name = x.Name, won = stars.GetValueOrDefault(x.Id) >> 3 > 0 }) }),
        };
    }

    private object First(JsonNode s)
    {
        var p = (JsonObject)s["player"]!; var n = names1 ??= new Names1(g); var stages = (JsonObject)s["stages"]!;
        return new
        {
            name = (string?)p["name"], level = Num(p["level"]), exp = Num(p["exp"]), mostLevel = 70, expCaps = n.Exp, outfits = FirstOutfits(s, n), gold = Num(p["gold"]), diamonds = Num(p["diamonds"]), stamina = Num(p["stamina"]), vip = Num(p["vipLevel"]), vipTop = n.VipTop,
            girls = (s["girls"] as JsonObject ?? new JsonObject()).Select(x => new { id = x.Key, name = n.Girl(x.Key), level = Num(x.Value!["level"]) }),
            items = Rows(s["items"]).Select(i => new { guid = Num(i["guid"]), key = (string?)i["id"], name = n.Item((string?)i["id"] ?? ""), count = Num(i["count"]), level = Num(i["enhance"]), wears = i["enhance"] != null }),
            more = n.Items.Select(i => new { key = i.Key, name = i.Value.Name, kind = i.Value.Kind }),
            chapters = n.Stages.GroupBy(x => (x.Chapter, x.Difficulty)).Select(c => new { key = $"{c.Key.Chapter}-{c.Key.Difficulty}", name = n.Text("chapterdesc", $"chapter{c.Key.Chapter}.name") ?? "Chapter " + c.Key.Chapter, difficulty = c.Key.Difficulty switch { 1 => "Normal", 2 => "Hard", _ => "" }, stages = c.Select(x => new { id = x.Id, name = x.Name, won = Num(stages[x.Id]?["wins"]) > 0 }) }),
        };
    }

    // ---- changes ----

    private static long Whole_(JsonElement v, long lo, long hi, string what)
    {
        if (v.ValueKind != JsonValueKind.Number || !v.TryGetInt64(out long n)) throw new Refusal(what + " needs a whole number.");
        return n >= lo && n <= hi ? n : throw new Refusal($"{what}: {n} is not between {lo} and {hi}.");
    }
    private static IEnumerable<JsonProperty> Part(JsonElement q, string part) => q.TryGetProperty(part, out var v) && v.ValueKind == JsonValueKind.Object ? v.EnumerateObject() : Enumerable.Empty<JsonProperty>();
    private static IEnumerable<JsonElement> List(JsonElement q, string part) => q.TryGetProperty(part, out var v) && v.ValueKind == JsonValueKind.Array ? v.EnumerateArray() : Enumerable.Empty<JsonElement>();

    /// <summary>Changes a copy of the save, and only when every change is good does it go anywhere: into the game's own files, after a backup, or into the opened file.</summary>
    public object Edit(JsonElement q)
    {
        string id = q.Text("id"); var w = Get(id);
        var copy = new Whole { Name = w.Name, Live = w.Live };
        foreach (var (k, v) in w.Parts) copy.Parts[k] = v.DeepClone();
        var log = new List<string>();
        if (q.TryGetProperty("next", out var a) && copy.Parts.TryGetValue(g.MainKey, out var s2)) Change2(s2, a, log);
        if (q.TryGetProperty("first", out var b) && copy.Parts.TryGetValue(g.ClassicKey, out var s1)) Change1(s1, b, log);
        if (q.TryGetProperty("mode", out _)) ChangeMode(copy, q.Text("mode"), log);
        if (log.Count == 0) return new { id, log };
        if (copy.Parts.TryGetValue(g.MainKey, out var state2) && state2 is JsonObject top && w.Parts.TryGetValue(g.MainKey, out var was2) && !JsonNode.DeepEquals(state2, was2)) top["updatedAt"] = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss.000Z", CultureInfo.InvariantCulture);
        Checked(copy);
        if (!w.Live)
        {
            if (id.StartsWith("backup/") && Path.GetFileName(id) is var file && File.Exists(Path.Combine(At("backups"), file)))
            {
                SafeFile.Write(Path.Combine(At("backups"), file), Pack(copy));
                loaded[id] = copy;
                return new { id, log };
            }
            string to = loaded.ContainsKey(id) ? id : "file/" + (loaded.Count + 1); if (to != id) copy.Name = w.Name + ", changed"; loaded[to] = copy; return new { id = to, log };
        }
        WriteLive(w, copy, log);
        return new { id, log };
    }

    /// <summary>The game holds "state.json.lock" while it runs (ui/Host/SaveFolder.cs), and it would write over our changes.</summary>
    private void WriteLive(Whole old, Whole now, List<string> log, bool whole = false)
    {
        var held = new List<FileStream>();
        try
        {
            foreach (string part in new[] { "state.json", ClassicState })
                if (Directory.Exists(Path.GetDirectoryName(At(part))))
                    try { held.Add(new FileStream(At(part) + ".lock", FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None, 1, FileOptions.DeleteOnClose)); }
                    catch (IOException) { throw new Refusal("The game is running. Close it, then save again."); }
            foreach (var (key, file) in (whole ? Places : Places.Take(2)))
                if (old.Parts.TryGetValue(key, out var was) && File.Exists(At(file)) && !JsonNode.DeepEquals(was, Node(SafeFile.Text(At(file))))) throw new Refusal("The game changed this save in the meantime. Open it again.");
            string backup = Path.Combine(At("backups"), $"before-edit-{DateTime.Now:yyyyMMdd-HHmmss-fffffff}.json");
            SafeFile.Write(backup, Pack(old));
            foreach (var (key, file) in (whole ? Places : Places.Take(2)))
            {
                if (now.Parts.TryGetValue(key, out var part))
                {
                    if (!JsonNode.DeepEquals(part, old.Parts.GetValueOrDefault(key)))
                    {
                        Directory.CreateDirectory(Path.GetDirectoryName(At(file))!);
                        SafeFile.Write(At(file), part.ToJsonString(Plain));
                    }
                }
                else if (whole && File.Exists(At(file))) SafeFile.Patiently(At(file), () => File.Delete(At(file)));
            }
            log.Add("The save before this is kept: " + Path.GetFileName(backup));
        }
        finally { foreach (var f in held) f.Dispose(); }
    }

    private void Change2(JsonNode s, JsonElement q, List<string> log)
    {
        var p = Player2(s); var n = names2 ??= new Names2(g);
        JsonArray Array(string name) { if (p[name] is not JsonArray a) p[name] = a = new JsonArray(); return a; }
        void Set(JsonObject o, string field, long to, string what) { if (Num(o[field]) == to && o[field] != null) return; log.Add($"{what}: {Num(o[field])} to {to}"); o[field] = to; }
        if (q.TryGetProperty("level", out var level))
        {
            long to = Whole_(level, 1, n.Exp.Keys.DefaultIfEmpty(1).Max(), "Manager level");
            if (to != Num(p["level"])) { Set(p, "level", to, "Manager level"); p["exp"] = 0; }
        }
        MoreNext(p, n, q, log);
        foreach (var m in Part(q, "money"))
        {
            if (!int.TryParse(m.Name, out int id) || !n.Money.TryGetValue(id, out var about)) throw new Refusal("There is no currency " + m.Name);
            long to = Whole_(m.Value, 0, about.Most, about.Name); var row = Rows(p["money"]).FirstOrDefault(r => Num(r["id"]) == id);
            if (row == null && to > 0) Array("money").Add(row = new JsonObject { ["id"] = id, ["count"] = 0 });
            if (row != null) Set(row, "count", to, about.Name);
        }
        foreach (var x in Part(q, "girls"))
        {
            var row = Rows(p["girls"]).FirstOrDefault(r => Num(r["girlId"]).ToString() == x.Name) ?? throw new Refusal("The save has no girl " + x.Name);
            string name = g.Girls.GetValueOrDefault((int)Num(row["girlId"])) ?? "Girl " + x.Name;
            long to = Whole_(x.Value, 1, Num(row["girlId"]) > 200 ? n.LinkTop : n.GirlTop, name + ", affection");
            if (to != Num(row["level"])) { Set(row, "level", to, name + ", affection"); row["exp"] = 0; }
        }
        foreach (var x in Part(q, "cards"))
        {
            var row = Rows(p["inventory"]).FirstOrDefault(r => Num(r["genre"]) == 1 && Num(r["guid"]).ToString() == x.Name) ?? throw new Refusal("The save has no card " + x.Name);
            string name = n.Cards.TryGetValue(Card(row), out var c) ? c.Name : "Card";
            long stage = x.Value.TryGetProperty("stage", out var st) ? Whole_(st, 0, 3, name + ", limit break") : Num(row["breakLevel"]);
            int[] caps = n.Cards.TryGetValue(Card(row), out var tpl) && tpl.Caps != null ? tpl.Caps : Names2.Caps;
            long lv = Whole_(x.Value.TryGetProperty("level", out var l) ? l : JsonSerializer.SerializeToElement(Math.Max(1, Num(row["enhanceLevel"]))), 1, caps[(int)Math.Clamp(stage, 0, caps.Length - 1)], name + ", level");
            Set(row, "breakLevel", stage, name + ", limit break");
            if (lv != Num(row["enhanceLevel"])) { Set(row, "enhanceLevel", lv, name + ", level"); row["enhanceExp"] = 0; }
            if (x.Value.TryGetProperty("skills", out var skills))
            {
                var to = skills.EnumerateArray().Select(k => Whole_(k, 1, 4, name + ", skill")).ToArray();
                if (to.Length != 4) throw new Refusal(name + " has four skills.");
                var was = row["cardSkillLevels"] is JsonArray k0 ? k0.Select(Num).ToArray() : new long[] { 1, 1, 1, 1 };
                if (!was.SequenceEqual(to)) { row["cardSkillLevels"] = new JsonArray(to.Select(t => (JsonNode)t).ToArray()); log.Add($"{name}, skills: {string.Join("/", was)} to {string.Join("/", to)}"); }
            }
        }
        foreach (var e in List(q, "addCards"))
        {
            string key = e.GetString() ?? "";
            if (!n.Cards.TryGetValue(key, out var c)) throw new Refusal("There is no card " + key);
            var bag = Array("inventory");
            if (Rows(bag).Any(i => Card(i) == key)) throw new Refusal(c.Name + " is in the save already.");
            var k = key.Split('-').Select(long.Parse).ToArray(); long guid = Math.Max(Math.Max(1, Num(p["nextItemGuid"])), Rows(bag).Select(i => Num(i["guid"])).DefaultIfEmpty(0).Max() + 1);
            bag.Add(new JsonObject { ["guid"] = guid, ["genre"] = k[0], ["detail"] = k[1], ["particular"] = k[2], ["templateLevel"] = k[3], ["count"] = 1, ["createTime"] = DateTimeOffset.UtcNow.ToUnixTimeSeconds(), ["enhanceLevel"] = 1, ["enhanceExp"] = 0, ["breakLevel"] = 0, ["lockOn"] = 0, ["cardSkillLevels"] = new JsonArray(1, 1, 1, 1) });
            p["nextItemGuid"] = guid + 1; log.Add("New card: " + c.Name);
            // A card put in by hand needs the row of its girl too; the values are those of the game's server for a new girl.
            if (Rows(p["girls"]).All(r => Num(r["girlId"]) != k[1])) { Array("girls").Add(new JsonObject { ["girlId"] = k[1], ["level"] = 1, ["exp"] = 0, ["modelId"] = k[2], ["moodValue"] = 100, ["vigor"] = 100, ["flag"] = 1 }); log.Add("New girl: " + g.Girls.GetValueOrDefault((int)k[1])); }
        }
        int won = 0, back = 0;
        void Win(long id)
        {
            var row = Rows(p["levels"]).FirstOrDefault(r => Num(r["id"]) == id);
            if (row != null && Num(row["star"]) >> 3 > 0) return;
            if (row == null) Array("levels").Add(row = new JsonObject { ["id"] = id });
            row["star"] = 15; won++;
        }
        foreach (var x in Part(q, "stages"))
        {
            if (!long.TryParse(x.Name, out long id) || n.Stages.All(t => t.Id != id)) throw new Refusal("There is no stage " + x.Name);
            if (x.Value.GetBoolean()) Win(id);
            else { var row = Rows(p["levels"]).FirstOrDefault(r => Num(r["id"]) == id); if (row != null) { Array("levels").Remove(row); back++; } }
        }
        // A feature opens when its stage is clear in sequence: Normal clears everything before it, a higher difficulty clears Normal through its chapter and the stage itself.
        foreach (var e in List(q, "unlocks"))
        {
            long id = e.ValueKind == JsonValueKind.Number && e.TryGetInt64(out long n1) ? n1 : throw new Refusal("An unlock needs a stage number.");
            var stage = n.Stages.FirstOrDefault(t => t.Id == id);
            if (stage.Id == 0) throw new Refusal("There is no stage " + id);
            var normal = n.Stages.Where(t => t.Difficulty == 1).OrderBy(t => t.Chapter).ThenBy(t => t.Id).ToList();
            if (stage.Difficulty == 1) { foreach (var stg in normal) { Win(stg.Id); if (stg.Id == id) break; } }
            else { foreach (var stg in normal.Where(x => x.Chapter <= stage.Chapter)) Win(stg.Id); Win(id); }
        }
        if (won > 0) log.Add($"NEXT HORIZON: {won} stages won with three stars"); if (back > 0) log.Add($"NEXT HORIZON: {back} stages not won any more");
    }

    private void Change1(JsonNode s, JsonElement q, List<string> log)
    {
        var p = (JsonObject)s["player"]!; var n = names1 ??= new Names1(g); var items = (JsonArray)s["items"]!; var stages = (JsonObject)s["stages"]!;
        void Set(JsonObject o, string field, long to, string what) { if (Num(o[field]) == to && o[field] != null) return; log.Add($"{what}: {Num(o[field])} to {to}"); o[field] = to; }
        foreach (var (field, what, lo, hi) in new[] { ("level", "Level", 1L, 70L), ("gold", "Gold", 0, 999999999), ("diamonds", "Diamonds", 0, 999999999), ("stamina", "Stamina", 0, 9999), ("vipLevel", "VIP level", 0, (long)n.VipTop) })
            if (q.TryGetProperty(field, out var v)) { long to = Whole_(v, lo, hi, what); if (field == "level" && to != Num(p["level"])) p["exp"] = 0; Set(p, field, to, "FIRST HORIZON, " + what); }
        foreach (var x in Part(q, "girls"))
            Set((s["girls"] as JsonObject)?[x.Name] as JsonObject ?? throw new Refusal("The save has no girl " + x.Name), "level", Whole_(x.Value, 1, 100, n.Girl(x.Name) + ", affection"), n.Girl(x.Name) + ", affection");
        MoreFirst(s, n, q, log);
        foreach (var x in Part(q, "items"))
        {
            var row = Rows(items).FirstOrDefault(r => Num(r["guid"]).ToString() == x.Name) ?? throw new Refusal("The save has no item " + x.Name);
            string name = n.Item((string?)row["id"] ?? "");
            if (x.Value.TryGetProperty("count", out var c)) Set(row, "count", Whole_(c, 1, 99999, name), name);
            if (x.Value.TryGetProperty("level", out var l) && row["enhance"] != null) { long to = Whole_(l, 1, 70, name + ", level"); if (to != Num(row["enhance"])) { Set(row, "enhance", to, name + ", level"); row.Remove("enhanceExp"); } }
        }
        foreach (var e in List(q, "addItems"))
        {
            string key = e.Text("key"); long count = Whole_(e.GetProperty("count"), 1, 99999, "Number");
            if (!n.Items.TryGetValue(key, out var about)) throw new Refusal("There is no item " + key);
            bool wears = about.Kind != "item"; var row = wears ? null : Rows(items).FirstOrDefault(r => (string?)r["id"] == key);
            if (row != null) { Set(row, "count", Math.Min(99999, Num(row["count"]) + count), about.Name); continue; }
            long guid = Math.Max(Num(s["lastId"]), Rows(items).Select(i => Num(i["guid"])).DefaultIfEmpty(0).Max()) + 1; s["lastId"] = guid;
            items.Add(wears ? new JsonObject { ["guid"] = guid, ["id"] = key, ["count"] = 1, ["enhance"] = 1, ["stars"] = 1 } : new JsonObject { ["guid"] = guid, ["id"] = key, ["count"] = count });
            log.Add("FIRST HORIZON, new: " + about.Name);
        }
        int won = 0, back = 0;
        foreach (var x in Part(q, "stages"))
        {
            if (n.Stages.All(t => t.Id != x.Name)) throw new Refusal("There is no stage " + x.Name);
            bool is_ = Num(stages[x.Name]?["wins"]) > 0;
            if (x.Value.GetBoolean() && !is_) { stages[x.Name] = new JsonObject { ["stars"] = 7, ["wins"] = 1 }; won++; } else if (!x.Value.GetBoolean() && is_) { stages[x.Name] = new JsonObject(); back++; }
        }
        if (won > 0) log.Add($"FIRST HORIZON: {won} stages won with three stars"); if (back > 0) log.Add($"FIRST HORIZON: {back} stages not won any more");
    }

    // ---- names ----

    private static readonly int[] main2 = { 1, 2, 3, 7, 95, 10, 16, 11, 5, 6, 61 };
    /// <summary>Paid copies, counters of the cafe and numbers without a use: not for hands.</summary>
    private static readonly HashSet<int> hidden2 = new() { 4, 8, 9, 13, 17, 18, 22, 78 };
    private Names2? names2; private Names1? names1;

    public sealed class Names2
    {
        public static readonly int[] Caps = { 40, 50, 60, 70 };
        public readonly Dictionary<int, long> Exp; public readonly int GirlTop = 100, LinkTop = 50;
        public readonly Dictionary<string, (string Name, int Rarity, int[] Caps)> Cards = new();
        public readonly Dictionary<int, (string Name, long Most)> Money = new();
        public readonly List<(long Id, int Chapter, int Difficulty, string Name)> Stages = new();

        public readonly List<Costume> Outfits = new();
        public readonly List<(long Stage, string Name)> Requirements = new();
        public IEnumerable<object> Unlocks => Requirements.Select(x => new { stage = x.Stage, name = x.Name });

        public Names2(Game g)
        {
            Exp = g.Table("player/playerexp.txt").Where(r => r.Number("Level") > 0).GroupBy(r => r.Number("Level")).ToDictionary(r => r.Key, r => (long)r.First().Number("Exp"));
            var love = g.Table("girl/friendliness.txt");
            if (love.Count > 0) (GirlTop, LinkTop) = (love.Max(r => r.Number("Level")), love.Max(r => r.Number("LinkLevel")));
            var breaks = g.Table("item/charactercardbreak.txt").GroupBy(r => r.Number("Type")).ToDictionary(x => x.Key, x => new[] { (int)x.First().Number("MaxLevel0"), (int)x.First().Number("MaxLevel1"), (int)x.First().Number("MaxLevel2"), (int)x.First().Number("MaxLevel3") });
            foreach (var c in g.List("charactercard")) Cards[$"{c.GetProperty("Genre")}-{c.GetProperty("Detail")}-{c.GetProperty("Particular")}-{c.GetProperty("Level")}"] = (g.Text("item." + c.GetProperty("DescriptionIndex").GetString()) ?? "Card", c.GetProperty("Rarity").GetInt32(), c.TryGetProperty("BreakType", out var bt) && breaks.GetValueOrDefault(bt.GetInt32()) is { } caps ? caps : Caps);
            // Many currencies of events share one text. The item that brings a currency has the real name: it names the currency, or has the same picture.
            var (byNumber, byPicture) = (new Dictionary<int, string>(), new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase));
            var items = g.List("itemlist");
            ReadNextWardrobe(g, items, Outfits);
            foreach (var i in items)
                if (i.GetProperty("Genre").GetInt32() == 15 && g.Text("item." + i.GetProperty("DescriptionIndex").GetString()) is { Length: > 0 } t)
                {
                    if (i.GetProperty("ClassName").GetString() == "ItemNormalCoinAuto" && int.TryParse(i.GetProperty("ExtParam2").GetString(), out int number)) byNumber.TryAdd(number, t);
                    if (i.GetProperty("IconId").GetString() is { Length: > 0 } icon) byPicture.TryAdd(icon, t);
                }
            var rows = g.Table("player/moneydef.txt"); var seen = new HashSet<string>();
            foreach (var r in rows)
            {
                int id = r.Number("ID"); if (id <= 0 || hidden2.Contains(id)) continue;
                string? own = g.Text(r["Name"]); bool taken = !seen.Add(r["Name"]);
                string? name = byNumber.GetValueOrDefault(id) ?? (string.IsNullOrEmpty(own) || taken ? byPicture.GetValueOrDefault(r["Icon"]) : null) ?? own;
                if (!string.IsNullOrEmpty(name)) Money[id] = (name, r.Number("MaxValue") is > 0 and var most ? most : 999999999);
            }
            foreach (var r in g.Table("map/chapter.txt"))
            {
                int c = r.Number("Chapter"), i = r.Number("Index"), d = r.Number("Difficult"); if (c <= 0 || i <= 0 || d <= 0 || c > 100) continue;
                Stages.Add(((long)c << 16 | (long)i << 8 | (long)d, c, d, g.Text($"map.Level{c}_{i}.name") ?? g.Text(r["name"]) ?? $"{c}-{i}"));
            }
            foreach (var r in g.Table("guide/systemunlock.txt"))
            {
                long stage = ((long)r.Number("Chapter") << 16) | ((long)r.Number("Index") << 8) | (long)r.Number("Diff");
                string label = r["Key"].Replace("UI_Unlock", "");
                if (label != "" && Stages.Any(x => x.Id == stage))
                    Requirements.Add((stage, System.Text.RegularExpressions.Regex.Replace(label, "(?<=[a-z])(?=[A-Z0-9])", " ")));
            }
            Stages.Sort((a, b) => (a.Chapter, a.Difficulty, a.Id).CompareTo((b.Chapter, b.Difficulty, b.Id)));
        }
    }

    public sealed class Names1
    {
        private static readonly string[] girls = { "", "aojiao", "sanwu", "yujie", "bingjiao", "baozi", "wunv" };
        private readonly Dictionary<string, Dictionary<string, string>> texts = new();
        private readonly Game g;
        public readonly Dictionary<string, (string Name, string Kind)> Items = new();
        public readonly List<(string Id, int Chapter, int Difficulty, string Name)> Stages = new();

        public readonly List<Costume> Outfits = new();
        public readonly Dictionary<int, long> Exp;
        public readonly int VipTop;

        public Names1(Game g)
        {
            this.g = g;
            VipTop = g.FirstTable("vip/vip.txt").Select(r => r.Number("VIPLevel")).DefaultIfEmpty(16).Max() is var top && top > 0 ? (int)top : 16;
            Exp = g.FirstTable("player/playerexp.txt").Where(r => r.Number("Level") > 0).GroupBy(r => r.Number("Level")).ToDictionary(r => r.Key, r => (long)r.First().Number("Exp"));
            ReadFirstWardrobe(g, this);
            foreach (var (file, kind) in new[] { ("item/equip/equip_weapon.txt", "weapon"), ("item/equip/equip_body.txt", "clothes"), ("item/equip/equip_badge.txt", "badge"), ("item/itemlist.txt", "item") })
                foreach (var r in g.FirstTable(file))
                    if (r["Genre"] != "" && r["Level"] != "") { string key = $"{r["Genre"]}-{r["Detail"]}-{r["Particular"]}-{r["Level"]}"; if (Text("item", r["DescriptionIndex"]) is { Length: > 0 } t) Items.TryAdd(key, (t, kind)); }
            foreach (var r in g.FirstTable("chapter/chapter.txt"))
            {
                int c = r.Number("chapterId"), i = r.Number("index"), d = r.Number("difficult"); if (c <= 0 || d <= 0 || r["index"] == "") continue;
                Stages.Add(($"{c}-{i}-{d}", c, d, $"{c}-{i} " + (Text("chapterdesc", $"level{c}_{i}_{d}.name") ?? Text("chapterdesc", $"level{c}_{i}_1.name") ?? "")));
            }
        }

        public string? Text(string table, string key)
        {
            if (!texts.TryGetValue(table, out var t)) texts[table] = t = Story.FirstTable(g, table).GroupBy(r => r.Key).ToDictionary(r => r.Key, r => r.First().Text);
            return t.GetValueOrDefault(key);
        }
        public string Girl(string id) => int.TryParse(id, out int n) && n > 0 && n < girls.Length ? Text("npcinfo", girls[n]) ?? "Girl " + id : "Girl " + id;
        public string Item(string id) => Items.TryGetValue(id, out var i) ? i.Name : "Item " + id;
    }
}

/// <summary>"1-2-10" after "1-2-9".</summary>
public sealed class Numbers : IComparer<string>
{
    public static readonly Numbers Order = new();
    public int Compare(string? a, string? b)
    {
        var (x, y) = (a!.Split('-'), b!.Split('-'));
        for (int i = 0; i < Math.Min(x.Length, y.Length); i++) { int c = int.TryParse(x[i], out int m) && int.TryParse(y[i], out int n) ? m.CompareTo(n) : string.CompareOrdinal(x[i], y[i]); if (c != 0) return c; }
        return x.Length.CompareTo(y.Length);
    }
}
