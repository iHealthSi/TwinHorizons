// The small file's own program: what is here holds nothing of the original game. It reads the options, sees that the data is there (DataScreen.cs, PhoneData.cs) and then loads the game itself,
// the library TwinHorizonsGame, out of the data (Library.cs). Which files belong to the small file: library/Starter.props. The options of the game: Shell.cs.
//   -- --program <folder>    the libraries of the game (default: "program" in the data folder; a run from the source: library/bin/Debug)
using System;
using System.Collections.Generic;
using System.IO;
using Godot;

namespace TwinHorizons
{
    public partial class Start : Node
    {
        /// <summary>The options after "--", for every part of the program.</summary>
        internal static readonly Dictionary<string, string> Args = new();
        internal static string Data { get; private set; }
        internal static string Saves { get; private set; }

        public override void _Ready()
        {
            // Tables and saves are written with a decimal point and our calendar, whatever region Windows has: with a decimal comma "0.5" is no number or 5.
            System.Globalization.CultureInfo.DefaultThreadCurrentCulture = System.Globalization.CultureInfo.CurrentCulture = System.Globalization.CultureInfo.InvariantCulture;
            var a = PhoneStart.Line();
            for (int i = 0; i < a.Length; i++) if (a[i].StartsWith("--")) Args[a[i][2..]] = i + 1 < a.Length && !a[i + 1].StartsWith("--") ? a[++i] : "";
            Data = Args.GetValueOrDefault("data") ?? DataFolder();
            Saves = Args.GetValueOrDefault("saves") ?? (PhoneStart.Here ? OS.GetUserDataDir() + "/saves" : Path.Combine(DataSetup.Player && !Args.ContainsKey("data") ? DataSetup.Home : Data, "saves"));   // a player's data is replaced as a whole
            if (PhoneData.Given) AddChild(new PhoneData(Setup)); else Setup();
        }

        /// <summary>Before the game: is its data here? Asked again after each way of an install.</summary>
        private void Setup() { if (DataSetup.Needed) AddChild(new DataScreen(Go)); else if (PhoneData.Needed) AddChild(new PhoneData(Go)); else Go(); }
        private void Go()
        {
            Node game;
            try { game = Library.Open(); }
            catch (Exception e)
            {
                GD.PrintErr("library: " + e);
                if (DisplayServer.GetName() != "headless") OS.Alert("The program and the game data do not fit together.\n" + e.Message, "Twin Horizons");
                GetTree().Quit(1); return;
            }
            AddChild(game);
        }

        internal static string DataFolder()
        {
            if (PhoneStart.Here) return PhoneStart.Data;
            if (!OS.HasFeature("template")) return Path.GetFullPath(Path.Combine(ProjectSettings.GlobalizePath("res://"), ".."));
            if (DataSetup.Player) return Path.Combine(DataSetup.Home, "assets");
            string beside = Path.Combine(Path.GetDirectoryName(OS.GetExecutablePath()), "data");
            for (var d = new DirectoryInfo(beside); d != null; d = d.Parent)
                foreach (string at in new[] { d.FullName, Path.Combine(d.FullName, "data") }) if (Directory.Exists(Path.Combine(at, "assets-converted", "game"))) return at;
            return beside;
        }

        internal static Image Screenshot(Image i)
        {
            int step = i.GetFormat() switch { Image.Format.Rgbah => 4, Image.Format.Rgbh => 3, _ => 0 };
            if (step == 0) return i;
            var from = System.Runtime.InteropServices.MemoryMarshal.Cast<byte, Half>(i.GetData());
            var to = new byte[i.GetWidth() * i.GetHeight() * 3];
            for (int p = 0, q = 0; q < to.Length; p += step)
                for (int k = 0; k < 3; k++)
                {
                    float v = Math.Clamp((float)from[p + k], 0, 1);
                    to[q++] = (byte)MathF.Round(255 * (v <= 0.0031308f ? v * 12.92f : 1.055f * MathF.Pow(v, 1 / 2.4f) - 0.055f));
                }
            return Image.CreateFromData(i.GetWidth(), i.GetHeight(), false, Image.Format.Rgb8, to);
        }
    }
}
