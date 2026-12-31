// All texts of both stories in the order in which the game shows them, and changes to them, which go into a mod.
// NEXT HORIZON: the scene files (setting/../settinggen/cartoon) name the lines of lang.json. FIRST HORIZON: tables with one line for each text.
using System.Text.Json;
using System.Text.RegularExpressions;
using TwinHorizons.ToolData;

namespace ModKit;

public sealed partial class Story
{
    private const int Page = 400;
    private readonly Game g;
    private readonly string scenes;
    private readonly Dictionary<string, (string[] Names, List<string> Lines)> functions = new();
    private readonly HashSet<string> prefixes;
    /// <summary>The Chinese lines, when somebody has them: originals.json {"next":{key:text},"first":{"table/key":text}} in the game's folder or in its "source" folder.</summary>
    private readonly Dictionary<string, string> chinese = new(), chinese1 = new();

    public Story(Game g)
    {
        this.g = g;
        scenes = Path.Combine(g.Folder, "assets-converted", "game", "settinggen", "cartoon");
        prefixes = g.Texts.Keys.Where(k => k.Contains('.')).Select(k => k[..k.IndexOf('.')]).ToHashSet();
        string f = Path.Combine(scenes, "functions.txt");
        if (File.Exists(f)) Functions(DataFile.Text(f));
        string own = new[] { Path.Combine(g.Folder, "originals.json"), Path.Combine(g.Folder, "source", "originals.json") }.FirstOrDefault(File.Exists) ?? "";
        if (own == "") return;
        using var d = JsonDocument.Parse(File.ReadAllBytes(own));
        foreach (var (part, to) in new[] { ("next", chinese), ("first", chinese1) }) if (d.RootElement.TryGetProperty(part, out var o)) foreach (var p in o.EnumerateObject()) to[p.Name] = p.Value.GetString() ?? "";
    }

    // ---- the contents ----

    private object? contents;
    private List<Group>? contentList;
    public object Contents() => contents ??= new { groups = contentList ??= Next().Concat(Phone()).Concat(First()).ToList(), chinese = chinese.Count + chinese1.Count > 0 };

    private sealed record Group(string Story, string Part, string Title, List<Item> Scenes);
    private sealed record Item(string Id, string Name);

    private string SceneFile(string id) => Path.Combine(scenes, id.Replace('/', Path.DirectorySeparatorChar) + ".txt");
    private static string Clean(string id) => id.Trim().Replace('\\', '/').ToLowerInvariant() is var s && s.EndsWith(".txt") ? s[..^4] : s;

    private IEnumerable<Group> Next()
    {
        const string next = "NEXT HORIZON";
        if (!Directory.Exists(scenes)) yield break;
        var there = Directory.EnumerateFiles(scenes, "*.txt", SearchOption.AllDirectories).Select(f => Clean(Path.GetRelativePath(scenes, f))).ToHashSet();
        var used = new HashSet<string>(); var chapters = new SortedDictionary<int, List<(int At, Item Scene)>>();
        foreach (var r in g.Table("map/chapter.txt"))
        {
            int c = r.Number("Chapter"), i = r.Number("Index"); if (r.Number("Difficult") != 1 || c is <= 0 or >= 100 || r["StoryID"] == "") continue;
            var ids = r["StoryID"].Split(new[] { ';', ',', '|' }, StringSplitOptions.RemoveEmptyEntries).Select(Clean).ToList();
            var when = r["StoryType"] switch { "1" => new[] { "before" }, "2" => new[] { "after" }, "3" => new[] { "before", "after" }, _ => Array.Empty<string>() };
            for (int n = 0; n < ids.Count; n++)
                if (there.Contains(ids[n]) && used.Add(ids[n])) At(c).Add((i * 10 + n, new("n:" + ids[n], $"{g.Text($"map.Level{c}_{i}.name") ?? $"{c}-{i}"}{(n < when.Length ? ", " + when[n] : "")}")));
        }
        List<(int, Item)> At(int c) { if (!chapters.TryGetValue(c, out var l)) chapters[c] = l = new(); return l; }
        var events = new SortedDictionary<int, (string Name, List<(int At, Item Scene)> Scenes)>();
        foreach (var r in g.Table("guide/riki.txt"))
        {
            string id = Clean(r["Extension1"]); if (r["Type"] != "6" || !there.Contains(id) || !used.Add(id)) continue;
            if (id.StartsWith("main"))
            {
                var m = Regex.Match(r["Extension2"], @"(\d+),(\d+)");
                At(m.Success ? int.Parse(m.Groups[1].Value) : 0).Add((m.Success ? int.Parse(m.Groups[2].Value) * 10 + 5 : 0, new("n:" + id, (g.Text("ui." + r["Extension3"]) ?? id) + " (interlude)")));
            }
            else
            {
                int p = r.Number("P"); if (!events.TryGetValue(p, out var e)) events[p] = e = (g.Text(r["Extension2"]) ?? r["Extension2"], new());
                e.Scenes.Add((r.Number("L"), new("n:" + id, g.Text(r["Extension3"]) ?? id)));
            }
        }
        foreach (var (c, l) in chapters) yield return new(next, "Main story", g.Text("ui.chapter.normal." + c) ?? g.Text($"ui.chapter.normal.{c}1") ?? "Chapter " + c, l.OrderBy(x => x.At).Select(x => x.Scene).ToList());
        foreach (var (_, e) in events) yield return new(next, "Events", e.Name, e.Scenes.OrderBy(x => x.At).Select(x => x.Scene).ToList());
        foreach (var rest in there.Where(s => s.Contains('/') && !used.Contains(s)).GroupBy(s => s[..s.IndexOf('/')]).OrderBy(s => s.Key)) yield return new(next, "Other scenes", rest.Key, rest.Order().Select(s => new Item("n:" + s, s[(s.IndexOf('/') + 1)..])).ToList());
        // The lines over a stage fight: one scene for each stage, in the order of their keys.
        foreach (var t in g.Texts.Keys.Where(k => k.StartsWith("_StoryMsg.") || k.StartsWith("_GirlMsg.")).GroupBy(k => k.Split('.')[1]).OrderBy(t => t.Key, StringComparer.OrdinalIgnoreCase))
        {
            yield return new(next, "Stage talk", t.Key, t.GroupBy(k => k.Split('.')[0]).Select(x => new Item($"t:{x.Key}.{t.Key}@0", x.Key == "_StoryMsg" ? "Story lines" : "Girl lines")).ToList());
        }
        foreach (var t in g.Texts.Keys.Where(k => k.Contains('.') && !k.StartsWith("_StoryMsg.") && !k.StartsWith("_GirlMsg.")).GroupBy(k => k[..k.IndexOf('.')]).OrderBy(k => k.Key))
        {
            int all = t.Count(); yield return new(next, "All texts by their key", $"{t.Key} ({all})", Enumerable.Range(0, (all + Page - 1) / Page).Select(p => new Item($"t:{t.Key}@{p}", $"{p * Page + 1} to {Math.Min(all, (p + 1) * Page)}")).ToList());
        }
    }

    private IEnumerable<Group> First()
    {
        if (!g.HasFirst) yield break;
        foreach (string file in Directory.EnumerateFiles(g.FirstTexts, "*.txt", SearchOption.AllDirectories).Order())
        {
            string table = Path.GetRelativePath(g.FirstTexts, file).Replace('\\', '/')[..^4]; var rows = FirstTable(g, table);
            if (rows.Count == 0) continue;
            var parts = Cut(rows); bool talk = parts.Any(p => p.Titled);
            yield return new("FIRST HORIZON", talk ? "Stories and talk" : "Texts", talk && names.TryGetValue(table, out string? girl) ? girl : table, parts.Select((p, i) => new Item($"f:{table}@{i}", p.Titled ? rows[p.From].Text : $"{p.From + 1} to {p.To}")).ToList());
        }
    }
    private static readonly Dictionary<string, string> names = new() { ["aojiao"] = "Rococo", ["sanwu"] = "Cornelia", ["yujie"] = "Juno", ["bingjiao"] = "Moon", ["baozi"] = "Su Xiaozhen", ["wunv"] = "Yuki", ["fightingtalk"] = "Main story, in the stages", ["talk"] = "Main story", ["talkcoffee"] = "Cafe", ["talkcustom"] = "Special days", ["talkonlineevent"] = "Online events" };

    /// <summary>A line with "Title." begins a scene; a table without them goes in pages.</summary>
    private static List<(int From, int To, bool Titled)> Cut(List<(string Key, string Text)> rows)
    {
        var at = Enumerable.Range(0, rows.Count).Where(i => rows[i].Key.StartsWith("Title", StringComparison.Ordinal)).ToList(); var list = new List<(int, int, bool)>();
        if (at.Count == 0) { for (int i = 0; i < rows.Count; i += Page) list.Add((i, Math.Min(rows.Count, i + Page), false)); return list; }
        if (at[0] > 0) list.Add((0, at[0], false));
        for (int i = 0; i < at.Count; i++) list.Add((at[i], i + 1 < at.Count ? at[i + 1] : rows.Count, true));
        return list;
    }

    /// <summary>The texts of a table of FIRST HORIZON; the column that the game shows is named "Chinese".</summary>
    public static List<(string Key, string Text)> FirstTable(Game g, string table)
    {
        string file = DataFile.Real(Path.Combine(g.FirstTexts, table.Replace('/', Path.DirectorySeparatorChar) + ".txt")); var rows = new List<(string, string)>(); int column = -1;
        if (!File.Exists(file)) return rows;
        foreach (string line in DataFile.Text(file).Replace("\r", "").Split('\n'))
        {
            var c = line.Split('\t');
            if (column < 0) column = Array.FindIndex(c, x => x.Trim() == "Chinese");
            else if (c.Length > column && c[0].Trim() != "" && c[column] != "") rows.Add((c[0].Trim().TrimStart('\ufeff'), c[column]));
        }
        return rows;
    }

    // ---- a scene ----

    public sealed record Line(string Kind, string? Key, string? Who, string? Original, string? Text, string? Chinese, string? Note, Cue? Cue = null, string? Tag = null, string? Scene = null);

    public object Scene(string id, string mod)
    {
        var m = mod == "" ? null : ModEdit.Find(g, mod);
        if (id.Contains("..") || id.Contains('\\') || id.Length < 3 || id[2..].Contains(':') || id[2] == '/') throw new Refusal("There is no such scene.");
        var lines = Lines(id, m);
        var preview = Preview(id, lines, m);
        // The script view shows what a line does on the stage, not only its words. Preview follows the stage
        // instructions and can hold more occurrences of a key than the page: keep only as many cues as the
        // page has lines, so the nth cue lands on the nth line of the same key, not on a later page's.
        var want = lines.Where(l => l.Key != null).GroupBy(l => l.Key!).ToDictionary(x => x.Key, x => x.Count());
        var cues = new Dictionary<string, Queue<Cue?>>();
        foreach (var l in preview)
        {
            if (l.Cue == null || l.Key == null || !want.TryGetValue(l.Key, out int n)) continue;
            if (!cues.TryGetValue(l.Key, out var queue)) cues[l.Key] = queue = new Queue<Cue?>();
            if (queue.Count < n) queue.Enqueue(l.Cue);
        }
        var annotated = lines.Select(l =>
        {
            if (l.Key == null || !cues.TryGetValue(l.Key, out var queue) || queue.Count == 0) return l;
            var cue = queue.Dequeue(); if (cue == null) return l;
            var bits = new List<string>();
            if (cue.Background != null) bits.Add("picture");
            if (cue.Music != null) bits.Add("music");
            if (cue.Voice != null) bits.Add("voice");
            if (cue.Sound != null) bits.Add("sound");
            if (cue.Model != null) bits.Add(cue.Model + (cue.Motion != null ? " " + cue.Motion : ""));
            if (!string.IsNullOrEmpty(cue.Step)) bits.Add("part " + cue.Step);
            if (!string.IsNullOrEmpty(cue.Next)) bits.Add("next " + cue.Next);
            return bits.Count == 0 ? l : l with { Note = l.Note == null ? string.Join(" · ", bits) : l.Note + " · " + string.Join(" · ", bits) };
        }).ToList();
        return new { id, lines = annotated, preview };
    }

    private List<Line> Lines(string id, Mods.Mod? m)
    {
        if (id.Length < 3 || id[1] != ':') throw new Refusal("There is no such scene.");
        string what = id[2..];
        if (id[0] == 'p') { _ = Contents(); return phone.TryGetValue(id, out var chat) ? chat.Select(x => NextLine(x.Kind, x.Key.StartsWith("topicinfo.") ? x.Key[10..] : x.Key, x.Who, x.Note, m)).ToList() : throw new Refusal("Unknown conversation."); }
        if (id[0] == 'n')
        {
            if (what.Contains("..") || !File.Exists(SceneFile(what))) throw new Refusal("There is no such scene.");
            return Parse(DataFile.Text(SceneFile(what))).Select(s => s.Key == null ? new Line(s.Kind, null, null, null, null, null, s.Note) : NextLine(s.Kind, s.Key, s.Who, s.Note, m)).ToList();
        }
        int cut = what.LastIndexOf('@'); if (cut < 0 || !int.TryParse(what[(cut + 1)..], out int page) || page < 0) throw new Refusal("There is no such scene.");
        if (id[0] == 't') return g.Texts.Keys.Where(k => k.StartsWith(what[..cut] + ".", StringComparison.Ordinal)).Skip(page * Page).Take(Page).Select(k => NextLine("text", k, null, null, m)).ToList();
        if (what.Contains("..")) throw new Refusal("There is no such scene.");
        var rows = FirstTable(g, what[..cut]); var parts = Cut(rows); if (page >= parts.Count) throw new Refusal("There is no such scene.");
        return rows.Skip(parts[page].From).Take(parts[page].To - parts[page].From).Select(r => FirstLine(what[..cut], r.Key, r.Text, m)).ToList();
    }

    private Line NextLine(string kind, string key, string? who, string? note, Mods.Mod? m)
    {
        string? original = g.Text(key); string? changed = m?.Next.GetValueOrDefault(key);
        string tag = changed != null && changed != original ? "changed in the mod" : original == null ? "the game has no text" : "original";
        return new(kind, "next:" + key, Speaker(who), original, changed, chinese.GetValueOrDefault(key), note, Tag: tag);
    }
    private Line FirstLine(string table, string key, string text, Mods.Mod? m)
    {
        string? changed = m?.First.GetValueOrDefault($"{table}/{key}");
        return new(key.StartsWith("Title") ? "title" : "line", $"first:{table}/{key}", null, text, changed, chinese1.GetValueOrDefault($"{table}/{key}"), null, Tag: changed != null && changed != text ? "changed in the mod" : "original");
    }

    private string? Speaker(string? who)
    {
        if (who is null or "" or "-1") return null;
        if (who == "playername") return "Manager";
        if (int.TryParse(who, out int n)) return g.Girls.GetValueOrDefault(n) ?? g.Text($"ui.npcid.{n}.name") ?? who;
        return g.Text(who) ?? who;
    }

    private Dictionary<string, string>? sceneOf;

    /// <summary>Every text key to the first scene that shows it, so a search result can open where the line is played.</summary>
    private Dictionary<string, string> SceneOf()
    {
        if (sceneOf != null) return sceneOf;
        var map = new Dictionary<string, string>();
        _ = Contents();
        foreach (var group in contentList ?? new List<Group>())
            foreach (var scene in group.Scenes)
            {
                try { foreach (var line in Lines(scene.Id, null)) if (line.Key != null) map.TryAdd(line.Key, scene.Id); }
                catch (Refusal) { }
            }
        return sceneOf = map;
    }

    public object Search(string q, string mod)
    {
        q = q.Trim(); if (q.Length < 2) throw new Refusal("Write at least two letters.");
        var m = mod == "" ? null : ModEdit.Find(g, mod); var found = new List<Line>(); const int most = 300; bool Has(string? t) => t != null && t.Contains(q, StringComparison.OrdinalIgnoreCase);
        var where = SceneOf();
        foreach (var (k, t) in g.Texts) { if (found.Count >= most) break; if (Has(t) || Has(k) || Has(m?.Next.GetValueOrDefault(k)) || Has(chinese.GetValueOrDefault(k))) found.Add(NextLine("text", k, null, null, m) with { Scene = where.GetValueOrDefault("next:" + k) }); }
        if (g.HasFirst)
            foreach (string file in Directory.EnumerateFiles(g.FirstTexts, "*.txt", SearchOption.AllDirectories))
            {
                string table = Path.GetRelativePath(g.FirstTexts, file).Replace('\\', '/')[..^4];
                foreach (var (k, t) in FirstTable(g, table)) { if (found.Count >= most) break; if (Has(t) || Has(k) || Has(m?.First.GetValueOrDefault(table + "/" + k)) || Has(chinese1.GetValueOrDefault(table + "/" + k))) { var line = FirstLine(table, k, t, m); found.Add(line with { Scene = where.GetValueOrDefault(line.Key!) }); } }
            }
        return new { lines = found, more = found.Count >= most };
    }

    /// <summary>{"mod":"...","key":"next:..."|"first:...","text":"..." or null}. A text like the game's own is no change.</summary>
    public object Edit(JsonElement q)
    {
        string key = q.Text("key"); bool first = key.StartsWith("first:"); if (!first && !key.StartsWith("next:")) throw new Refusal("There is no such text.");
        key = key[(key.IndexOf(':') + 1)..]; string? text = q.TryGetProperty("text", out var t) && t.ValueKind == JsonValueKind.String ? t.GetString()!.Replace("\r", "") : null, original;
        if (first) { int cut = key.LastIndexOf('/'); original = cut < 0 || key.Contains("..") || key.Contains('\\') || key.Contains(':') || key.StartsWith('/') ? null : FirstTable(g, key[..cut]).Where(r => r.Key == key[(cut + 1)..]).Select(r => r.Text).FirstOrDefault(); } else original = g.Text(key);
        // A scene can name a text that the game does not have; a mod may write it.
        if (original == null && (first || !prefixes.Contains(key.Split('.')[0]))) throw new Refusal("There is no such text.");
        if (text == original) text = null;
        ModEdit.Text(g, q.Text("mod"), first, key, text);
        return new { text, warning = text == null ? null : Marks(original ?? "", text) };
    }

    /// <summary>Marks that the game fills in or reads: %s, {0}, colours, breaks. A line that loses one can show wrongly.</summary>
    public static string? Marks(string a, string b)
    {
        static List<string> Of(string s) => Mark().Matches(s).Select(m => m.Value).Order(StringComparer.Ordinal).ToList();
        var (x, y) = (Of(a), Of(b)); if (x.SequenceEqual(y)) return null;
        var gone = x.ToList(); foreach (string s in y) gone.Remove(s); var added = y.ToList(); foreach (string s in x) added.Remove(s);
        return string.Join("; ", new[] { gone.Count > 0 ? "missing: " + string.Join(" ", gone) : "", added.Count > 0 ? "new: " + string.Join(" ", added) : "" }.Where(s => s != ""));
    }
    [GeneratedRegex(@"%\d*\.?\d*[sdf]|\{\d+\}|</?(?:color|size|b|i|end)\b[^>]*>")] private static partial Regex Mark();

    // ---- the language of the scenes ----

    private static string Plain(string line) { int i = line.IndexOf("--", StringComparison.Ordinal); return (i >= 0 ? line[..i] : line).Trim(); }

    private void Functions(string text)
    {
        List<string>? now = null;
        foreach (string raw in text.Replace("\r", "").Split('\n'))
        {
            var m = Regex.Match(raw, @"^\s*function\s+(\w+)\s*\(([^)]*)\)");
            if (m.Success) { functions[m.Groups[1].Value] = (Regex.Split(m.Groups[2].Value.Trim(), @"[,\s]+").Where(p => p != "").ToArray(), now = new()); continue; }
            string line = Plain(raw);
            if (line == "end") now = null; else if (now != null && line != "") now.Add(line);
        }
    }

    /// <summary>A line with its calls replaced by what they do.</summary>
    private IEnumerable<string> Expand(string line, int depth = 0)
    {
        var m = Regex.Match(line, @"^call\s+(\w+)\s*(.*)$");
        if (!m.Success || depth > 6 || !functions.TryGetValue(m.Groups[1].Value, out var f)) { yield return line; yield break; }
        string a = m.Groups[2].Value.Trim(); if (a.StartsWith('(') && a.EndsWith(')')) a = a[1..^1];
        var given = Regex.Split(a, @"[,\s]+").Where(x => x != "").ToArray(); var table = f.Names.Zip(given).GroupBy(x => x.First).ToDictionary(x => x.Key, x => x.Last().Second);
        foreach (string body in f.Lines)
            foreach (string s in Expand(table.Count == 0 ? body : Regex.Replace(body, @"(?<![\w.])\w+(?![\w.])", w => table.GetValueOrDefault(w.Value) ?? w.Value), depth + 1)) yield return s;
    }

    private IEnumerable<(string Kind, string? Key, string? Who, string? Note)> Parse(string text)
    {
        string who = "-1"; var waiting = new List<(string Key, string To)>();
        foreach (string raw in text.Replace("\r", "").Split('\n'))
        {
            string line = Plain(raw); if (line == "") continue;
            foreach (string step in Expand(line))
            {
                var w = step.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries); string b = w.Length > 1 ? w[1] : "";
                switch (w[0])
                {
                    case "section": yield return ("part", null, null, "Part " + b); break;
                    case "set" when b == "speaker" && w.Length > 2: who = w[2]; break;
                    case "play" when b == "onebyone" && w.Length > 3: yield return ("line", w[3], who, null); break;
                    case "play" when b.StartsWith("textfade") && w.Length > 3: yield return ("text", w[3], null, null); break;
                    case "set" when b == "title" && w.Length > 2: yield return ("title", w[2], null, null); break;
                    case "if" when b == "choice" && w.Length > 3: waiting.Add((w[2], w[^1])); break;
                    case "wait" when b == "choice": foreach (var c in waiting) yield return ("choice", c.Key, null, "goes to part " + c.To); waiting.Clear(); break;
                    case "play" when b is "live2dvoice" or "voice": case "set" when b == "history": break;
                    case "load" when b == "rawimage" && w.Length > 2: yield return ("note", null, null, "Picture " + w[2]); break;
                    case "load" when b == "live2d" && w.Length > 3: yield return ("note", null, null, $"{Speaker(w[2])} appears"); break;
                    case "play" when b == "movie" && w.Length > 2: yield return ("note", null, null, "Film " + w[2]); break;
                    case "goto" when b == "section" && w.Length > 2: yield return ("note", null, null, "Goes to part " + w[2]); break;
                    default: foreach (string t in w.Skip(1)) if (t.Contains('.') && g.Texts.ContainsKey(t)) yield return ("text", t, null, null); break;
                }
            }
        }
        foreach (var c in waiting) yield return ("choice", c.Key, null, "goes to part " + c.To);
    }
}
