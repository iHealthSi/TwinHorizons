// Trial for Android: a phone gives a program no options, so they come from start.txt in the app's own folder, one word or "quoted text" for each.
// {DATA} = the game data inside the app, {OUT} = the folder that the PC can read. The data itself: PhoneData.cs.
using System.Linq;
using Godot;

namespace TwinHorizons
{
    internal static class PhoneStart
    {
        /// <summary>The app's own folder that a PC can read and write.</summary>
        public static readonly string Folder = $"/storage/emulated/0/Android/data/{System.IO.Path.GetFileName(System.IO.Path.GetDirectoryName(OS.GetUserDataDir().TrimEnd('/')))}/files";
        public static readonly bool Here = OS.HasFeature("android");
        public static string Data => OS.GetUserDataDir() + "/data";
        /// <summary>Saves work (heat) as on the phone; --phone-thrift for a trial of it on a computer.</summary>
        public static bool Thrifty => Here || Start.Args.ContainsKey("phone-thrift");
        /// <summary>The limit of frames: a phone with a 120 Hz screen draws 60 pictures a second as the original does, where the settings set no other limit.
        /// --no-pace: none, to measure how far the phone is from 60.</summary>
        public static int Pace(int fps) => Thrifty && fps <= 0 && !Start.Args.ContainsKey("no-pace") ? 60 : fps;
        private static string[] line;
        public static string[] Line()
        {
            if (!Here) return OS.GetCmdlineUserArgs();
            if (line != null) return line;
            // Our own restart (Again) brings its options with it; start.txt is for the first start.
            if (OS.GetCmdlineUserArgs() is { Length: > 0 } own) return line = own;
            // Files of the engine before patch_template.py; the new one has shader_cach2.
            try { string old = OS.GetUserDataDir() + "/shader_cache"; if (System.IO.Directory.Exists(old) && System.IO.Directory.Exists(OS.GetUserDataDir() + "/shader_cach2")) System.IO.Directory.Delete(old, true); } catch (System.Exception e) { GD.PrintErr("old shader cache: " + e.Message); }
            string file = Folder + "/start.txt";
            if (!System.IO.File.Exists(file)) { GD.PrintErr("no " + file); return line = System.Array.Empty<string>(); }
            line = System.Text.RegularExpressions.Regex.Matches(System.IO.File.ReadAllText(file).Replace("{DATA}", Data).Replace("{OUT}", Folder), "\"([^\"]*)\"|(\\S+)")
                .Select(m => m.Groups[1].Success ? m.Groups[1].Value : m.Value).ToArray();
            string Try(System.Func<object> w) { try { return System.Convert.ToString(w()); } catch (System.Exception e) { return e.GetType().Name + " " + e.Message; } }
            GD.Print("TEXT starts " + Try(() => "--do".StartsWith("--")) + " ends " + Try(() => "a.png".EndsWith(".png")) + " index " + Try(() => "a--b".IndexOf("--")) + " compare " + Try(() => string.Compare("a", "B"))
                + " upper " + Try(() => "straße é".ToUpper()) + " culture " + Try(() => System.Globalization.CultureInfo.CurrentCulture.Name + "/" + new System.Globalization.CultureInfo("ja-JP").DisplayName)
                + " invariant " + Try(() => typeof(System.Globalization.CultureInfo).Assembly.GetType("System.Globalization.GlobalizationMode")?.GetProperty("Invariant", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static)?.GetValue(null)));
            GD.Print("ARGS " + string.Join(" ; ", line));
            GD.Print($"START runtime {System.Runtime.InteropServices.RuntimeInformation.FrameworkDescription}, options {line.Length}");
            return line;
        }

        /// <summary>This program ends and starts anew with these options (those of the engine, "--", ours). A computer does it when the tree has ended. A phone has one app and no second program:
        /// the engine's activity starts itself again and this process is gone at once, so everything must be on the disk before.</summary>
        public static System.Action Keep;   // the game's settings go to the disk (Shell.cs)
        public static void Again(SceneTree tree, System.Collections.Generic.IEnumerable<string> options)
        {
            string[] all = options.ToArray();
            if (!Here) { OS.SetRestartOnExit(true, all); tree.Quit(); return; }
            tree.Root.PropagateNotification((int)Node.NotificationApplicationPaused); Keep?.Invoke(); GD.Print("starts again: " + string.Join(' ', all)); OS.CreateInstance(all);
        }

        [System.Runtime.InteropServices.DllImport("libc")] private static extern int mallopt(int what, int value);
        private static bool loading;
        /// <summary>A loading screen has just gone: what the loading needed for a moment goes back to the phone (C# heap, malloc).</summary>
        public static void AfterLoading(bool open)
        {
            if (!Thrifty) return;
            if (Start.Args.ContainsKey("mem-short")) Peak = System.Math.Max(Peak, (long)Performance.GetMonitor(Performance.Monitor.RenderTextureMemUsed));
            if (!Here || open == loading) return;
            loading = open;
            if (!open) GiveBack("loading");
        }
        /// <summary>The most memory for textures since the last "mem" or "parts" step (--mem-short).</summary>
        public static long Peak;
        public static void GiveBack(string why)
        {
            if (!Here || Start.Args.ContainsKey("keep-memory")) return;
            var clock = System.Diagnostics.Stopwatch.StartNew();
            System.GC.Collect(2, System.GCCollectionMode.Aggressive, true, true); long a = clock.ElapsedMilliseconds;
            int ok; try { ok = mallopt(-104, 0); if (ok == 0) ok = mallopt(-101, 0); } catch (System.Exception e) { GD.Print("mallopt " + e.Message); ok = -1; }  // M_PURGE_ALL (Android 14), M_PURGE
            GD.Print($"GIVE BACK after {why}: C# {a} ms, malloc {clock.ElapsedMilliseconds - a} ms ({ok})");
        }
    }
}
