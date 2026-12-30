// A very small web server for the pages of this program, for this computer only. The one of .NET needs rights on Windows and is another one on each system.
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;

namespace ModKit;

public sealed record Request(string Method, string Path, Dictionary<string, string> Query, byte[] Body)
{
    private JsonElement? json;
    public JsonElement Json => json ??= JsonSerializer.Deserialize<JsonElement>(Body);
}

public sealed record Reply(int Code, string Type, byte[] Body, string? Name = null)
{
    private static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web) { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };
    public static Reply Of(int code, object what) => new(code, "application/json; charset=utf-8", JsonSerializer.SerializeToUtf8Bytes(what, Web));
    public static Reply File(byte[] body, string name, string type) => new(200, type, body, name);
}

public static class JsonWords
{
    public static string Text(this JsonElement e, string part) => e.ValueKind == JsonValueKind.Object && e.TryGetProperty(part, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString()! : throw new Refusal("The question lacks \"" + part + "\".");
}

public sealed class Server
{
    public const int Most = 1 << 30;
    private readonly TcpListener listener;
    private readonly Func<Request, Reply> answer;
    private readonly HashSet<string> hosts;
    public string Address { get; }

    public Server(int port, Func<Request, Reply> answer)
    {
        this.answer = answer;
        listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        port = ((IPEndPoint)listener.LocalEndpoint).Port;
        Address = $"http://127.0.0.1:{port}/";
        hosts = new(StringComparer.OrdinalIgnoreCase) { "127.0.0.1:" + port, "localhost:" + port };
    }

    public void Run() { try { while (true) { var c = listener.AcceptTcpClient(); _ = Task.Run(() => Serve(c)); } } catch (Exception e) when (e is SocketException or ObjectDisposedException) { } }
    public void Stop() => listener.Stop();

    private void Serve(TcpClient client)
    {
        using var _ = client;
        try
        {
            client.NoDelay = true; client.ReceiveTimeout = 30000;
            using var s = client.GetStream();
            Reply r;
            try { r = Read(s) is { } q ? Guarded(q) : Reply.Of(400, new { error = "bad request" }); }
            catch (Refusal e) { r = Reply.Of(400, new { error = e.Message }); }
            string head = $"HTTP/1.1 {r.Code} {(r.Code == 200 ? "OK" : "Error")}\r\nContent-Type: {r.Type}\r\nContent-Length: {r.Body.Length}\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n" +
                "Content-Security-Policy: default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'\r\n" +
                (r.Name == null ? "" : $"Content-Disposition: attachment; filename=\"{new string(r.Name.Where(c => char.IsAsciiLetterOrDigit(c) || c is '-' or '_' or '.').ToArray())}\"\r\n") + "Connection: close\r\n\r\n";
            s.Write(Encoding.ASCII.GetBytes(head)); s.Write(r.Body); s.Flush();
            client.Client.Shutdown(SocketShutdown.Send);
        }
        catch (Exception e) when (e is IOException or SocketException) { }
    }

    private Reply Guarded((Request Q, Dictionary<string, string> Head) q)
    {
        // A page on another site, or a name that points here, may neither read nor change anything.
        if (!hosts.Contains(q.Head.GetValueOrDefault("host") ?? "")) return Reply.Of(403, new { error = "wrong host" });
        if (q.Head.TryGetValue("origin", out string? from) && !hosts.Contains(from.Replace("http://", ""))) return Reply.Of(403, new { error = "wrong origin" });
        if (q.Q.Method == "POST" && !q.Head.ContainsKey("x-tools")) return Reply.Of(403, new { error = "not from the page" });
        if (q.Q.Method is not ("GET" or "POST")) return Reply.Of(405, new { error = "no" });
        try { return answer(q.Q); }
        catch (Exception e) { Console.Error.WriteLine($"{q.Q.Method} {q.Q.Path}: {e}"); return Reply.Of(500, new { error = "This went wrong in the program: " + e.Message }); }
    }

    private static (Request, Dictionary<string, string>)? Read(Stream s)
    {
        var line = new List<byte>(); var lines = new List<string>(); int all = 0;
        for (int b; (b = s.ReadByte()) >= 0;)
        {
            if (++all > 32768) return null;
            if (b != '\n') { line.Add((byte)b); continue; }
            string t = Encoding.Latin1.GetString(line.ToArray()).TrimEnd('\r'); line.Clear();
            if (t == "") break;
            lines.Add(t);
        }
        if (lines.Count == 0 || lines[0].Split(' ') is not [var method, var address, ..]) return null;
        var head = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (string l in lines.Skip(1)) if (l.IndexOf(':') is > 0 and var c) head[l[..c].Trim()] = l[(c + 1)..].Trim();
        var body = Array.Empty<byte>();
        if (head.TryGetValue("content-length", out string? n))
        {
            if (!int.TryParse(n, out int size) || size < 0 || size > Most) throw new Refusal("This file is too large.");
            body = new byte[size]; s.ReadExactly(body);
        }
        int q = address.IndexOf('?');
        var query = new Dictionary<string, string>();
        if (q >= 0)
            foreach (string part in address[(q + 1)..].Split('&', StringSplitOptions.RemoveEmptyEntries))
            { int e = part.IndexOf('='); string W(string w) => Uri.UnescapeDataString(w.Replace('+', ' ')); query[W(e < 0 ? part : part[..e])] = e < 0 ? "" : W(part[(e + 1)..]); }
        return (new Request(method, Uri.UnescapeDataString(q < 0 ? address : address[..q]), query, body), head);
    }
}
