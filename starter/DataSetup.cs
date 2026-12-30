// The game data of a player's copy: is it here, where does it come from (DataScreen.cs asks, Delivery.cs does the work). A copy for players has the card of its data file (Own)
// (tools/dist/make_package.py); a build for work has none, and nothing of this happens.
// For tests: --setup-card FILE, --setup-file DATA (starts at once, prints RESULT and ends), --setup-page NAME and --setup-shot PICTURE.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Godot;
using TwinHorizons.Delivery;

namespace TwinHorizons
{
    internal static class DataSetup
    {
        private static Card card; private static bool asked;
        public static Card Card
        {
            get
            {
                if (asked) return card; asked = true; Thp.Sha = (data, n) => TwinHorizons.Sha256.HashData(new ReadOnlySpan<byte>(data, 0, n));
                if (Start.Args.TryGetValue("setup-card", out string file)) return card = Card.Read(File.ReadAllText(file));
                byte[] own = Own("card.bin"); return card = own == null ? null : Card.Read(System.Text.Encoding.UTF8.GetString(own));
            }
        }
        /// <summary>A file of a copy for players: in the APK, or in the folder "delivery" beside the program of a PC.</summary>
        public static byte[] Own(string name)
        {
            string res = "res://delivery/" + name; if ((OS.HasFeature("template") || Start.Args.ContainsKey("setup-card")) && Godot.FileAccess.FileExists(res)) return Godot.FileAccess.GetFileAsBytes(res);
            string beside = Path.Combine(Path.GetDirectoryName(OS.GetExecutablePath()) ?? "", "delivery", name); return !PhoneStart.Here && File.Exists(beside) ? File.ReadAllBytes(beside) : null;
        }
        /// <summary>A PC copy for players, in the folder that the starter exe keeps beside itself (tools/dist/Starter.cs): bin, assets, saves. No question where, nothing outside of it.</summary>
        public static bool Player => !PhoneStart.Here && OS.HasFeature("template") && File.Exists(Path.Combine(Home, "bin", "delivery", "card.bin"));
        public static string Home => Path.GetDirectoryName(Path.GetDirectoryName(OS.GetExecutablePath())) ?? "";
        public static string Data => Start.Data;
        /// <summary>What the installer notes for itself. On a phone beside the data, because the data folder is swept.</summary>
        public static string State => PhoneStart.Here ? PhoneStart.Data + ".setup" : Path.Combine(Data, "setup");
        public static bool First => !Directory.Exists(Path.Combine(Data, "assets-converted", "game")) && !Begun;
        public static bool Begun => Installer.Begun(State);
        /// <summary>The large folders of the game; somebody may have taken one away after the install.</summary>
        private static bool There => new[] { "assets-converted/game", "assets-converted/ui", "assets-converted/l2d", "assets-converted/audio", "first/ui" }.All(d => Directory.Exists(Path.Combine(Data, d))) && File.Exists(Path.Combine(Library.Folder, Library.Name + ".dll"));
        private static bool Right => Installer.Inside(State) == Thp.Hex(Card.Number) || Card.Content != "" && Installer.Content(State) == Card.Content || PhoneStart.Here && Card.Pack != "" && PhoneData.Inside == Card.Pack;
        public static bool Needed => Card != null && (!(Right && There) || Start.Args.ContainsKey("setup-page"));

        /// <summary>The folder of the whole game on a PC: bin, assets and saves are in it, and the exe of the player is beside it.</summary>
        public static string Root => Path.GetDirectoryName(Data);
        public static long Free(string folder)
        {
            for (string at = Path.GetFullPath(folder); at != null; at = Path.GetDirectoryName(at)) if (Directory.Exists(at)) { using var d = DirAccess.Open(at); if (d != null) return (long)d.GetSpaceLeft(); }
            return long.MaxValue;
        }

        /// <summary>The size of the pieces in which a disk gives room: 4 KB, on a large exFAT drive 128 KB.</summary>
        public static long Cluster(string folder) => OperatingSystem.IsWindows() && GetDiskFreeSpaceW(Path.GetPathRoot(Path.GetFullPath(folder)), out uint a, out uint b, out _, out _) && a * (long)b > 4096 ? a * (long)b : 4096;
        [System.Runtime.InteropServices.DllImport("kernel32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode)] private static extern bool GetDiskFreeSpaceW(string root, out uint sectors, out uint bytes, out uint free, out uint all);

        /// <summary>Where the file window opens on a PC: beside the exe when a data file lies there, else Downloads.</summary>
        public static string Near()
        {
            foreach (string at in new[] { Path.GetDirectoryName(Root), Root }) try { if (at != null && Directory.EnumerateFiles(at, "*.thp").Any()) return at; } catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
            return OS.GetSystemDir(OS.SystemDir.Downloads);
        }

        public static FileSource From(string file) => file.StartsWith("content://") ? new FileSource(() => new Picked(file)) : new FileSource(file);
        public static Installer Job(FileSource source) => new(Card, Data, State, source) { Cluster = Cluster(Data), Sweep = PhoneStart.Here, Lanes = PhoneStart.Here ? 3 : 6, Free = () => Free(Data), Log = s => GD.Print("setup: " + s), Begins = () => { if (PhoneStart.Here) PhoneData.Forget(); } };
        /// <summary>After the installer: the other ways of an install know this data too.</summary>
        public static void Done() { if (PhoneStart.Here && Card.Pack != "") PhoneData.Note(Card.Pack); }

        // ---- the file ------------------------------------------------------

        private abstract class Plain : Stream
        {
            public override bool CanRead => true; public override bool CanWrite => false; public override void Flush() { }
            public override void SetLength(long n) => throw new NotSupportedException(); public override void Write(byte[] b, int a, int n) => throw new NotSupportedException();
        }
        /// <summary>A file that the player chose in the phone's file window (content://).</summary>
        private sealed class Picked : Plain
        {
            private readonly Godot.FileAccess f; private readonly long size;
            public Picked(string address) { f = Godot.FileAccess.Open(address, Godot.FileAccess.ModeFlags.Read) ?? throw new IOException("the phone does not open it (" + Godot.FileAccess.GetOpenError() + ")"); size = (long)f.GetLength(); }
            public override int Read(byte[] to, int at, int n) { n = (int)Math.Min(n, size - Position); if (n <= 0) return 0; var b = f.GetBuffer(n); Buffer.BlockCopy(b, 0, to, at, b.Length); return b.Length; }
            protected override void Dispose(bool all) { if (all) { f.Close(); f.Dispose(); } base.Dispose(all); }
            public override bool CanSeek => true; public override long Length => size; public override long Position { get => (long)f.GetPosition(); set => f.Seek((ulong)value); }
            public override long Seek(long a, SeekOrigin o) { Position = o == SeekOrigin.Begin ? a : o == SeekOrigin.Current ? Position + a : size + a; return Position; }
        }
    }
}
