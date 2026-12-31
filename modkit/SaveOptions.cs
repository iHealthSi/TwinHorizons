using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace ModKit;

public sealed partial class Saves
{
    // The title asks once for both stories. Keep each story usable on its own too.
    private string Mode(Whole w)
    {
        if (w.Parts.TryGetValue(g.MainKey, out var next) && Player2(next)["progress"]?["mode"]?.ToString() is { Length: > 0 } mode) return mode;
        return w.Parts.GetValueOrDefault(g.ClassicKey)?["experience"]?.ToString() ?? "";
    }

    private void ChangeMode(Whole w, string mode, List<string> log)
    {
        int code = mode switch { "" => 0, "f2p" => 1, "monthly" => 2, "whale" => 3, _ => throw new Refusal("Choose a valid experience.") };
        if (mode == Mode(w)) return;
        if (w.Live && code == 0 && File.Exists(At("experience.json")))
            throw new Refusal("There is a pending title screen choice. Select an experience here or edit a save export instead.");
        string today = DateTime.UtcNow.AddHours(4).ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);
        if (w.Parts.TryGetValue(g.MainKey, out var next))
        {
            var p = Player2(next);
            if (p["progress"] is not JsonObject progress) p["progress"] = progress = new JsonObject();
            // Do not discard receipts or the paid-through date when a player switches away and back.
            if (code == 0) { progress.Remove("mode"); progress.Remove("since"); }
            else { progress["mode"] = mode; progress["since"] = today; }
            Tasks(p)[((42 << 16) | 900).ToString()] = (long)code;
        }
        if (w.Parts.TryGetValue(g.ClassicKey, out var first))
        {
            if (code == 0) { first.AsObject().Remove("experience"); first.AsObject().Remove("experienceSince"); }
            else { first["experience"] = mode; first["experienceSince"] = today; }
        }
        log.Add("Experience: " + (mode == "" ? "choose on next start" : mode));
    }

    private static JsonObject Tasks(JsonObject p)
    {
        if (p["taskValues"] == null) p["taskValues"] = new JsonObject();
        return p["taskValues"] as JsonObject ?? throw new Refusal("The task values are damaged.");
    }

    public sealed record Costume(string Key, int Girl, int Model, string Name, string Owner, string Task = "");

    // SaveFile.SuitTaskId, including guest characters and the special wardrobe slots.
    private static void ReadNextWardrobe(Game game, List<JsonElement> items, List<Costume> outfits)
    {
        foreach (var r in items)
        {
            if (r.GetProperty("Genre").GetInt32() != 19 || r.GetProperty("ClassName").GetString() != "SuitItem"
                || !int.TryParse(r.GetProperty("ExtParam1").GetString(), out int girl)
                || !int.TryParse(r.GetProperty("ExtParam2").GetString(), out int model)) continue;
            int offset = model switch
            {
                > 0 and < 2000 => model,
                >= 8001 and <= 8003 => model - 6200,
                >= 3000 when model % 100 <= 29 => model % 100 + model / 1000 * 30 + 1500,
                _ => 0
            };
            if (offset == 0 || girl < 1) continue;
            bool guest = girl is >= 201 and <= 204;
            int task = ((guest ? 91 : 4) << 16) | ((girl - (guest ? 201 : 1)) * 2000 + offset);
            string desc = r.GetProperty("DescriptionIndex").GetString() ?? "";
            string key = $"19-{r.GetProperty("Detail")}-{r.GetProperty("Particular")}-{r.GetProperty("Level")}";
            outfits.Add(new(key, girl, model, game.Text("ui." + desc) ?? game.Text("item." + desc) ?? desc,
                game.Girls.GetValueOrDefault(girl) ?? "Girl " + girl, task.ToString()));
        }
    }

    private static void ReadFirstWardrobe(Game game, Names1 names)
    {
        void Add(int girl, int model, string? title)
        {
            if (girl <= 0 || model <= 1 || names.Outfits.Any(x => x.Girl == girl && x.Model == model)) return;
            names.Outfits.Add(new($"{girl}-{model}", girl, model, string.IsNullOrEmpty(title) ? "Outfit " + model : title, names.Girl(girl.ToString())));
        }
        foreach (var row in game.FirstTable("item/itemlist.txt").Where(x => x["ClassName"] == "live2d_auto"))
            Add(row.Number("ExtParam1"), row.Number("ExtParam2"), names.Text("item", row["DescriptionIndex"]));
        foreach (var row in game.FirstTable("girl/girldressunlock.txt"))
            Add(row.Number("GirlId"), row.Number("DressId"), null);
    }

    private static bool Owns(JsonObject p, Costume x) =>
        Num(p["taskValues"]?[x.Task]) > 0 || Rows(p["inventory"]).Any(i => Num(i["genre"]) == 19 && Card(i) == x.Key);
    private static IEnumerable<object> NextOutfits(JsonObject p, Names2 n) =>
        n.Outfits.Select(x => new { x.Key, x.Name, x.Owner, owned = Owns(p, x) });
    private static IEnumerable<object> FirstOutfits(JsonNode s, Names1 n) =>
        n.Outfits.Where(x => s["girls"]?[x.Girl.ToString()] is JsonObject)
            .Select(x => new { x.Key, x.Name, x.Owner, owned = s["girls"]![x.Girl.ToString()]!["dresses"] is JsonArray a && a.Any(d => Num(d) == x.Model) });

    private static void Number(JsonObject row, string field, JsonElement value, long cap, string label, List<string> log)
    {
        long to = Whole_(value, 0, cap, label);
        if (Num(row[field]) == to && row[field] != null) return;
        log.Add($"{label}: {Num(row[field])} to {to}");
        row[field] = to;
    }

    private static void Exp(JsonObject p, JsonElement q, Dictionary<int, long> needs, int cap, List<string> log)
    {
        if (!q.TryGetProperty("exp", out var value)) return;
        int level = (int)Num(p["level"]);
        long max = level >= cap ? 0 : Math.Max(0, needs.GetValueOrDefault(level) - 1);
        // As in the old save manager: an EXP at or over the next level is held just below it, not refused.
        if (value.ValueKind != JsonValueKind.Number || !value.TryGetInt64(out long want)) throw new Refusal("EXP needs a whole number.");
        Number(p, "exp", JsonSerializer.SerializeToElement(Math.Clamp(want, 0, max)), max, "EXP", log);
    }

    private void MoreNext(JsonObject p, Names2 n, JsonElement q, List<string> log)
    {
        Exp(p, q, n.Exp, n.Exp.Keys.DefaultIfEmpty(1).Max(), log);
        if (q.TryGetProperty("proficiency", out var power)) Number(p, "fightPower", power, 100000000, "Proficiency", log);
        foreach (var x in Part(q, "moods"))
        {
            var row = Rows(p["girls"]).FirstOrDefault(r => Num(r["girlId"]).ToString() == x.Name) ?? throw new Refusal("The save has no girl " + x.Name);
            Number(row, "vigor", x.Value, 100, (g.Girls.GetValueOrDefault((int)Num(row["girlId"])) ?? x.Name) + ", mood", log);
        }
        foreach (var item in List(q, "addCostumes"))
        {
            var outfit = n.Outfits.FirstOrDefault(x => x.Key == item.GetString()) ?? throw new Refusal("Unknown outfit.");
            if (Owns(p, outfit)) continue;
            Tasks(p)[outfit.Task] = 1L;
            log.Add($"New outfit for {outfit.Owner}: {outfit.Name}");
        }
    }

    private static void MoreFirst(JsonNode s, Names1 n, JsonElement q, List<string> log)
    {
        Exp(s["player"]!.AsObject(), q, n.Exp, 70, log);
        foreach (var item in List(q, "addCostumes"))
        {
            var outfit = n.Outfits.FirstOrDefault(x => x.Key == item.GetString()) ?? throw new Refusal("Unknown outfit.");
            var girl = s["girls"]?[outfit.Girl.ToString()] as JsonObject ?? throw new Refusal("This save has no " + outfit.Owner);
            if (girl["dresses"] == null) girl["dresses"] = new JsonArray(1L);
            var dresses = girl["dresses"] as JsonArray ?? throw new Refusal("The wardrobe is damaged.");
            if (dresses.Any(d => Num(d) == outfit.Model)) continue;
            dresses.Add((long)outfit.Model);
            log.Add($"New outfit for {outfit.Owner}: {outfit.Name}");
        }
    }
}
