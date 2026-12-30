// The program the player starts: runs bin\TwinHorizons.exe with APPDATA set to a folder of the game, because the engine writes its log and
// shader cache there. So the whole game is one folder that can be moved. Built by export.py with the compiler that is part of Windows (C# 5).
// It says in words what is wrong when the folder is not whole: started from inside a zip, a file taken by a virus scanner, a folder without
// the right to write.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("Twin Horizons")]
[assembly: AssemblyProduct("Twin Horizons")]

static class Launcher
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int MessageBoxW(IntPtr owner, string text, string title, uint kind);

    static int Say(string text)
    {
        // For a test: the words go to a file instead of a window.
        string to = Environment.GetEnvironmentVariable("TH_STARTER_SAYS");
        if (string.IsNullOrEmpty(to)) MessageBoxW(IntPtr.Zero, text, "Twin Horizons", 0x10); else File.WriteAllText(to, text);
        return 1;
    }

    static int Main(string[] args)
    {
        string here = AppDomain.CurrentDomain.BaseDirectory, data = Path.Combine(here, "data"), game = Path.Combine(here, "bin", "TwinHorizons.exe");
        if (!File.Exists(game) || !File.Exists(Path.Combine(here, "bin", "TwinHorizons.pck")) || !Directory.Exists(data))
            return Say("Parts of the game are missing beside this program (the folders \"bin\" and \"data\").\n\nUnpack or copy the whole game folder first, then start TwinHorizons.exe in it. "
                + "If you did that, a virus scanner may have taken a file away.\n\n" + here);
        string engine = Path.Combine(data, "saves", "engine");
        try
        {
            Directory.CreateDirectory(engine);
            string probe = Path.Combine(engine, "write-test-" + Process.GetCurrentProcess().Id);
            File.WriteAllText(probe, "");
            File.Delete(probe);
        }
        catch (Exception e)
        {
            if (!(e is IOException) && !(e is UnauthorizedAccessException)) throw;
            return Say("The game cannot write in its folder, so it could not keep your progress:\n" + engine
                + "\n\nMove the whole game folder to a place where you may write, for example your desktop or another drive, not \"Program Files\".\n\n" + e.Message);
        }
        string line = "--";
        foreach (string a in args) line += " \"" + a.TrimEnd('\\') + "\"";
        var start = new ProcessStartInfo(game, line) { UseShellExecute = false, WorkingDirectory = here };
        start.EnvironmentVariables["APPDATA"] = engine;
        try { Process.Start(start); }
        catch (System.ComponentModel.Win32Exception e) { return Say("Windows did not start the game:\n" + e.Message + "\n\n" + game); }
        return 0;
    }
}
