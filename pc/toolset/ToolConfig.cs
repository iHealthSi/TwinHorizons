using System.Text.Json;

namespace ThToolset;

/// <summary>The tool list (toolset.json): one tab per tool. toolset.local.json next to it (not in git) adds tools
/// (one with the title of a listed tool replaces it, in its place) and may set the game folder.</summary>
public sealed class ToolConfig
{
    /// <summary>The game folder every tool gets as TH_GAME (the unpack tool's --out folder). Placeholders allowed.</summary>
    public string? Game { get; set; }
    /// <summary>The Python for {python} (a python.exe path); default: py -3, else python, 3.10 or newer.</summary>
    public string? Python { get; set; }
    /// <summary>Environment of every tool (a tool's own env wins). Placeholders allowed.</summary>
    public Dictionary<string, string>? Env { get; set; }
    public List<ToolDef> Tools { get; set; } = new();

    public static string LocalPath(string path) =>
        Path.Combine(Path.GetDirectoryName(path) ?? ".", Path.GetFileNameWithoutExtension(path) + ".local.json");

    public static ToolConfig Load(string path)
    {
        var config = Read(path);
        string local = LocalPath(path);
        if (File.Exists(local))
        {
            var more = Read(local);
            foreach (var t in more.Tools)
            {
                int i = config.Tools.FindIndex(x => string.Equals(x.Title, t.Title, StringComparison.OrdinalIgnoreCase));
                if (i >= 0) config.Tools[i] = t; else config.Tools.Add(t);
            }
            if (!string.IsNullOrWhiteSpace(more.Game)) config.Game = more.Game;
            if (!string.IsNullOrWhiteSpace(more.Python)) config.Python = more.Python;
            if (more.Env != null)
            {
                config.Env ??= new();
                foreach (var (k, v) in more.Env) config.Env[k] = v;
            }
        }
        return config;
    }

    static ToolConfig Read(string path)
    {
        var options = new JsonSerializerOptions
        {
            PropertyNameCaseInsensitive = true,
            ReadCommentHandling = JsonCommentHandling.Skip,
            AllowTrailingCommas = true,
        };
        var config = JsonSerializer.Deserialize<ToolConfig>(File.ReadAllText(path), options)
                     ?? throw new InvalidDataException("empty tool list");
        foreach (var t in config.Tools)
            if (string.IsNullOrWhiteSpace(t.Exe)) throw new InvalidDataException($"{Path.GetFileName(path)}: tool \"{t.Title}\": no exe");
        return config;
    }
}

public sealed class ToolDef
{
    public string Title { get; set; } = "";
    /// <summary>The tool's launcher or program. A .cmd or .bat runs through cmd.exe. {root}, {python}, {env:NAME} allowed.</summary>
    public string Exe { get; set; } = "";
    /// <summary>The command line after Exe, as one text. A console tool shows it in an editable box.</summary>
    public string Args { get; set; } = "";
    /// <summary>A tool with its own page: the tab shows this page once it answers.</summary>
    public string? Url { get; set; }
    public Dictionary<string, string>? Env { get; set; }
    public string? Note { get; set; }

    public bool IsWeb => !string.IsNullOrWhiteSpace(Url);
}

public static class Placeholders
{
    public static string Expand(string text, string root, string python)
    {
        var s = text.Replace("{root}", root).Replace("{python}", python);
        return System.Text.RegularExpressions.Regex.Replace(s, @"\{env:([A-Za-z0-9_]+)\}",
            m => Environment.GetEnvironmentVariable(m.Groups[1].Value) ?? "");
    }
}
