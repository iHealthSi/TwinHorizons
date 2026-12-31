// The mods of a game folder, as the pages list and change them. The form of a mod: ui/Prefabs/Mods.cs.
using System.Text.Json;
using TwinHorizons.ToolData;

namespace ModKit;

public static class ModEdit
{
    public static object List(Game g) => Mods.Read(g.Mods).Select(m => new { id = m.Id, name = m.Name, version = m.Version, author = m.Author, about = m.About, on = m.On, problem = m.Problem, files = m.Files.Count, texts = m.Next.Count + m.First.Count, refused = m.Refused }).ToList();

    public static Mods.Mod Find(Game g, string id) => Mods.Read(g.Mods).FirstOrDefault(m => m.Id == id && m.Problem == null) ?? throw new Refusal(id == "" ? "Choose a mod for your changes first, or make a new one." : "There is no such mod: " + id);

    /// <summary>A new mod, or other words about one ("id").</summary>
    public static object New(Game g, JsonElement q)
    {
        string name = q.Text("name").Trim(); string Word(string p) => q.TryGetProperty(p, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString()!.Trim() : "";
        if (name == "") throw new Refusal("The mod needs a name.");
        string id = Word("id"), at;
        if (id != "") at = Find(g, id).Folder;
        else
        {
            id = Mods.IdOf(name); at = Path.Combine(g.Mods, id);
            if (Directory.Exists(at)) throw new Refusal("There is a mod with this name already.");
            Directory.CreateDirectory(at);
        }
        Mods.Write(Path.Combine(at, "mod.json"), JsonSerializer.SerializeToUtf8Bytes(new { format = Mods.Format, name, version = Word("version") is { Length: > 0 } v ? v : "1.0", author = Word("author"), about = Word("about") }, Mods.Nice));
        return new { id };
    }

    /// <summary>The list as the page has it: order, and which are on.</summary>
    public static object Keep(Game g, JsonElement q)
    {
        var all = Mods.Read(g.Mods); var list = new List<Mods.Mod>();
        foreach (var e in q.GetProperty("mods").EnumerateArray())
            if (all.Find(m => m.Id == e.Text("id")) is { } m && !list.Contains(m)) { m.On = e.GetProperty("on").GetBoolean(); list.Add(m); }
        list.AddRange(all.Except(list));
        Mods.Keep(g.Mods, list);
        return List(g);
    }

    public static byte[] Zip(Game g, string id)
    {
        string file = Path.GetTempFileName();
        try { Mods.Pack(Find(g, id), file); return File.ReadAllBytes(file); } finally { File.Delete(file); }
    }

    public static object Install(Game g, byte[] zip, string name)
    {
        string at = Directory.CreateTempSubdirectory("th-mod-").FullName;
        try
        {
            string file = Path.Combine(at, Mods.IdOf(Path.GetFileNameWithoutExtension(name)) + ".zip");
            File.WriteAllBytes(file, zip);
            return new { id = Mods.Install(file, g.Mods).Id };
        }
        finally { Directory.Delete(at, true); }
    }

    /// <summary>One text of a mod; null takes it out. The story of a mod is a small file, so it is written whole each time.</summary>
    public static void Text(Game g, string id, bool first, string key, string? text)
    {
        var m = Find(g, id);
        var part = first ? m.First : m.Next;
        if (text == null) part.Remove(key); else part[key] = text;
        Mods.Write(Path.Combine(m.Folder, "text.json"), JsonSerializer.SerializeToUtf8Bytes(new { next = new SortedDictionary<string, string>(m.Next, StringComparer.Ordinal), first = new SortedDictionary<string, string>(m.First, StringComparer.Ordinal) }, Mods.Nice));
    }

    /// <summary>The place of a file in a mod.</summary>
    public static string Place(Mods.Mod m, string rel)
    {
        if (!Mods.Allowed(rel)) throw new Refusal("A mod may not hold this file: " + rel);
        return Path.Combine(m.Folder, "files", rel.Replace('/', Path.DirectorySeparatorChar));
    }
}
