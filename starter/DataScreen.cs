// The screen before the game when its data is not here yet, in the style of the title (Twin/NightWater.cs draws it): one question at a time, and for every fault the button that helps.
// The same on a PC and on a phone; only a PC takes a file that is dropped on the window.
using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using Godot;
using TwinHorizons.Delivery;
using Text = TwinHorizons.Delivery.Text;

namespace TwinHorizons
{
    internal sealed partial class DataScreen : CanvasLayer
    {
        private enum Page { Get, Full, Work }
        private static readonly Color Night = new(0.05f, 0.04f, 0.1f), Accent = new(0.45f, 0.33f, 0.74f), Pale = new(0.80f, 0.77f, 0.90f), Bad = new(1f, 0.62f, 0.60f);
        private readonly Action go; private Twin.NightWater sea; private Font letters; private readonly Label head = new(), words = new(), small = new(); private readonly Button[] buttons = { new(), new(), new() }; private readonly Action[] acts = new Action[3];
        private Page page; private Vector2 laid;
        private Installer job; private Task work; private Exception fault; private readonly bool test = Start.Args.ContainsKey("setup-file");
        /// <summary>The file of this run, for "Go on".</summary>
        private string last;
        private readonly System.Diagnostics.Stopwatch clock = new(); private double looked; private int frames; private long from;

        public DataScreen(Action go) { this.go = go; Layer = 128; }

        public override void _Ready()
        {
            AddChild(sea = new Twin.NightWater(Picture())); byte[] font = Own("letters.bin", "gunplay.ttf"); if (font != null) letters = new FontFile { Data = font, Antialiasing = TextServer.FontAntialiasing.Gray };
            foreach (var l in new[] { head, words, small }) { l.AutowrapMode = TextServer.AutowrapMode.WordSmart; l.AddThemeColorOverride("font_shadow_color", new Color(Night, 0.8f)); AddChild(l); }
            words.AddThemeColorOverride("font_color", Pale); small.AddThemeColorOverride("font_color", new Color(Pale, 0.75f));
            for (int i = 0; i < 3; i++) { int k = i; Dress(buttons[i], i == 0); buttons[i].Pressed += () => acts[k]?.Invoke(); AddChild(buttons[i]); }
            DisplayServer.ScreenSetKeepOn(true);
            if (!PhoneStart.Here)
            {
                var w = GetWindow(); w.FilesDropped += Dropped;
                if (Start.Args.TryGetValue("size", out string asked)) { var p = asked.Split('x'); w.Size = new Vector2I(int.Parse(p[0]), int.Parse(p[1])); }
                else if (!test && DisplayServer.GetName() != "headless") { var s = DisplayServer.ScreenGetUsableRect(w.CurrentScreen); int high = Math.Min(s.Size.Y * 2 / 3, s.Size.X * 3 / 8); w.Size = new Vector2I(high * 16 / 9, high); w.Position = s.Position + (s.Size - w.Size) / 2; }
            }
            if (Start.Args.TryGetValue("setup-page", out string want)) { Trial(want); return; }
            if (Start.Args.TryGetValue("setup-file", out string file)) Take(file); else Get(null);
        }
        public override void _ExitTree() { if (!PhoneStart.Here) GetWindow().FilesDropped -= Dropped; job?.Stop(); }

        /// <summary>Places and letters before anything is drawn (Letters.Ready says why).</summary>
        private void Prepare() { var size = GetViewport().GetVisibleRect().Size; if (size != laid) Lay(size); Letters.Ready((Node)this); }

        /// <summary>A picture or the letters of the title: in a player's copy beside the card, else from the data.</summary>
        private static byte[] Own(string name, string file) { string other = Path.Combine(Start.Data, "assets-converted/twin", file); return DataSetup.Own(name) ?? (File.Exists(other) ? File.ReadAllBytes(other) : null); }
        private static Texture2D Picture()
        {
            byte[] b = Own("logo.bin", "logo.png"); if (b == null) return null;
            var i = new Image(); if (i.LoadPngFromBuffer(b) != Error.Ok) return null; i.GenerateMipmaps(); return ImageTexture.CreateFromImage(i);
        }
        private static void Dress(Button b, bool first)
        {
            StyleBoxFlat Box(Color c, Color edge) { var s = new StyleBoxFlat { BgColor = c, BorderColor = edge }; s.SetBorderWidthAll(2); s.SetCornerRadiusAll(6); return s; }
            var rest = first ? Accent : new Color(1, 1, 1, 0.06f); var rim = first ? Accent : new Color(1, 1, 1, 0.28f);
            b.AddThemeStyleboxOverride("normal", Box(rest, rim)); b.AddThemeStyleboxOverride("hover", Box(rest.Lightened(0.12f), Colors.White)); b.AddThemeStyleboxOverride("pressed", Box(rest.Darkened(0.2f), rim)); b.AddThemeStyleboxOverride("disabled", Box(new Color(1, 1, 1, 0.03f), new Color(1, 1, 1, 0.1f)));
            var focus = new StyleBoxFlat { DrawCenter = false, BorderColor = Colors.White }; focus.SetBorderWidthAll(3); focus.SetCornerRadiusAll(6); b.AddThemeStyleboxOverride("focus", focus);
        }

        // ---- what stands on the screen --------------------------------------

        private void Show(Page p, string title, string text, bool trouble, params (string Text, Action Do)[] choices)
        {
            page = p; head.Text = title; words.Text = text; words.AddThemeColorOverride("font_color", trouble ? Bad : Pale); small.Text = "";
            for (int i = 0; i < 3; i++) { bool on = i < choices.Length && choices[i].Text != null; buttons[i].Visible = on; buttons[i].Disabled = false; if (on) { buttons[i].Text = choices[i].Text; acts[i] = choices[i].Do; } }
            sea.Share = 0; sea.Stand = p is Page.Work ? 0.42f : 0.30f; laid = default;   // his hat looks over the line already
            foreach (var b in buttons) if (b.Visible) { b.GrabFocus(); break; }
            Prepare();
        }
        private void Lay(Vector2 size)
        {
            // The places of the title: the logo lies on the line at the left, the figure stands at the right; so the words and the buttons are over the logo, and what the work is doing stands where "Tap Screen to Start" is.
            laid = size; float u = Math.Min(size.Y / 1080, size.X / 1500), left = Math.Max(70 * u, size.X * 0.045f), wide = Math.Min(860 * u, size.X * 0.52f), y = 84 * u; bool busy = page == Page.Work;
            void Put(Control c, float h) { c.Position = new(left, y); c.Size = new(wide, h); y += h; }
            void Letters(Control c, int px) => c.AddThemeFontSizeOverride("font_size", Math.Max(12, (int)(px * u)));
            Letters(head, 50); Letters(words, 31); foreach (var b in buttons) Letters(b, 33); foreach (var l in new[] { head, words, small }) { l.AddThemeConstantOverride("shadow_offset_x", (int)(2 * u)); l.AddThemeConstantOverride("shadow_offset_y", (int)(3 * u)); }
            bool two = head.Text.Length > 34; Put(head, (two ? 134 : 70) * u); y += 4 * u; Put(words, (two ? 86 : 100) * u); y += 14 * u;
            float gap = 22 * u, each = 300 * u, x = left; foreach (var b in buttons) if (b.Visible) { b.Size = new(each, 78 * u); b.Position = new(x, y); x += each + gap; }
            y += 92 * u; small.HorizontalAlignment = busy ? HorizontalAlignment.Center : HorizontalAlignment.Left; Letters(small, busy ? 36 : 24);
            if (busy && letters != null) small.AddThemeFontOverride("font", letters); else small.RemoveThemeFontOverride("font"); small.AddThemeColorOverride("font_color", busy ? Colors.White : new Color(Pale, 0.75f)); small.AddThemeConstantOverride("outline_size", busy ? (int)(10 * u) : 0); small.AddThemeColorOverride("font_outline_color", new Color(0.36f, 0.20f, 0.80f, 0.75f));
            if (busy) { small.Position = new(0, size.Y * 0.935f - 34 * u); small.Size = new(size.X, 60 * u); } else Put(small, 40 * u);
        }

        /// <summary>Room for the game, asked before somebody downloads gigabytes for nothing. It goes on by itself when there is room.</summary>
        private long need;
        private bool Room() => DataSetup.Free(DataSetup.Root) >= need;
        private void Full() => Show(Page.Full, "Not enough free space", SpaceException.Words(need, DataSetup.Free(DataSetup.Root)), true, ("Close", () => GetTree().Quit()));

        /// <summary>The data. Two ways and no more: "Download" opens the page in the browser, "Open File" takes what came of it.</summary>
        private void Get(string wrong, string head = null)
        {
            need = DataSetup.Card.Room(DataSetup.Cluster(DataSetup.Root)) + (1L << 30); if (wrong == null && DataSetup.First && !Room()) { Full(); return; }
            var c = DataSetup.Card; bool first = DataSetup.First, goOn = DataSetup.Begun && wrong == null && last != null && DataSetup.From(last).Check(c) == null;
            const string how = "Download the data then use \"Open File\" and select downloaded file.";
            string title = head ?? (DataSetup.Begun && wrong == null ? "Unpacking not finished" : first || wrong != null ? "No game data, or data corrupted" : "Version " + c.Version + " needs new data");
            string text = wrong ?? (goOn ? "Press \"Go on\"." : DataSetup.Begun ? "Use \"Open File\" and select the same file."
                : c.Page == "" ? $"Use \"Open File\" and select {c.Name}." : how);
            Show(Page.Get, title, text, wrong != null, goOn ? ("Go on", () => Take(last)) : c.Page != "" ? ("Download", Download) : (null, null), ("Open File", Pick));
            if (!PhoneStart.Here) small.Text = "Or drop the file here.";
            long both = need + c.Size, free = DataSetup.Free(DataSetup.Root); if (first && c.Page != "" && free < both) small.Text = "With the download: needs " + Text.Size(both) + "; available " + Text.Size(free);   // no block: he may have the file already
        }
        private void Download()
        {
            var e = Start.Args.ContainsKey("setup-page") ? Error.CantOpen : OS.ShellOpen(DataSetup.Card.Page);
            if (e == Error.Ok) buttons[1].GrabFocus(); else Get("Web page did not open (" + e + "):\n" + DataSetup.Card.Page, "Download option broken. Not much you can do, sorry.");
        }
        private void Pick()
        {
            var e = DisplayServer.FileDialogShow("Select " + DataSetup.Card.Name, PhoneStart.Here ? "" : DataSetup.Near(), "", false, DisplayServer.FileDialogMode.OpenFile, PhoneStart.Here ? Array.Empty<string>() : new[] { "*.thp;Game file", "*.*;All files" }, Callable.From((bool ok, string[] at, int _) => { if (ok && at.Length > 0) Take(at[0]); }));
            if (e != Error.Ok) Get("File window did not open (" + e + ").");
        }
        private void Dropped(string[] files) { if (page is Page.Get && files.Length > 0) Take(files[0]); }
        private void Take(string file)
        {
            if (work != null) return;   // the file window can stay open while the work has begun already
            var source = DataSetup.From(file); string wrong = source.Check(DataSetup.Card); if (wrong == null) { last = file; Begin(source); return; }
            if (test) { fault = new WrongFileException(wrong); Over(); } else Get(wrong);
        }
        private void Begin(FileSource source)
        {
            if (work != null) return; job = DataSetup.Job(source); fault = null; from = -1;
            Show(Page.Work, "Unpacking", "You can delete the downloaded file after this.", false, (null, null), ("Stop", () => { job?.Stop(); buttons[1].Disabled = true; buttons[1].Text = "Stopping..."; }));
            var j = job; work = Task.Run(() => { try { j.Run(); DataSetup.Done(); } catch (Exception e) { fault = e; } });
        }

        public override void _Process(double delta)
        {
            Prepare();
            frames++; if (Start.Args.TryGetValue("setup-shot", out string to) && frames == 20) { Start.Screenshot(GetViewport().GetTexture().GetImage()).SavePng(to); GetTree().Quit(); return; }
            if (work is { IsCompleted: true }) { work = null; Over(); return; }
            if (page == Page.Work && job != null)
            {
                double part = Math.Clamp(job.Done / (double)Math.Max(1, job.All), 0, 1); Shine(part);
                if (job.Now == Installer.Step.Fetch && from < 0) { from = job.Done; clock.Restart(); }
                double t = clock.Elapsed.TotalSeconds, came = job.Done - from;
                small.Text = job.Now switch
                {
                    Installer.Step.Look => "Checking...", Installer.Step.Compare => $"Checking: {part * 100:0} %", Installer.Step.Finish => "Finishing...",
                    _ => $"{Text.Size(job.Done)} / {Text.Size(job.All)}" + (t > 5 && came > 0 ? $"; {Text.Time((job.All - job.Done) / (came / t))} left" : ""),
                };
            }
            if (page == Page.Full && !Start.Args.ContainsKey("setup-page") && (looked += delta) > 2) { looked = 0; if (Room()) Get(null); }
        }

        /// <summary>The line is the bar, and he comes up with it.</summary>
        private void Shine(double part) { sea.Share = (float)part; sea.Stand = 0.42f + 0.56f * (float)Math.Sqrt(part); }

        private void Over()
        {
            var e = fault; fault = null; job = null;
            if (test) { GD.Print(e == null ? "RESULT ok" : "RESULT FAIL " + e.GetType().Name + ": " + e.Message); GetTree().Quit(e == null ? 0 : 1); return; }
            if (e != null && e is not (StoppedException or DeliveryException)) GD.PrintErr("setup: " + e);
            switch (e)
            {
                case null: Leave(); break;
                case StoppedException: Get(null); break;
                case SpaceException s: need = s.Need; Full(); break;
                default: Get(e.Message); break;
            }
        }
        private void Leave() { DisplayServer.ScreenSetKeepOn(false); QueueFree(); go(); }

        /// <summary>For pictures of the pages.</summary>
        private void Trial(string name)
        {
            switch (name)
            {
                case "full": need = 6L << 30; Full(); break; case "get": Get(null); break; case "wrong": Get("File not complete. Has 3.1 GB; needs 5.4 GB"); break;
                case "download": Get(null); Download(); break;
                case "work": Show(Page.Work, "Unpacking", "You can delete the downloaded file after this.", false, (null, null), ("Stop", () => { })); small.Text = "2.4 GB / 5.4 GB; 2 min left"; Shine(Start.Args.TryGetValue("setup-part", out string part) ? double.Parse(part, System.Globalization.CultureInfo.InvariantCulture) : 0.44); break;
            }
        }
    }
}
