// The folder of a game: where its data, its saves and its mods are, and the names in it.
using System.Text;
using System.Text.Json;
using TwinHorizons.ToolData;

namespace ModKit;

public sealed class Game
{
    /// <summary>The folder with assets-converted; the files of FIRST HORIZON; where the player's own things are.</summary>
    public required string Folder, First, Home;
    public string ClassicKey => Path.GetFileName(First);
    public string MainKey => ClassicKey[..^1] + "2";
    public string SavesFolder => Path.Combine(Home, "saves");
    public string Mods => Path.Combine(Home, "mods");
    public string Settings => Path.Combine(Folder, "assets-converted", "game", "setting");
    public string Models => Path.Combine(Folder, "assets-converted", "l2d");
    public string FirstTexts => Path.Combine(First, "setting", "language");
    public bool HasFirst => Directory.Exists(FirstTexts);
    public string Version = "";
    public Dictionary<string, string> Texts = new();

    public static Game Open(string folder)
    {
        folder = folder.Trim().Trim('"');
        if (folder == "" || !Path.IsPathRooted(folder)) throw new Refusal("Write the whole path of the game's folder.");
        if (File.Exists(folder)) folder = Path.GetDirectoryName(folder)!;
        if (!Directory.Exists(folder)) throw new Refusal("There is no such folder: " + folder);
        // The folder of the program, of its data, one beside or above it.
        for (var d = new DirectoryInfo(folder); d != null; d = d.Parent)
            foreach (string part in new[] { "", "data", "assets", "Twin Horizons/assets" })
            {
                string at = Path.GetFullPath(Path.Combine(d.FullName, part));
                if (!File.Exists(Path.Combine(at, "assets-converted", "game", "lang.json"))) continue;
                // The installed folder name also identifies its section in save exports and mods.
                string? first = Directory.EnumerateDirectories(at)
                    .FirstOrDefault(p => Path.GetFileName(p).EndsWith('1') &&
                        Directory.Exists(Path.Combine(p, "setting", "language")));
                if (first == null) throw new Refusal("Choose a complete v0.2.2 Windows installation.");
                var g = new Game { Folder = at, First = first, Home = Path.GetFileName(at) == "assets" ? Path.GetDirectoryName(at)! : at };
                g.Texts = JsonSerializer.Deserialize<Dictionary<string, string>>(DataFile.Bytes(Path.Combine(at, "assets-converted", "game", "lang.json")))!;
                foreach (string v in new[] { Path.Combine(at, "..", "bin", "version.txt"), Path.Combine(at, "version.txt") }) if (File.Exists(v)) g.Version = File.ReadAllText(v).Trim();
                return g;
            }
        throw new Refusal("The game was not found in " + folder + ". Choose the folder with the unpacked game.");
    }

    public string? Text(string key) => Texts.GetValueOrDefault(key);

    /// <summary>A table of NEXT HORIZON: its third line has the names of the columns.</summary>
    public List<Row> Table(string name) => Read(Path.Combine(Settings, name.Replace('/', Path.DirectorySeparatorChar)));
    public List<Row> FirstTable(string name) => Read(Path.Combine(First, "setting", name.Replace('/', Path.DirectorySeparatorChar)));

    private static List<Row> Read(string file)
    {
        var rows = new List<Row>();
        file = DataFile.Real(file);
        if (!File.Exists(file)) return rows;
        var lines = DataFile.Text(file).Replace("\r", "").Split('\n');
        if (lines.Length < 3) return rows;
        var names = new Dictionary<string, int>();
        var head = lines[2].Split('\t');
        for (int i = 0; i < head.Length; i++) if (head[i].Trim() is { Length: > 0 } n) names.TryAdd(n, i);
        foreach (string l in lines.Skip(3)) if (l.Trim() != "") rows.Add(new Row(names, l.Split('\t')));
        return rows;
    }

    /// <summary>The rows of a table that the engine kept as an object (ui/gen).</summary>
    public List<JsonElement> List(string name)
    {
        string file = Path.Combine(Folder, "assets-converted", "ui", "gen", name + ".json");
        if (!File.Exists(file)) return new();
        using var d = JsonDocument.Parse(DataFile.Bytes(file));
        return d.RootElement.TryGetProperty("list", out var l) ? l.EnumerateArray().Select(x => x.Clone()).ToList() : new();
    }

    private Dictionary<int, string>? girls;
    public Dictionary<int, string> Girls => girls ??= Table("girl/girlinfo.txt").Select(r => (Id: r.Number("GirlId"), Name: Text($"_GirlInfo.{r.Number("GirlId")}.NickName"))).Where(g => g.Id > 0 && !string.IsNullOrEmpty(g.Name)).GroupBy(g => g.Id).ToDictionary(g => g.Key, g => g.First().Name!);
}

public readonly record struct Row(Dictionary<string, int> Names, string[] Cells)
{
    public string this[string name] => Names.TryGetValue(name, out int i) && i < Cells.Length ? Cells[i].Trim() : "";
    public int Number(string name) => int.TryParse(this[name], out int n) ? n : 0;
}
