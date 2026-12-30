// TwinHorizons.exe as a player gets it: one file, and the one thing the player ever starts. It holds the program (resource "program", a zip) and no game data. Everything it needs lies in one
// folder beside it, so exe and folder can be moved together:   Twin Horizons\bin (the program)   \assets (the game data)   \saves (progress, settings, log)
// It puts the program there, or a newer one over the old one, and starts it; the program's own first screen (game/DataScreen.cs) asks for the data. Nothing is asked, and nothing is written
// anywhere else but one shortcut on the desktop with the picture from the data, once. Built by make_package.py with the compiler that is part of Windows (C# 5).
//   for tests: --to FOLDER (only puts the program there); --look PICTURE (the loading window alone for four seconds, and a picture of it); TH_STARTER_SAYS=FILE in the environment (words go there, no window)
using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Twin Horizons")]
[assembly: AssemblyProduct("Twin Horizons")]
[assembly: TargetFramework(".NETFramework,Version=v4.8")]

static class Starter
{
    const string Name = "Twin Horizons", Exe = "TwinHorizons.exe";
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    static Stream Part(string name) { return Assembly.GetExecutingAssembly().GetManifestResourceStream(name); }
    static string Build() { using (var r = new StreamReader(Part("build"))) return r.ReadToEnd().Trim(); }

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length == 2 && args[0] == "--to") { Put(args[1], (a, b) => { }); return 0; }
        if (args.Length == 2 && args[0] == "--shortcut") { Shortcut(args[1]); return 0; }
        SetProcessDPIAware(); Application.EnableVisualStyles();
        if (args.Length == 2 && args[0] == "--look") return Look(args[1]);
        bool first;
        using (new Mutex(true, "TwinHorizonsStarter", out first))
        {
            if (!first) return 0;   // a second click while the first one works
            string folder = Folder(), saves = Path.Combine(folder, "saves", "engine"), wrong = Wrong(folder, saves);
            if (wrong != null) { Say(wrong + "\n\nMove TwinHorizons.exe to another folder and start it there.", false); return 1; }
            while (true)
                try { if (!Same(folder)) { if (Quiet != null) Put(folder, (a, b) => { }); else Show(folder); } break; }
                catch (Exception e)
                {
                    if (!(e is IOException) && !(e is UnauthorizedAccessException)) throw;
                    if (!Say(Busy(folder) ? "Game is open. Close it, then press Retry." : "Cannot write to\n" + folder + "\n\n" + e.Message, true)) return 1;
                }
            // The engine writes its log and its shaders where APPDATA says: into the folder of the game too.
            string line = "--"; foreach (string a in args) line += " \"" + a.TrimEnd('\\') + "\"";
            var start = new ProcessStartInfo(Path.Combine(folder, "bin", Exe), line) { WorkingDirectory = folder, UseShellExecute = false }; start.EnvironmentVariables["APPDATA"] = saves; start.EnvironmentVariables["TH_STARTER"] = Application.ExecutablePath;
            try { Process.Start(start); } catch (System.ComponentModel.Win32Exception e) { Say("Game did not start:\n" + e.Message + "\n\n" + start.FileName, false); return 1; }
            return 0;
        }
    }
    /// <summary>A shortcut to this exe on the desktop. One that is there stays as it is; without a desktop there is none. TH_DESKTOP names another folder, for tests.</summary>
    static void Shortcut(string picture)
    {
        try
        {
            string desk = Environment.GetEnvironmentVariable("TH_DESKTOP") ?? Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), file = Path.Combine(desk, Name + ".lnk");
            if (desk == "" || !Directory.Exists(desk) || File.Exists(file)) return;
            Type kind = Type.GetTypeFromProgID("WScript.Shell"); if (kind == null) return;
            object shell = Activator.CreateInstance(kind), link = kind.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { file }); Type its = link.GetType();
            Action<string, string> set = (what, to) => its.InvokeMember(what, BindingFlags.SetProperty, null, link, new object[] { to });
            set("TargetPath", Application.ExecutablePath); set("WorkingDirectory", Path.GetDirectoryName(Application.ExecutablePath)); set("IconLocation", picture + ",0");
            its.InvokeMember("Save", BindingFlags.InvokeMethod, null, link, null);
        }
        catch (Exception e) { if (Quiet != null) File.WriteAllText(Quiet, e.ToString()); }   // a game without a shortcut is still a game
    }
    static readonly string Quiet = Environment.GetEnvironmentVariable("TH_STARTER_SAYS");
    /// <summary>true: once more.</summary>
    static bool Say(string text, bool retry)
    {
        if (Quiet != null) { File.WriteAllText(Quiet, text); return false; }
        return MessageBox.Show(text, Name, retry ? MessageBoxButtons.RetryCancel : MessageBoxButtons.OK, MessageBoxIcon.Information) == DialogResult.Retry;
    }

    // ---- the folder of the game ---------------------------------------------

    /// <summary>Is this the folder of a game? Also when a stop left it between two programs.</summary>
    static bool Known(string f) { return File.Exists(Path.Combine(f, "bin", "build.txt")) || File.Exists(Path.Combine(f, "bin.old", "build.txt")); }
    /// <summary>"Twin Horizons" beside this file. When the player put this file into that folder, the folder it is in.</summary>
    static string Folder()
    {
        string here = AppDomain.CurrentDomain.BaseDirectory, beside = Path.Combine(here, Name);
        return Known(here) || !Known(beside) && string.Equals(new DirectoryInfo(here).Name, Name, StringComparison.OrdinalIgnoreCase) ? here : beside;
    }
    /// <summary>A place where a game of many gigabytes cannot stay, in words.</summary>
    static string Wrong(string folder, string saves)
    {
        string cloud = Environment.GetEnvironmentVariable("OneDrive");
        if (folder.IndexOf(';') >= 0) return "Wrong folder. The game does not start with a \";\" in the path:\n" + folder;
        if (Inside(folder, Path.GetTempPath())) return "Wrong folder. Windows deletes files here:\n" + folder;
        if (!string.IsNullOrEmpty(cloud) && Inside(folder, cloud)) return "Wrong folder. OneDrive would upload the whole game:\n" + folder;
        try { Directory.CreateDirectory(saves); string probe = Path.Combine(saves, "write-test"); File.WriteAllText(probe, ""); File.Delete(probe); return null; }
        catch (Exception e) { if (!(e is IOException) && !(e is UnauthorizedAccessException)) throw; return "Wrong folder. Cannot write here:\n" + folder; }
    }
    static bool Inside(string f, string top) { return (Path.GetFullPath(f) + "\\").StartsWith(Path.GetFullPath(top).TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase); }

    static string Mark(string folder) { return Path.Combine(folder, "bin", "build.txt"); }
    static bool Same(string folder) { return File.Exists(Mark(folder)) && File.ReadAllText(Mark(folder)).Trim() == Build() && File.Exists(Path.Combine(folder, "bin", Exe)); }
    static bool Busy(string folder) { try { using (new FileStream(Path.Combine(folder, "bin", Exe), FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { } return false; } catch (FileNotFoundException) { return false; } catch (DirectoryNotFoundException) { return false; } catch (IOException) { return true; } catch (UnauthorizedAccessException) { return true; } }

    /// <summary>The new program goes beside the old one and takes its place at the end, so that a stop leaves a program that works. Data and saves are not touched.</summary>
    static void Put(string folder, Action<long, long> say)
    {
        string bin = Path.Combine(folder, "bin"), fresh = bin + ".new", old = bin + ".old"; if (Directory.Exists(fresh)) Directory.Delete(fresh, true);
        foreach (string d in new[] { "assets", "saves" }) Directory.CreateDirectory(Path.Combine(folder, d)); string root = Path.GetFullPath(fresh) + Path.DirectorySeparatorChar;
        using (var zip = new ZipArchive(Part("program"), ZipArchiveMode.Read))
        {
            long all = 0, done = 0; foreach (var e in zip.Entries) all += e.Length; var b = new byte[1 << 20];
            foreach (var e in zip.Entries)
            {
                string to = Path.GetFullPath(Path.Combine(fresh, e.FullName.Replace('/', Path.DirectorySeparatorChar))); if (!to.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException(e.FullName);
                Directory.CreateDirectory(Path.GetDirectoryName(to));
                using (var i = e.Open()) using (var o = File.Create(to)) for (int n; (n = i.Read(b, 0, b.Length)) > 0;) { o.Write(b, 0, n); done += n; say(done, all); }
            }
        }
        File.WriteAllText(Path.Combine(fresh, "build.txt"), Build());
        if (Directory.Exists(old)) Directory.Delete(old, true);
        if (Directory.Exists(bin)) { if (Busy(folder)) throw new IOException("the game is open"); Directory.Move(bin, old); }
        try { Directory.Move(fresh, bin); } catch (Exception) { if (!Directory.Exists(bin) && Directory.Exists(old)) Directory.Move(old, bin); throw; }
        try { if (Directory.Exists(old)) Directory.Delete(old, true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
    }

    static int Look(string picture)
    {
        bool good = true;
        using (var f = new Glass())
        {
            using (var b = f.Picture(620, 2)) b.Save(picture, ImageFormat.Png); int n = 0; var clock = new System.Windows.Forms.Timer { Interval = 30 };
            clock.Tick += delegate { good &= f.Put(n += 8); if (n > 1000) { clock.Stop(); f.Close(); } }; f.Shown += delegate { good &= f.Put(0); clock.Start(); }; Application.Run(f);
        }
        return good ? 0 : 4;
    }

    /// <summary>A few seconds: only our logo on the desktop, the bar between its two words, in the style of the title screen.</summary>
    static void Show(string folder)
    {
        Exception fault = null; int now = 0; bool over = false;
        using (var f = new Glass())
        {
            double shown = 0; var clock = new System.Windows.Forms.Timer { Interval = 33 };
            clock.Tick += delegate { if (over && shown > 990) { clock.Stop(); f.Close(); } else { shown += ((over ? 1000 : now) - shown) * 0.25; f.Put((int)shown); } };
            f.Shown += delegate { f.Put(0); new Thread(() => { try { Put(folder, (a, b) => now = (int)(a * 1000 / Math.Max(1, b))); } catch (Exception e) { fault = e; } over = true; }) { IsBackground = true }.Start(); clock.Start(); };
            Application.Run(f);
        }
        if (fault is IOException) throw new IOException(fault.Message, fault); if (fault is UnauthorizedAccessException) throw new UnauthorizedAccessException(fault.Message, fault); if (fault != null) throw new Exception(fault.Message, fault);
        if (!over) throw new OperationCanceledException();
    }

    /// <summary>A window without a ground: Windows takes a picture with its transparency (a layered window).</summary>
    sealed class Glass : Form
    {
        const int Cut = 690;   // the line of logo.png (2494 x 1210) that TWIN stands on (Twin/Logo.cs)
        readonly Bitmap upper, lower; readonly int left, top, line; readonly float u;
        public Glass()
        {
            Text = Name; FormBorderStyle = FormBorderStyle.None; StartPosition = FormStartPosition.Manual; ShowInTaskbar = true;
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch (Exception) { }
            var area = Screen.PrimaryScreen.WorkingArea; int w = Math.Min(area.Width * 6 / 10, Math.Max(480, area.Height * 7 / 10)); u = w / 1010f;   // pixels of the title, where the logo is 1010 wide
            using (var s = Part("logo")) using (var logo = new Bitmap(s))
            {
                int seam = Cut * logo.Height / 1210, h = w * logo.Height / logo.Width, over = h * seam / logo.Height;
                upper = Piece(logo, new Rectangle(0, 0, logo.Width, seam), w, over); lower = Piece(logo, new Rectangle(0, seam, logo.Width, logo.Height - seam), w, h - over); Sink(lower, h);
            }
            left = w / 5; top = (int)(24 * u); line = top + upper.Height; Size = new Size(w + 2 * left, line + lower.Height + (int)(40 * u)); Location = new Point(area.X + (area.Width - Width) / 2, area.Y + (area.Height - Height) / 2);
        }
        static Bitmap Piece(Bitmap from, Rectangle part, int w, int h)
        {
            var b = new Bitmap(w, h, PixelFormat.Format32bppPArgb);
            using (var g = Graphics.FromImage(b)) using (var edge = new ImageAttributes()) { g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.PixelOffsetMode = PixelOffsetMode.HighQuality; edge.SetWrapMode(WrapMode.TileFlipXY); g.DrawImage(from, new Rectangle(0, 0, w, h), part.X, part.Y, part.Width, part.Height, GraphicsUnit.Pixel, edge); }
            return b;
        }
        /// <summary>HORIZONS has the colour of the water that it lies in, darker with the depth (game/Twin/logo.gdshader).</summary>
        static void Sink(Bitmap b, float whole)
        {
            var d = b.LockBits(new Rectangle(0, 0, b.Width, b.Height), ImageLockMode.ReadWrite, PixelFormat.Format32bppPArgb); var row = new byte[d.Stride];
            for (int y = 0; y < b.Height; y++)
            {
                double deep = Math.Pow(1 - Math.Min(y * 572.0 / whole * 0.0008, 0.35) / 0.78, 1 / 2.2); IntPtr at = new IntPtr(d.Scan0.ToInt64() + (long)y * d.Stride); Marshal.Copy(at, row, 0, row.Length);
                for (int x = 0; x < b.Width * 4; x += 4) { row[x] = (byte)(row[x] * deep); row[x + 1] = (byte)(row[x + 1] * 0.80 * deep); row[x + 2] = (byte)(row[x + 2] * 0.86 * deep); }
                Marshal.Copy(row, 0, at, row.Length);
            }
            b.UnlockBits(d);
        }
        /// <summary>The line is water: the same swell as on the title (horizon.gdshader).</summary>
        static double Swell(double x, double c) { return (Math.Sin(x * 0.0042 + c * 0.55) * 6 + Math.Sin(x * 0.0097 - c * 0.83 + 1.7) * 3.6 + Math.Sin(x * 0.021 + c * 1.31 + Math.Sin(x * 0.003 - c * 0.4) * 2) * 1.9 + Math.Sin(x * 0.052 - c * 2.1) * 0.7) * (0.70 + 0.30 * Math.Sin(x * 0.0017 - c * 0.23)) * 0.6; }
        PointF[] Line(float from, float to, double c) { int n = Math.Max(2, (int)((to - from) / 6)); var p = new PointF[n + 1]; for (int i = 0; i <= n; i++) { float x = from + (to - from) * i / n; p[i] = new PointF(x, line + (float)Swell((x - Width / 2f) / u, c) * u); } return p; }

        /// <summary>The look of the title: TWIN stands on the line, HORIZONS floats in the water under it, and the line is the bar, lit from its middle outward.</summary>
        public Bitmap Picture(int now, double c)
        {
            var b = new Bitmap(Width, Height, PixelFormat.Format32bppPArgb); float mid = Width / 2f, half = (mid - 14 * u) * Math.Min(now, 1000) / 1000f;
            using (var g = Graphics.FromImage(b)) { g.SmoothingMode = SmoothingMode.AntiAlias; Mist(g, mid, 1); g.DrawImageUnscaled(upper, left, top); }
            Float(b, c);
            using (var g = Graphics.FromImage(b))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                using (var ends = new LinearGradientBrush(new RectangleF(0, 0, Width, 1), Color.Black, Color.Black, 0f))
                {
                    var blend = new ColorBlend(4); blend.Positions = new[] { 0f, 0.12f, 0.88f, 1f }; var rest = Color.FromArgb(150, 134, 104, 214); blend.Colors = new[] { Color.FromArgb(0, rest), rest, rest, Color.FromArgb(0, rest) }; ends.InterpolationColors = blend;
                    using (var pen = new Pen(ends, Math.Max(1.5f, 2.4f * u))) g.DrawLines(pen, Line(0, Width, c));
                }
                if (half > 2)
                {
                    var lit = Line(mid - half, mid + half, c); foreach (var ring in new[] { new[] { 40f, 14f }, new[] { 30f, 18f }, new[] { 21f, 26f }, new[] { 14f, 46f }, new[] { 8.5f, 110f } }) using (var pen = new Pen(Color.FromArgb((int)ring[1], 150, 104, 255), ring[0] * u)) { pen.StartCap = pen.EndCap = LineCap.Round; g.DrawLines(pen, lit); }
                    using (var pen = new Pen(Color.FromArgb(255, 250, 244, 255), Math.Max(2.5f, 4.6f * u))) { pen.StartCap = pen.EndCap = LineCap.Round; g.DrawLines(pen, lit); }
                    if (now < 1000) foreach (var at in new[] { lit[0], lit[lit.Length - 1] }) { Glow(g, at, 58 * u, 26 * u, Color.FromArgb(170, 168, 120, 255)); Glow(g, at, 26 * u, 13 * u, Color.FromArgb(255, 255, 246, 252)); }
                }
            }
            return b;
        }
        static void Glow(Graphics g, PointF at, float w, float h, Color c)
        {
            using (var p = new GraphicsPath()) { p.AddEllipse(at.X - w, at.Y - h, 2 * w, 2 * h); using (var b = new PathGradientBrush(p)) { b.CenterColor = c; b.SurroundColors = new[] { Color.FromArgb(0, 150, 104, 255) }; g.FillPath(b, p); } }
        }
        /// <summary>The violet light in the air over the water.</summary>
        void Mist(Graphics g, float mid, float strong)
        {
            using (var p = new GraphicsPath())
            {
                float high = 120 * u; p.AddEllipse(0, line - high, Width, 2 * high);
                using (var air = new PathGradientBrush(p)) { air.CenterColor = Color.FromArgb((int)(150 * strong), 96, 62, 210); air.SurroundColors = new[] { Color.FromArgb(0, 96, 62, 210) }; air.FocusScales = new PointF(0.55f, 0.05f); g.FillPath(air, p); }
            }
        }
        /// <summary>HORIZONS in the water: every row goes its own way, and fine light lines run over it.</summary>
        void Float(Bitmap to, double c)
        {
            var from = lower.LockBits(new Rectangle(0, 0, lower.Width, lower.Height), ImageLockMode.ReadOnly, PixelFormat.Format32bppPArgb); var d = to.LockBits(new Rectangle(0, 0, to.Width, to.Height), ImageLockMode.ReadWrite, PixelFormat.Format32bppPArgb);
            var a = new byte[from.Stride]; var b = new byte[d.Stride];
            for (int y = 0; y < lower.Height + (int)(6 * u) && line + y < to.Height; y++)
            {
                double deep = y / u, wave = Math.Sin(deep * 0.11 - c * 2.1) * (1.2 + deep * 0.016) + Math.Sin(deep * 0.043 + c * 1.3) * (1.0 + deep * 0.012), lift = Math.Sin(deep * 0.05 + c * 1.7) * 1.4; int row = Math.Max(0, (int)Math.Round(y + lift * u)); if (row >= lower.Height) continue;
                int shift = left + (int)Math.Round(wave * 1.25 * u); IntPtr at = new IntPtr(d.Scan0.ToInt64() + (long)(line + y) * d.Stride); Marshal.Copy(new IntPtr(from.Scan0.ToInt64() + (long)row * from.Stride), a, 0, a.Length); Marshal.Copy(at, b, 0, b.Length);
                for (int x = 0; x < lower.Width; x++)
                {
                    int alpha = a[x * 4 + 3], o = (x + shift) * 4; if (alpha == 0 || o < 0 || o + 3 >= b.Length) continue;
                    double s = Math.Sin(deep * 0.35 - c * 1.5 + Math.Sin(x / u * 0.01 + c) * 3); int streak = s > 0.9 ? (int)((s - 0.9) * 520 * Math.Exp(-deep * 0.006)) * alpha / 255 : 0;
                    for (int k = 0; k < 4; k++) b[o + k] = (byte)Math.Min(k == 3 ? 255 : Math.Max(alpha, (int)b[o + 3]), a[x * 4 + k] + (k == 3 ? 0 : streak) + b[o + k] * (255 - alpha) / 255);
                }
                Marshal.Copy(b, 0, at, b.Length);
            }
            lower.UnlockBits(from); to.UnlockBits(d);
        }

        protected override CreateParams CreateParams { get { var c = base.CreateParams; c.ExStyle |= 0x80000; return c; } }   // WS_EX_LAYERED
        readonly Stopwatch time = Stopwatch.StartNew();
        public bool Put(int now)
        {
            using (var b = Picture(now, time.Elapsed.TotalSeconds))
            {
                IntPtr screen = GetDC(IntPtr.Zero), dc = CreateCompatibleDC(screen), bits = b.GetHbitmap(Color.FromArgb(0)), old = SelectObject(dc, bits);
                try { var at = new Spot { X = Left, Y = Top }; var size = new Spot { X = Width, Y = Height }; var from = new Spot(); var blend = new Blend { Alpha = 255, Format = 1 }; return UpdateLayeredWindow(Handle, screen, ref at, ref size, dc, ref from, 0, ref blend, 2); }
                finally { SelectObject(dc, old); DeleteObject(bits); DeleteDC(dc); ReleaseDC(IntPtr.Zero, screen); }
            }
        }
        [StructLayout(LayoutKind.Sequential)] struct Spot { public int X, Y; }
        [StructLayout(LayoutKind.Sequential, Pack = 1)] struct Blend { public byte Op, Flags, Alpha, Format; }
        [DllImport("user32.dll")] static extern bool UpdateLayeredWindow(IntPtr window, IntPtr screen, ref Spot at, ref Spot size, IntPtr source, ref Spot from, int key, ref Blend blend, int flags);
        [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr window);
        [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr window, IntPtr dc);
        [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr what);
        [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr what);
    }
}
