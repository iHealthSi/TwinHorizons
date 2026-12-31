using TwinHorizons.ToolData;
using System.Text.Json;
using System.Collections.Concurrent;

namespace ModKit;

public sealed partial class Story
{
    // Only return identifiers issued for files mentioned in the converted game tables.
    private readonly ConcurrentDictionary<string,string> media = new();
    private readonly Dictionary<string,string> clips = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string,string> sounds = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string,string> images = new(StringComparer.OrdinalIgnoreCase);
    private bool audioLoaded, classicLoaded;
    private string Converted => Path.Combine(g.Folder, "assets-converted");

    private string? Register(string root, string path, string ext)
    {
        if (!path.EndsWith(ext, StringComparison.OrdinalIgnoreCase) || path.Contains("..") || Path.IsPathRooted(path) || path.Contains(':')) return null;
        string file = Path.Combine(root, path);
        if (!File.Exists(file)) return null;
        string token = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(file)));
        media[token] = file;
        return token;
    }

    public Reply Media(string id)
    {
        if (!media.TryGetValue(id, out var file) || !File.Exists(file)) throw new Refusal("This scene file is unavailable. Open the scene again.");
        string type = Path.GetExtension(file).ToLowerInvariant() switch { ".ogg" => "audio/ogg", ".png" => "image/png", _ => throw new Refusal("Unsupported scene file.") };
        return new Reply(200, type, File.ReadAllBytes(file));
    }

    private void LoadClassic()
    {
        if (classicLoaded) return;
        var list = Path.Combine(g.First, "audio", "clips.json");
        if (File.Exists(list))
        {
            using var doc = JsonDocument.Parse(DataFile.Bytes(list));
            foreach (var clip in doc.RootElement.EnumerateObject())
                if (clip.Value.GetArrayLength() >= 2) clips[clip.Value[1].GetString()!] = clip.Value[0].GetString()!;
        }
        string index = Path.Combine(g.First, "ui", "index.json");
        if (File.Exists(index))
        {
            using var doc = JsonDocument.Parse(DataFile.Bytes(index));
            const string prefix = "assets/content/artwork/ui/images/";
            foreach (var item in doc.RootElement.GetProperty("paths").EnumerateObject())
                if (item.Name.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                    foreach (var entry in item.Value.EnumerateArray())
                        if (entry[2].GetString() == "Texture2D")
                            images[item.Name[prefix.Length..]] = entry[0].GetString()!.Replace("/", "__").Replace(".u", "") + "/" + entry[1] + ".png";
        }
        classicLoaded = true;
    }

    private string? ClassicSound(string cue)
    {
        if (cue.Length == 0) return null;
        var name = Path.GetFileNameWithoutExtension(cue.Replace('\\','/')).Replace("_sound", "", StringComparison.OrdinalIgnoreCase);
        return clips.TryGetValue(name, out string? file) ? Register(Path.Combine(g.First, "audio"), file, ".ogg") : null;
    }

    private void LoadAudio()
    {
        if (audioLoaded) return;
        string file = Path.Combine(Converted, "audio", "events.json");
        if (!File.Exists(file)) return;
        using var d = JsonDocument.Parse(DataFile.Bytes(file));
        var events = d.RootElement.GetProperty("events");
        foreach (var item in events.EnumerateObject())
            foreach (var action in item.Value.EnumerateArray())
                if (action.TryGetProperty("media", out var part) && part.ToString() != "0") { sounds[item.Name] = part + ".ogg"; break; }
        foreach (var table in new[] { "audio", "voice" })
        {
            string map = Path.Combine(Converted, "ui", "gen", table + ".json");
            if (!File.Exists(map)) continue;
            using var doc = JsonDocument.Parse(DataFile.Bytes(map));
            foreach (var (key, value) in doc.RootElement.GetProperty("keys").EnumerateArray().Zip(doc.RootElement.GetProperty("values").EnumerateArray()))
                if (sounds.TryGetValue(value.ToString(), out var path)) sounds[key.ToString()] = path;
        }
        audioLoaded = true;
    }

    private string? Sound(string key) => sounds.TryGetValue(key, out var path) ? Register(Path.Combine(Converted, "audio"), path, ".ogg") : null;

    private string? Picture(string name)
    {
        string folder = name.ToLowerInvariant().Replace('\\','/').Replace("/", "__").Replace(".", "_");
        if (folder.Contains(':')) return null;
        var dir = Path.Combine(Converted, "ui", "tex", folder);
        if (!Directory.Exists(dir)) return null;
        var file = Directory.EnumerateFiles(dir, "*.png").MaxBy(f => new FileInfo(f).Length);
        return file == null ? null : Register(dir, Path.GetFileName(file), ".png");
    }

    public sealed record Cue(string? Background, string? Music, string? Voice, string? Sound, string? Model, string? Motion, string? Step = null, string? Next = null);
}
