using TwinHorizons.ToolData;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace ModKit;

public sealed partial class Story
{
    private readonly Dictionary<string, string?> classicFor = new();
    private Models? classicModels;

    /// <summary>The FIRST HORIZON model of a speaker: the catalogue entry of the same girl (the NEXT table names her the same way).</summary>
    private string? ClassicFor(string? speaker)
    {
        if (speaker == null) return null;
        if (classicFor.TryGetValue(speaker, out string? cached)) return cached;
        string? found = null;
        try
        {
            var list = JsonSerializer.SerializeToElement((classicModels ??= new Models(g)).ClassicList());
            // The catalogue folders are the talk tables' npc keys (aojiao, sanwu, ...); the default dress is outfit "1".
            string? npcKey = names.FirstOrDefault(kv => kv.Value == speaker).Key;
            foreach (var item in list.EnumerateArray())
            {
                if (item.GetProperty("Kind").GetString() != "classic") continue;
                string id = item.GetProperty("Id").GetString()!;
                string folder = id.Split('/').ElementAtOrDefault(1) ?? "";
                var m = Regex.Match(folder, @"^girl(\d+)");
                // Unmapped speakers keep their npc key as their name, so the folder matches the speaker directly.
                bool sameGirl = npcKey != null ? folder == npcKey : folder == speaker || m.Success && g.Girls.GetValueOrDefault(int.Parse(m.Groups[1].Value)) == speaker;
                if (sameGirl && (npcKey == null || id.EndsWith("/1"))) { found = "first:" + id; break; }
                if (sameGirl) found ??= "first:" + id;
            }
        }
        catch (Exception e) when (e is Refusal or IOException or InvalidOperationException or System.Text.Json.JsonException) { }
        return classicFor[speaker] = found;
    }

    // The script view keeps language-table order. Preview follows the stage instructions.
    private List<Line> Preview(string id, List<Line> lines, Mods.Mod? mod)
    {
        if (id.StartsWith("n:")) return NextPreview(id[2..], lines);
        if (id.StartsWith("p:") && phone.TryGetValue(id, out var chat))
        {
            var phoneResult = new List<Line>();
            for (int i = 0; i < lines.Count && i < chat.Count; i++)
            {
                var e = chat[i];
                string? phoneBg = null;
                if (e.Pic && e.Note?.StartsWith("pic:") == true) phoneBg = Picture(e.Note[4..]);
                else if (e.Pic) phoneBg = Picture(g.Text(e.Key) ?? "");
                if (e.Step != null || e.Next != null || phoneBg != null)
                    phoneResult.Add(lines[i] with { Cue = new(phoneBg, null, null, null, null, null, e.Step, e.Next) });
                else phoneResult.Add(lines[i]);
            }
            return phoneResult;
        }
        if (!id.StartsWith("f:") || lines.FirstOrDefault()?.Kind != "title") return lines;
        string table = id[2..id.LastIndexOf('@')];
        string file = table switch { "talk" => "level", "talkcustom" => "custom", "talkcoffee" => "coffee", "talkonlineevent" => "onlineevent", "fightingtalk" => "fighting", _ => table };
        var path = Path.Combine(g.First, "setting", "npc", "talk", "talk_" + file + ".txt");
        if (!File.Exists(path)) return lines;
        var script = DataFile.Text(path).Replace("\r", "").Split('\n');
        var header = script[0].TrimStart('\ufeff').Split('\t');
        var texts = FirstTable(g, table).GroupBy(x => x.Key).ToDictionary(x => x.Key, x => x.First().Text);
        var talk = lines[0].Key!.Split('/')[^1].Replace("Title.", "");
        var result = new List<Line> { lines[0] };
        string? background = null, music = null;
        bool here = false;
        LoadClassic();
        foreach (var raw in script.Skip(2))
        {
            var fields = raw.Split('\t');
            string At(string name) => Array.IndexOf(header, name) is var j && j >= 0 && j < fields.Length ? fields[j].Trim() : "";
            if (At("TalkId") != "") here = At("TalkId") == talk;
            if (!here) continue;
            string key = At("MessageId"), picture = At("BgImg"), song = At("MusicId");
            if (picture != "") background = images.TryGetValue(picture, out var image) ? Register(Path.Combine(g.First, "ui", "tex"), image, ".png") : null;
            if (song != "") music = ClassicSound(song);
            if (!texts.TryGetValue(key, out var text)) continue;
            string who = At("TalkNpcName");
            string? speaker = who switch { "player" => "Manager", "" or "pangbai" => null, _ => names.GetValueOrDefault(who) ?? who };
            result.Add(FirstLine(table, key, text, mod) with { Who = speaker, Cue = new(background, music, ClassicSound(At("TalkMusic")), ClassicSound(At("SoundId")), ClassicFor(speaker), null, At("StepId"), At("IsEnd") == "1" ? "end" : At("NextStepId")) });
            for (int i = 1; i <= 4; i++)
            {
                var pieces = At("Choice" + i).Split(':', 2);
                if (pieces.Length == 2 && texts.TryGetValue(pieces[1], out var label))
                    result.Add(FirstLine(table, pieces[1], label, mod) with { Kind = "choice", Note = "goes to part " + pieces[0] });
            }
        }
        return result.Count > 1 ? result : lines;
    }

    private List<Line> NextPreview(string id, List<Line> lines)
    {
        LoadAudio();
        var result = lines.ToList();
        string? background = null, music = null, voice = null, sound = null, active = null;
        var actors = new Dictionary<string, (int Girl, string Name)>();
        var motion = new Dictionary<string, string>();
        var visible = new HashSet<string>();
        var backgrounds = new Dictionary<string,string>();
        int index = 0;
        foreach (string raw in DataFile.Text(SceneFile(id)).Replace("\r", "").Split('\n'))
        foreach (string step in Expand(Plain(raw)))
        {
            var w = step.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
            if (w.Length < 2) continue;
            string arg = w.ElementAtOrDefault(2) ?? "", value = w.ElementAtOrDefault(3) ?? "";
            int pos = Array.IndexOf(w, "as");
            string alias = pos >= 0 && pos + 1 < w.Length ? w[pos+1] : arg;
            switch (w[0] + " " + w[1])
            {
                case "load rawimage":
                    if (Picture(arg) is string picture)
                    {
                        backgrounds[alias] = picture;
                        if (background == null || w.Contains("fullscreen")) background = picture;
                    }
                    break;
                case "load live2d" when int.TryParse(arg, out int girl) && int.TryParse(value, out int outfit):
                    actors[alias] = (girl, $"girl{girl:00}_l2d{outfit:00}"); visible.Add(alias); active = alias; break;
                case "set hide": case "unload live2d": foreach (var a in w.Skip(2)) visible.Remove(a); break;
                case "set show": foreach (var a in w.Skip(2)) { if (actors.ContainsKey(a)) visible.Add(a); if (backgrounds.TryGetValue(a, out var bg)) background = bg; } break;
                case "play fade": case "set fade":
                    if (value is "0" or "0.0") visible.Remove(arg);
                    else if (actors.ContainsKey(arg)) { visible.Add(arg); active = arg; }
                    else if (backgrounds.TryGetValue(arg, out var b)) background = b;
                    break;
                case "play motion": case "play sequence": case "set stand": motion[arg] = value; active = arg; break;
                case "play music": music = Sound(arg); break;
                case "stop music": case "set musicstop": music = null; break;
                case "play sound": case "play soundinworld": sound = Sound(arg); break;
                case "play live2dvoice": voice = Sound(value); break;
                case "play voice": voice = Sound(arg); break;
                case "set title": case "play onebyone": case string _ when w[0] == "play" && w[1].StartsWith("textfade"):
                    string key = w[0] == "set" ? arg : value;
                    int offset = result.FindIndex(index, line => line.Key == "next:" + key);
                    if (offset < 0) break;
                    index = offset + 1;
                    var actor = visible.LastOrDefault(a => Speaker(actors[a].Girl.ToString()) == result[offset].Who)
                        ?? (active != null && visible.Contains(active) ? active : visible.LastOrDefault());
                    result[offset] = result[offset] with { Cue = new(background, music, voice, sound, actor == null ? null : actors[actor].Name, actor == null ? null : motion.GetValueOrDefault(actor)) };
                    voice = sound = null;
                    break;
            }
        }
        return result;
    }
}
