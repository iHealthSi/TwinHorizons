using System.Diagnostics;
using System.Text;

namespace ThToolset;

/// <summary>One run of a tool: a hidden child process with its output read line by line. Stop ends the whole tree.</summary>
public sealed class ToolRun
{
    public event Action<string>? Output;
    /// <summary>Exit code, and whether Stop ended it.</summary>
    public event Action<int, bool>? Exited;

    Process? process;
    Job? job;
    volatile bool running;
    volatile bool stopped;

    /// <summary>True while any process of the run lives (a launcher may hand off to a new process and exit).</summary>
    public bool Running => running;

    public void Start(string exe, string args, string cwd, IDictionary<string, string> env)
    {
        var psi = new ProcessStartInfo
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
            WorkingDirectory = cwd,
        };
        string ext = Path.GetExtension(exe).ToLowerInvariant();
        if (ext is ".cmd" or ".bat")
        {
            // cmd.exe /s /c ""x.cmd" args": the outer quotes go, the inner ones stay.
            psi.FileName = Environment.GetEnvironmentVariable("ComSpec") ?? "cmd.exe";
            psi.Arguments = "/d /s /c \"\"" + exe + "\" " + args + "\"";
        }
        else
        {
            psi.FileName = exe;
            psi.Arguments = args;
        }
        psi.Environment["PYTHONIOENCODING"] = "utf-8";
        psi.Environment["PYTHONUNBUFFERED"] = "1";
        foreach (var (k, v) in env) psi.Environment[k] = v;

        var p = new Process { StartInfo = psi, EnableRaisingEvents = true };
        p.OutputDataReceived += (_, e) => { if (e.Data != null) Output?.Invoke(e.Data); };
        p.ErrorDataReceived += (_, e) => { if (e.Data != null) Output?.Invoke(e.Data); };
        var j = new Job();
        p.Exited += async (_, _) =>
        {
            // The launcher ended; the tool may still run in a process it started. Wait for the whole job.
            // Task.Delay, not Thread.Sleep: a long-lived tool must not hold a ThreadPool thread.
            while (!stopped && j.Active > 0) await Task.Delay(500);
            await Task.Delay(300); // let the last lines arrive
            int code;
            try { code = p.ExitCode; } catch { code = -1; }
            running = false;
            j.Dispose();
            Exited?.Invoke(code, stopped);
        };
        stopped = false;
        process = p;
        job = j;
        running = true;
        try
        {
            p.Start();
        }
        catch
        {
            running = false;
            j.Dispose();
            throw;
        }
        if (!j.Add(p.Handle)) Output?.Invoke("[toolset] could not put the tool in a job: Stop may leave its children running");
        // Closed input: a "pause" in a .cmd ends at once instead of waiting forever.
        try { p.StandardInput.Close(); } catch { }
        p.BeginOutputReadLine();
        p.BeginErrorReadLine();
    }

    public void Stop()
    {
        var p = process;
        if (p == null || !running) return;
        stopped = true;
        try { job?.Terminate(); } catch { }
        try { if (!p.HasExited) p.Kill(entireProcessTree: true); } catch (Exception e) { Output?.Invoke("stop failed: " + e.Message); }
    }

    /// <summary>Runs a short command and returns (exit code, stdout). For the Python lookup.</summary>
    public static (int code, string stdout) Capture(string exe, IEnumerable<string> args, string cwd, int timeoutMs)
    {
        var psi = new ProcessStartInfo
        {
            FileName = exe, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true, WorkingDirectory = cwd,
        };
        foreach (var a in args) psi.ArgumentList.Add(a);
        using var p = Process.Start(psi)!;
        var outTask = p.StandardOutput.ReadToEndAsync();
        _ = p.StandardError.ReadToEndAsync();
        if (!p.WaitForExit(timeoutMs)) { try { p.Kill(true); } catch { } return (-1, ""); }
        return (p.ExitCode, outTask.Result);
    }
}
