using System.Diagnostics;
using System.ComponentModel;

namespace ModKit;

// One encoder per local tools window. Frames travel in order; a closed tab never leaves an encoder behind.
internal sealed class LoopExport : IDisposable
{
    private Process? encoder;
    private Task<string>? errors;
    private string? output, ticket;
    private int size, remaining;
    private Timer? idle;
    private readonly object gate = new();

    public Reply Handle(Request q)
    {
        lock (gate)
        {
            string Get(string key) => q.Query.GetValueOrDefault(key) ?? "";
            int Number(string key, int low, int high) =>
                int.TryParse(Get(key), out int n) && n >= low && n <= high ? n : throw new Refusal("Invalid " + key + ".");
            if (q.Path == "/api/loop/start")
            {
                int w = Number("width", 2, 4096), h = Number("height", 2, 4096), fps = Number("fps", 5, 60);
                int count = Number("frames", 1, fps * 60);
                if ((w | h) % 2 != 0) throw new Refusal("Choose even dimensions.");
                if (encoder != null) throw new Refusal("A video is already being made.");
                string exe = OperatingSystem.IsWindows() ? "ffmpeg.exe" : "ffmpeg";
                string? binary = (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator)
                    .Where(Path.IsPathFullyQualified).Select(p => Path.Combine(p, exe)).FirstOrDefault(File.Exists);
                if (binary == null) throw new Refusal("Install FFmpeg with libvpx-vp9 on PATH and restart the tools.");
                size = w * h * 4;
                remaining = count;
                ticket = Guid.NewGuid().ToString("N");
                output = Path.Combine(Path.GetTempPath(), "twin-" + ticket + ".webm");
                var info = new ProcessStartInfo(binary)
                {
                    CreateNoWindow = true, UseShellExecute = false, RedirectStandardInput = true, RedirectStandardError = true,
                    Arguments = $"-nostdin -v error -f rawvideo -pixel_format rgba -video_size {w}x{h} -framerate {fps} -i pipe:0 " +
                        "-an -c:v libvpx-vp9 -auto-alt-ref 0 -pix_fmt yuva420p -row-mt 1 -threads 4 -cpu-used 4 -crf 20 -b:v 0 -metadata:s:v:0 alpha_mode=1 -n"
                };
                info.ArgumentList.Clear();
                string command = info.Arguments;
                info.Arguments = "";
                foreach (string word in command.Split(' ')) info.ArgumentList.Add(word);
                info.ArgumentList.Add(output);
                try { encoder = Process.Start(info) ?? throw new Refusal("Cannot start FFmpeg."); }
                catch (Win32Exception e) { throw new Refusal("Cannot start FFmpeg. " + e.Message); }
                errors = encoder.StandardError.ReadToEndAsync();
                var id = ticket;
                idle = new Timer(_ => { lock (gate) if (ticket == id) Dispose(); }, null, 90000, Timeout.Infinite);
                return Reply.Of(200, new { ticket });
            }
            if (encoder == null || Get("ticket") != ticket) throw new Refusal("This export has expired.");
            try
            {
                if (q.Path == "/api/loop/frame")
                {
                    if (q.Body.Length != size || remaining <= 0 || Number("remaining", 1, 3600) != remaining)
                        throw new Refusal("The frame size or sequence changed. Start the export again.");
                    var write = encoder.StandardInput.BaseStream.WriteAsync(q.Body.AsMemory()).AsTask();
                    if (Task.WhenAny(write, Task.Delay(60000)).GetAwaiter().GetResult() != write)
                        throw new Refusal("FFmpeg stopped responding.");
                    write.GetAwaiter().GetResult();
                    idle!.Change(90000, Timeout.Infinite);
                    return Reply.Of(200, new { remaining = --remaining });
                }
                if (q.Path == "/api/loop/cancel") return Reply.Of(200, new { canceled = true });
                if (remaining != 0) throw new Refusal("The video is incomplete.");
                encoder.StandardInput.Close();
                if (!encoder.WaitForExit(90000)) throw new Refusal("FFmpeg took too long to finish.");
                if (encoder.ExitCode != 0) throw new Refusal("FFmpeg failed. " + errors!.GetAwaiter().GetResult());
                if (new FileInfo(output!).Length > 512L << 20) throw new Refusal("Use a smaller frame size or shorter loop.");
                return Reply.File(File.ReadAllBytes(output!), "loop.webm", "video/webm");
            }
            catch { Dispose(); throw; }
            finally { if (q.Path != "/api/loop/frame") Dispose(); }
        }
    }

    public void Dispose()
    {
        lock (gate)
        {
            idle?.Dispose(); idle = null;
            if (encoder != null)
            {
                try { if (!encoder.HasExited) { encoder.Kill(); encoder.WaitForExit(5000); } }
                catch (InvalidOperationException) { }
                encoder.Dispose(); encoder = null;
            }
            if (output != null) File.Delete(output);
            output = ticket = null;
        }
    }
}
