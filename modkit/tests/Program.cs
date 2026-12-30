using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using ModKit;

void Assert(bool condition, string message)
{
    if (!condition) throw new InvalidOperationException(message);
}

string ReadResource(Assembly assembly, string name)
{
    using var stream = assembly.GetManifestResourceStream(name)
        ?? throw new InvalidOperationException($"Missing embedded resource: {name}");
    Assert(stream.Length > 0, $"Empty embedded resource: {name}");
    using var reader = new StreamReader(stream, Encoding.UTF8);
    return reader.ReadToEnd();
}

var library = typeof(Server).Assembly;
var expected = new[]
{
    "web/app.js", "web/classic-model.js", "web/classic.js", "web/export.js",
    "web/index.html", "web/models.js", "web/particles.js", "web/patches.js",
    "web/poyi.js", "web/saves.js", "web/screen.js", "web/spine-model.js",
    "web/spine.js", "web/story.css", "web/story.js", "web/style.css",
    "web/viewer.js",
};
var actual = library.GetManifestResourceNames().OrderBy(n => n, StringComparer.Ordinal).ToArray();
Assert(actual.SequenceEqual(expected.OrderBy(n => n, StringComparer.Ordinal)),
    "Embedded resources do not match the web/ files: " + string.Join(", ", actual));

Assert(new Refusal("no").Message == "no", "Refusal does not keep its message.");

// Every script/style referenced by index.html, and every module imported by
// any script, must be an embedded resource with content.
var html = ReadResource(library, "web/index.html");
var referenced = Regex.Matches(html, @"(?:src|href)=""([^""]+)""")
    .Select(m => "web/" + m.Groups[1].Value).ToArray();
Assert(referenced.Length > 0, "index.html references no scripts or styles.");
foreach (var name in referenced.Distinct()) ReadResource(library, name);

foreach (var name in expected.Where(n => n.EndsWith(".js", StringComparison.Ordinal)))
{
    var text = ReadResource(library, name);
    foreach (Match m in Regex.Matches(text, @"(?:from|import\()\s*""\./([^""]+)"""))
        ReadResource(library, "web/" + m.Groups[1].Value);
}

// A real Server must answer an API request with JSON.
var server = new Server(0, request => request.Path switch
{
    "/api/ping" => Reply.Of(200, new { ok = true }),
    _ => Reply.Of(404, new { error = "not found" }),
});
var run = Task.Run(server.Run);
try
{
    using var client = new HttpClient { BaseAddress = new Uri(server.Address) };
    using var response = await client.GetAsync("api/ping");
    Assert(response.IsSuccessStatusCode, $"API request failed: {response.StatusCode}.");
    using var json = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
    Assert(json.RootElement.GetProperty("ok").GetBoolean(), "API JSON did not contain ok=true.");
}
finally
{
    server.Stop();
    await run;
}

Console.WriteLine("Smoke test passed.");
