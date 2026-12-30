// The game data of a phone comes as parts beside the app (tools/android/pack_data.py): pack/pack.json, files.txt, 00.tar ... in the app's own folder. This screen puts them into the app
// before anything else starts. Each part goes as soon as its files are inside, so the phone never holds everything twice; a stop in the middle goes on at the next start.
using System;
using System.Collections.Generic;
using System.Formats.Tar;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Godot;

namespace TwinHorizons
{
    internal sealed partial class PhoneData : CanvasLayer
    {
        private sealed record Part(string Name, long Size);
        private sealed record Pack(string Id, string Since, int Files, Part[] Parts);

        private static string From => PhoneStart.Folder + "/pack";
        private static string IdFile => PhoneStart.Data + ".id";
        /// <summary>The names of the parts that are inside already, under the number of their pack.</summary>
        private static string DoneFile => PhoneStart.Data + ".parts";
        internal static string Inside => File.Exists(IdFile) ? File.ReadAllText(IdFile).Trim() : "";

        /// <summary>A pack sent over the cable lies there. It comes before the data file of a release (DataSetup.cs).</summary>
        public static bool Given => PhoneStart.Here && File.Exists(From + "/pack.json");
        /// <summary>The data file of a release has brought the files of this pack.</summary>
        /// <summary>The installer begins to change the files: they are no longer those of the pack.</summary>
        internal static void Forget() { File.Delete(IdFile); }
        internal static void Note(string pack) { File.WriteAllText(IdFile, pack); File.Delete(DoneFile); }
        /// <summary>Is there anything to do before the game can start?</summary>
        public static bool Needed => PhoneStart.Here && (File.Exists(From + "/pack.json") || !Directory.Exists(PhoneStart.Data + "/assets-converted/game"));

        private readonly Action go; private Label text; private ColorRect bar, line;
        private Task work; private string problem; private long all = 1, done; private bool gone;
        public PhoneData(Action go) { this.go = go; Layer = 128; }

        public override void _Ready()
        {
            var back = new ColorRect { Color = new Color(0.05f, 0.04f, 0.1f) }; back.SetAnchorsPreset(Control.LayoutPreset.FullRect); AddChild(back);
            AddChild(text = new Label { HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center, AutowrapMode = TextServer.AutowrapMode.WordSmart });
            AddChild(line = new ColorRect { Color = new Color(1, 1, 1, 0.15f) }); AddChild(bar = new ColorRect { Color = new Color(0.72f, 0.55f, 1f) });
            DisplayServer.ScreenSetKeepOn(true);
            work = Task.Run(() => { try { Run(); } catch (Exception e) { problem = Words(e); GD.PrintErr("data: " + e); } });
        }

        private static string Words(Exception e) => e is IOException && (e.HResult & 0xffff) == 28 || e.Message.Contains("No space", StringComparison.OrdinalIgnoreCase)
            ? "Not enough free space.\nFree some space, then start the app again." : "Game files not prepared.\n" + e.Message;

        public override void _Process(double delta)
        {
            if (gone) return;
            var size = GetViewport().GetVisibleRect().Size; float u = size.Y / 1080;
            text.AddThemeFontSizeOverride("font_size", (int)(40 * u)); (text.Position, text.Size) = (new(size.X * 0.15f, size.Y * 0.25f), new(size.X * 0.7f, size.Y * 0.35f));
            double part = Math.Clamp(Interlocked.Read(ref done) / (double)all, 0, 1);
            (line.Position, line.Size) = (new(size.X * 0.25f, size.Y * 0.66f), new(size.X * 0.5f, 8 * u)); (bar.Position, bar.Size) = (line.Position, new((float)(size.X * 0.5 * part), 8 * u));
            line.Visible = bar.Visible = problem == null;
            text.Text = problem ?? $"Preparing the game files: {part * 100:0} %\n\nKeep the app open."; Letters.Ready(text);
            if (!work.IsCompleted || problem != null) return;
            gone = true; QueueFree(); go();
        }

        private void Run()
        {
            var clock = System.Diagnostics.Stopwatch.StartNew();
            if (!File.Exists(From + "/pack.json")) { problem = "No game files.\nCopy the folder \"pack\" into\n" + PhoneStart.Folder; return; }
            var pack = JsonSerializer.Deserialize<Pack>(File.ReadAllText(From + "/pack.json"), new JsonSerializerOptions { PropertyNameCaseInsensitive = true });
            if (pack.Id != Inside)
            {
                if (pack.Since != "" && pack.Since != Inside) { problem = $"Version error. Update is for {pack.Since}; the phone has {(Inside == "" ? "none" : Inside)}.\nCopy the whole pack."; return; }
                var ready = File.Exists(DoneFile) ? File.ReadAllLines(DoneFile).ToHashSet() : new HashSet<string>(); if (!ready.Contains(pack.Id)) { ready = new() { pack.Id }; File.WriteAllText(DoneFile, pack.Id + "\n"); }
                var left = pack.Parts.Where(p => !ready.Contains(p.Name)).ToList(); all = Math.Max(1, pack.Parts.Sum(p => p.Size)); done = all - left.Sum(p => p.Size);
                foreach (var p in left) if (new FileInfo($"{From}/{p.Name}") is var f && (!f.Exists || f.Length != p.Size)) { problem = $"File {p.Name} {(f.Exists ? "not complete" : "missing")}.\nCopy the folder \"pack\" again."; return; }
                if (Directory.Exists(DataSetup.State)) Directory.Delete(DataSetup.State, true);   // its list of files is no longer true
                string root = Path.GetFullPath(PhoneStart.Data) + "/"; Directory.CreateDirectory(root);
                Parallel.ForEach(left, new ParallelOptions { MaxDegreeOfParallelism = 3 }, p =>
                {
                    long before = 0; var made = new HashSet<string>();
                    using (var file = new FileStream($"{From}/{p.Name}", FileMode.Open, System.IO.FileAccess.Read, FileShare.Read, 1 << 20, FileOptions.SequentialScan))
                    using (var tar = new TarReader(file))
                        while (tar.GetNextEntry() is { } e)
                        {
                            string to = Path.GetFullPath(root + e.Name); if (!to.StartsWith(root, StringComparison.Ordinal)) throw new InvalidDataException("a file outside the game's folder: " + e.Name);
                            string folder = Path.GetDirectoryName(to); if (made.Add(folder)) Directory.CreateDirectory(folder);
                            using (var o = new FileStream(to, FileMode.Create, System.IO.FileAccess.Write, FileShare.None, 1)) e.DataStream?.CopyTo(o, 1 << 18);
                            long now = file.Position; Interlocked.Add(ref done, now - before); before = now;
                        }
                    Interlocked.Add(ref done, p.Size - before);
                    lock (this) File.AppendAllText(DoneFile, p.Name + "\n");
                    File.Delete($"{From}/{p.Name}");
                });
                var want = File.ReadAllLines(From + "/files.txt").ToHashSet(); int old = 0;
                foreach (string f in Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories).ToList()) if (!want.Remove(f[root.Length..])) { File.Delete(f); old++; }
                if (want.Count > 0) { File.Delete(DoneFile); problem = $"{want.Count} game files are missing, for example {want.First()}.\nCopy the whole pack again."; return; }
                File.WriteAllText(IdFile, pack.Id); File.Delete(DoneFile);
                GD.Print($"game files {pack.Id}: {pack.Files} new, {old} old ones gone, {clock.ElapsedMilliseconds} ms");
            }
            Directory.Delete(From, true);
        }
    }
}
