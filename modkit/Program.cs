// Twin Horizons tools: saves, story, Live2D models and mods.
//   TwinHorizonsTools [--game FOLDER] [--port N] [--no-open] [--settings FILE] [--home FOLDER]
//   --home: another folder for saves/ and mods/ than the game's own, for trials
using System.Diagnostics;
using System.Text.Json;

namespace ModKit;

public static class Program
{
    public static int Main(string[] args)
    {
        var o = new Dictionary<string, string>();
        for (int i = 0; i < args.Length; i++)
            if (args[i].StartsWith("--")) o[args[i][2..]] = i + 1 < args.Length && !args[i + 1].StartsWith("--") ? args[++i] : "";
            else { Console.Error.WriteLine("Unknown option: " + args[i]); return 2; }
        int port = o.TryGetValue("port", out var p) ? int.TryParse(p, out int n) && n is >= 0 and < 65536 ? n : -1 : 8790;
        if (port < 0) { Console.Error.WriteLine("--port needs a number"); return 2; }
        var app = new App(o.GetValueOrDefault("settings") ?? App.SettingsPlace(), o.GetValueOrDefault("game"), o.GetValueOrDefault("home"));
        Server server;
        try { server = new Server(port, app.Answer); }
        catch (System.Net.Sockets.SocketException) when (!o.ContainsKey("port")) { server = new Server(0, app.Answer); }
        catch (System.Net.Sockets.SocketException e) { Console.Error.WriteLine($"Port {port} is taken: {e.Message}"); return 1; }
        Console.WriteLine("Twin Horizons tools: " + server.Address);
        Console.WriteLine("Close this window to stop.");
        if (!o.ContainsKey("no-open"))
            try { Process.Start(new ProcessStartInfo(server.Address) { UseShellExecute = true }); }
            catch (Exception) { Console.WriteLine("Open the address above in your browser."); }
        server.Run();
        return 0;
    }
}




/// <summary>What the pages ask. It knows no window and no system.</summary>
public sealed class App
{
    private readonly string settings;
    private readonly object one = new();
    private Game? game; private Saves? saves; private Story? story; private Models? models;
    private string trouble = "";

    private readonly string? home;

    public App(string settings, string? folder, string? home = null)
    {
        (this.settings, this.home) = (settings, home);
        folder ??= Kept() ?? AppContext.BaseDirectory;
        try { Use(folder); } catch (Refusal e) { trouble = Kept() == null ? "" : e.Message; }
    }

    /// <summary>Beside the program; where that cannot be written, in the person's own folder.</summary>
    public static string SettingsPlace()
    {
        string beside = Path.Combine(AppContext.BaseDirectory, "tools-settings.json");
        if (File.Exists(beside)) return beside;
        try { File.WriteAllText(beside, "{}"); return beside; }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "TwinHorizonsTools", "tools-settings.json"); }
    }

    private string? Kept()
    {
        try { using var d = JsonDocument.Parse(File.ReadAllBytes(settings)); return d.RootElement.TryGetProperty("game", out var g) ? g.GetString() : null; }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException or InvalidOperationException) { return null; }
    }

    private void Use(string folder)
    {
        var g = Game.Open(folder); if (home != null) g.Home = Path.GetFullPath(home); TwinHorizons.ToolData.Mods.UseClassicRoot(g.ClassicKey);
        (game, saves, story, models, trouble) = (g, new Saves(g), new Story(g), new Models(g), "");
    }

    private T Need<T>(T? part) where T : class => part ?? throw new Refusal("Choose the folder of the game first.");

    public Reply Answer(Request q)
    {
        if (!q.Path.StartsWith("/api/")) return q.Method == "GET" ? Page(q.Path) : Reply.Of(405, "no");
        // One question after the other: two of them never change a mod or a save at the same time.
        lock (one)
            try { return Api(q); }
            catch (Refusal e) { return Reply.Of(400, new { error = e.Message }); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidDataException) { return Reply.Of(400, new { error = e.Message }); }
            catch (JsonException) { return Reply.Of(400, new { error = "A file or the question is damaged (no valid JSON)." }); }
    }

    private static Reply Page(string path)
    {
        string name = path == "/" ? "index.html" : path.TrimStart('/');
        using var s = typeof(App).Assembly.GetManifestResourceStream("web/" + name);
        if (s == null) return Reply.Of(404, "not found");
        var m = new MemoryStream(); s.CopyTo(m);
        return new Reply(200, Path.GetExtension(name) switch { ".html" => "text/html; charset=utf-8", ".js" => "text/javascript; charset=utf-8", ".css" => "text/css; charset=utf-8", _ => "application/octet-stream" }, m.ToArray());
    }

    private readonly LoopExport loop = new();
    private Reply Api(Request q)
    {
        bool post = q.Method == "POST";
        string Ask(string name) => q.Query.GetValueOrDefault(name) ?? "";
        switch (q.Path)
        {
            case "/api/loop/start" or "/api/loop/frame" or "/api/loop/finish" or "/api/loop/cancel" when post: return loop.Handle(q);
            case "/api/story/media" when !post: return Need(story).Media(Ask("id"));
            case "/api/classic" when !post: return Reply.Of(200, Need(models).ClassicList());
            case "/api/classic/file" when !post: return Need(models).ClassicFile(Ask("id"), Ask("file"));
            case "/api/models/archive" when !post: return Need(models).Archive(Ask("name"), Ask("mod"));
            case "/api/state": return Reply.Of(200, new { game = game?.Folder, version = game?.Version, first = game?.HasFirst, mods = game?.Mods, trouble });
            case "/api/game" when post: Use(q.Json.Text("folder")); Keep(game!.Folder); return Reply.Of(200, new { game = game.Folder });
            case "/api/mods": return Reply.Of(200, ModEdit.List(Need(game)));
            case "/api/mods/new" when post: return Reply.Of(200, ModEdit.New(Need(game), q.Json));
            case "/api/mods/keep" when post: return Reply.Of(200, ModEdit.Keep(Need(game), q.Json));
            case "/api/mods/zip": return Reply.File(ModEdit.Zip(Need(game), Ask("mod")), Ask("mod") + ".zip", "application/zip");
            case "/api/mods/install" when post: return Reply.Of(200, ModEdit.Install(Need(game), q.Body, Ask("name")));
            case "/api/saves": return Reply.Of(200, Need(saves).List());
            case "/api/saves/open": return Reply.Of(200, Need(saves).Open(Ask("id")));
            case "/api/saves/load" when post: return Reply.Of(200, Need(saves).Load(q.Body, Ask("name")));
            case "/api/saves/edit" when post: return Reply.Of(200, Need(saves).Edit(q.Json));
            case "/api/saves/restore" when post: return Reply.Of(200, Need(saves).Restore(q.Json.Text("id")));
            case "/api/saves/export": return Reply.File(Need(saves).Export(Ask("id")), "TwinHorizons-save.json", "application/json");
            case "/api/story": return Reply.Of(200, Need(story).Contents());
            case "/api/story/scene": return Reply.Of(200, Need(story).Scene(Ask("id"), Ask("mod")));
            case "/api/story/search": return Reply.Of(200, Need(story).Search(Ask("q"), Ask("mod")));
            case "/api/story/edit" when post: return Reply.Of(200, Need(story).Edit(q.Json));
            case "/api/models": return Reply.Of(200, Need(models).List());
            case "/api/models/open": return Reply.Of(200, Need(models).Open(Ask("name"), Ask("mod")));
            case "/api/models/frames": return new Reply(200, "application/octet-stream", Need(models).Frames(Ask("name"), Ask("mod"), Ask("motion"), int.TryParse(Ask("fps"), out int fps) ? fps : 30, q.Query));
            case "/api/models/texture" when !post: return Need(models).Texture(Ask("name"), Ask("mod"), Ask("file"));
            case "/api/models/texture": return Reply.Of(200, Need(models).Replace(Ask("name"), Ask("mod"), Ask("file"), q.Body));
            case "/api/models/import" when post: return Reply.Of(200, Need(models).Import(Ask("name"), Ask("mod"), q.Body));
            case "/api/models/remove" when post: return Reply.Of(200, Need(models).Remove(q.Json.Text("name"), q.Json.Text("mod")));
            case "/api/models/patch" when post: return Reply.Of(200, Ask("patch") == "clips" ? Need(models).PatchClips(Ask("name"), Ask("mod")) : throw new Refusal("There is no such patch."));
            default: return Reply.Of(404, new { error = "There is no such page." });
        }
    }

    private void Keep(string folder)
    {
        try { TwinHorizons.ToolData.SafeFile.Write(settings, JsonSerializer.Serialize(new { game = folder })); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { Console.Error.WriteLine("settings not kept: " + e.Message); }
    }
}
