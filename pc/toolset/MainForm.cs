using System.Diagnostics;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace ThToolset;

/// <summary>
/// One tab per tool of toolset.json. The tool keeps its own UI: a tool with a page (Url) shows that page in the tab
/// once it answers; a console tool shows its console output. The app only starts and stops the tools.
/// </summary>
public sealed class MainForm : Form
{
    readonly string root;
    readonly string configPath;
    string python = "python", foundPython = "python";
    readonly TabControl tabs = new() { Dock = DockStyle.Fill, Padding = new Point(14, 5) };
    readonly List<ToolTab> toolTabs = new();
    Task<CoreWebView2Environment>? webEnv;
    bool pythonReady;
    readonly Label looking = new() { Text = "Looking for Python…", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter, ForeColor = SystemColors.GrayText };

    public MainForm(string root, string configPath)
    {
        this.root = root;
        this.configPath = configPath;
        Text = "Twin Horizons Toolset";
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Segoe UI", 9.75f);
        Size = new Size(LogicalToDeviceUnits(1400), LogicalToDeviceUnits(900));

        var menu = new MenuStrip();
        var list = new ToolStripMenuItem("Tools");
        list.DropDownItems.Add("Reload toolset.json", null, (_, _) => Reload());
        list.DropDownItems.Add("Edit toolset.json", null, (_, _) => Shell(configPath));
        list.DropDownItems.Add("Edit toolset.local.json (your own tools, game folder)", null, (_, _) => EditLocal());
        list.DropDownItems.Add(new ToolStripSeparator());
        list.DropDownItems.Add("Open the repository folder", null, (_, _) => Shell(root));
        menu.Items.Add(list);
        MainMenuStrip = menu;
        Controls.Add(looking);
        Controls.Add(tabs);
        Controls.Add(menu);

        tabs.SelectedIndexChanged += (_, _) => (tabs.SelectedTab?.Tag as ToolTab)?.Shown();
        FormClosing += OnClosing;
        Load += async (_, _) =>
        {
            tabs.Visible = false;
            try { await FindPython(); }
            finally
            {
                pythonReady = true;
                Controls.Remove(looking);
                tabs.Visible = true;
                Reload();
            }
        };
    }

    public string Root => root;
    public string Python => python;
    /// <summary>The game folder from the tool list (TH_GAME for every tool), or null.</summary>
    public string? Game { get; private set; }
    /// <summary>The environment of every tool from the tool list (expanded).</summary>
    public Dictionary<string, string> CommonEnv { get; private set; } = new();

    /// <summary>One WebView2 profile for all tabs, next to the exe (webview2).</summary>
    // A failed start is not kept: the next page tries again.
    public Task<CoreWebView2Environment> WebEnvironment() => webEnv is { IsFaulted: true } or { IsCanceled: true } ? (webEnv = CreateWebEnvironment()) : webEnv ??= CreateWebEnvironment();

    async Task<CoreWebView2Environment> CreateWebEnvironment()
    {
        // The tools are portable: the profile stays in the app's folder, never in %APPDATA% or %LOCALAPPDATA%.
        string dir = Path.Combine(AppContext.BaseDirectory, "webview2");
        try
        {
            Directory.CreateDirectory(dir);
            string probe = Path.Combine(dir, ".write-test");
            File.WriteAllText(probe, "");
            File.Delete(probe);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            throw new WritableFolderException($"The toolset needs a writable folder: its browser profile is kept in {dir}, which cannot be written ({e.Message}). Move the toolset to a folder you can write to.");
        }
        return await CoreWebView2Environment.CreateAsync(null, dir);
    }

    async Task FindPython()
    {
        // Same rule as the .cmd launchers: py -3, else python; 3.10 or newer. Off the UI thread: a stalled py or python must not freeze the window.
        foreach (var (exe, pre) in new[] { ("py", new[] { "-3" }), ("python", Array.Empty<string>()) })
        {
            try
            {
                var (code, stdout) = await Task.Run(() => ToolRun.Capture(exe, pre.Concat(new[] { "-c", "import sys;print(sys.executable if sys.version_info>=(3,10) else '')" }), root, 15000));
                string path = stdout.Trim();
                if (code == 0 && path.Length > 0 && File.Exists(path)) { python = foundPython = path; return; }
            }
            catch { }
        }
    }

    void Reload()
    {
        if (!pythonReady) return;
        var running = toolTabs.Where(t => t.Running).ToList();
        if (running.Count > 0)
        {
            MessageBox.Show(this, "Stop these tools first:\n" + string.Join("\n", running.Select(t => t.Def.Title)), Text);
            return;
        }
        ToolConfig config;
        try { config = ToolConfig.Load(configPath); }
        catch (Exception e)
        {
            MessageBox.Show(this, $"Could not read {configPath}:\n{e.Message}", Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }
        python = string.IsNullOrWhiteSpace(config.Python) ? foundPython : Placeholders.Expand(config.Python, root, foundPython);
        Game = string.IsNullOrWhiteSpace(config.Game) ? null : Path.GetFullPath(Placeholders.Expand(config.Game, root, python), root);
        CommonEnv = (config.Env ?? new()).ToDictionary(kv => kv.Key, kv => Placeholders.Expand(kv.Value, root, python));
        int selected = Math.Max(0, tabs.SelectedIndex);
        foreach (var t in toolTabs) t.Dispose();
        toolTabs.Clear();
        tabs.TabPages.Clear();
        foreach (var def in config.Tools)
        {
            var tab = new ToolTab(this, def);
            var page = new TabPage(def.Title) { Tag = tab };
            page.Controls.Add(tab);
            tabs.TabPages.Add(page);
            toolTabs.Add(tab);
        }
        if (tabs.TabCount > 0)
        {
            tabs.SelectedIndex = Math.Min(selected, tabs.TabCount - 1);
            (tabs.SelectedTab?.Tag as ToolTab)?.Shown();
        }
    }

    void OnClosing(object? sender, FormClosingEventArgs e)
    {
        var running = toolTabs.Where(t => t.Running).ToList();
        if (running.Count == 0) return;
        if (MessageBox.Show(this, "These tools still run:\n\n" + string.Join("\n", running.Select(t => t.Def.Title)) +
                "\n\nStop them and close?", Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
        {
            e.Cancel = true;
            return;
        }
        foreach (var t in running) t.Stop();
    }

    /// <summary>Opens an absolute http or https address in the default browser; any other text is ignored.</summary>
    public void OpenWebUrl(string raw)
    {
        if (!Uri.TryCreate(raw, UriKind.Absolute, out var u) || (u.Scheme != Uri.UriSchemeHttp && u.Scheme != Uri.UriSchemeHttps)) return;
        Shell(u.AbsoluteUri);
    }

    /// <summary>For the local menu commands only (a file or folder of the toolset). Never pass text from the log or a page.</summary>
    public void Shell(string target)
    {
        try { Process.Start(new ProcessStartInfo(target) { UseShellExecute = true }); }
        catch (Exception e) { MessageBox.Show(this, $"Could not open {target}:\n{e.Message}", Text); }
    }

    /// <summary>Opens toolset.local.json; makes a starter file first when there is none.</summary>
    void EditLocal()
    {
        string local = ToolConfig.LocalPath(configPath);
        if (!File.Exists(local))
            File.WriteAllText(local, "// Your own additions to toolset.json (not in git). \"game\": your game folder (th_unpack.py --out).\n" +
                                     "{\n  \"game\": \"\",\n  \"tools\": [\n  ]\n}\n");
        Shell(local);
    }
}

/// <summary>The content of one tab: a thin bar, then the tool's page or its console output.</summary>
sealed class ToolTab : Panel
{
    static readonly HttpClient Http = new() { Timeout = TimeSpan.FromSeconds(2) };

    public ToolDef Def { get; }
    readonly MainForm main;
    readonly ToolRun run = new();
    readonly RichTextBox log;
    readonly WebView2? web;
    readonly Label state = new() { AutoSize = true, ForeColor = SystemColors.GrayText };
    readonly Button startStop = new() { AutoSize = true };
    readonly Button toggle = new() { Text = "Show log", AutoSize = true };
    readonly TextBox? argsBox;
    bool everShown, pageShown, outside;
    int generation;

    public bool Running => run.Running;

    public ToolTab(MainForm main, ToolDef def)
    {
        this.main = main;
        Def = def;
        Dock = DockStyle.Fill;

        log = new RichTextBox
        {
            Dock = DockStyle.Fill, ReadOnly = true, WordWrap = true, DetectUrls = true, BorderStyle = BorderStyle.None,
            Font = new Font("Consolas", 10f), BackColor = Color.FromArgb(30, 31, 34), ForeColor = Color.FromArgb(222, 224, 228),
        };
        log.LinkClicked += (_, e) => main.OpenWebUrl(e.LinkText ?? "");

        var bar = new TableLayoutPanel { Dock = DockStyle.Top, AutoSize = true, ColumnCount = 8, Padding = new Padding(6, 4, 6, 4) };
        void Add(Control c) { c.Margin = new Padding(3, 3, 3, 3); c.Anchor = AnchorStyles.Left; bar.Controls.Add(c); }

        if (def.IsWeb)
        {
            web = new WebView2 { Dock = DockStyle.Fill, Visible = false };
            startStop.Click += (_, _) => { if (run.Running) Stop(); else Start(); };
            var reload = new Button { Text = "Reload", AutoSize = true };
            reload.Click += (_, _) => { if (pageShown) web.Reload(); };
            var browser = new Button { Text = "Open in browser", AutoSize = true };
            browser.Click += (_, _) => main.OpenWebUrl(def.Url!);
            toggle.Click += (_, _) => ShowPage(!web.Visible);
            Add(startStop); Add(reload); Add(browser); Add(toggle); Add(state);
            Controls.Add(web);
        }
        else
        {
            var exeLabel = new Label { Text = Path.GetFileName(Placeholders.Expand(def.Exe, main.Root, main.Python)), AutoSize = true };
            argsBox = new TextBox { Text = def.Args, Font = new Font("Consolas", 10f) };
            argsBox.KeyDown += (_, e) => { if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; if (!run.Running) Start(); } };
            startStop.Click += (_, _) => { if (run.Running) Stop(); else Start(); };
            var clear = new Button { Text = "Clear", AutoSize = true };
            clear.Click += (_, _) => log.Clear();
            bar.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            bar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            Add(exeLabel);
            Add(argsBox);
            argsBox.Anchor = AnchorStyles.Left | AnchorStyles.Right;
            Add(startStop); Add(clear); Add(state);
        }
        if (!string.IsNullOrWhiteSpace(def.Note))
        {
            var note = new Label { Text = def.Note, AutoSize = true, ForeColor = SystemColors.GrayText };
            Add(note);
        }
        Controls.Add(log);
        Controls.Add(bar);

        run.Output += line => UI(() => Write(line));
        run.Exited += (code, stopped) => UI(() =>
        {
            Write(stopped ? "[toolset] stopped" : $"[toolset] exit code {code}");
            SetState(stopped ? "Stopped" : code == 0 ? "Done" : $"Stopped with an error (exit {code})",
                stopped || code == 0 ? SystemColors.GrayText : Color.Firebrick);
            if (Def.IsWeb) ShowPage(false);
            UpdateButton();
        });
        UpdateButton();
        SetState(def.IsWeb ? "Not started" : "", SystemColors.GrayText);
    }

    /// <summary>The tab was opened: a tool with a page starts the first time.</summary>
    public void Shown()
    {
        if (everShown) return;
        everShown = true;
        if (Def.IsWeb) Start();
        else argsBox?.Focus();
    }

    async void Start()
    {
        if (run.Running) return;
        int gen = ++generation;
        string exe = Placeholders.Expand(Def.Exe, main.Root, main.Python);
        if ((exe.Contains('\\') || exe.Contains('/')) && !Path.IsPathRooted(exe)) exe = Path.Combine(main.Root, exe);
        string args = Placeholders.Expand(argsBox?.Text ?? Def.Args, main.Root, main.Python);

        if (Def.IsWeb && await Answers(Def.Url!))
        {
            // Already running (started from its .cmd or another app): show it, do not start a second one.
            outside = true;
            Write($"[toolset] {Def.Url} already answers: showing it (this app did not start it).");
            SetState("Running (started outside this app)", Color.ForestGreen);
            UpdateButton();
            ShowPage(true);
            return;
        }
        outside = false;
        if ((exe.Contains('\\') || exe.Contains('/')) && !File.Exists(exe))
        {
            Write("[toolset] not found: " + exe);
            SetState("Not found", Color.Firebrick);
            return;
        }
        if (!Def.IsWeb) log.Clear();
        Write($"[toolset] {DateTime.Now:HH:mm:ss}  > {exe} {args}");
        var env = (Def.Env ?? new()).ToDictionary(kv => kv.Key, kv => Placeholders.Expand(kv.Value, main.Root, main.Python));
        foreach (var (k, v) in main.CommonEnv) env.TryAdd(k, v);
        if (main.Game != null && !env.ContainsKey("TH_GAME")) env["TH_GAME"] = main.Game;
        try { run.Start(exe, args, main.Root, env); }
        catch (Exception e)
        {
            Write("[toolset] could not start: " + e.Message);
            SetState("Could not start", Color.Firebrick);
            return;
        }
        SetState(Def.IsWeb ? "Starting…" : "Running…", Color.DarkGoldenrod);
        UpdateButton();
        if (!Def.IsWeb) return;

        // Wait for the page, then show it.
        var until = DateTime.Now.AddMinutes(5);
        while (gen == generation && run.Running && DateTime.Now < until)
        {
            if (await Answers(Def.Url!))
            {
                SetState("Running", Color.ForestGreen);
                ShowPage(true);
                return;
            }
            await Task.Delay(500);
        }
        if (gen == generation && run.Running) SetState("Running, but " + Def.Url + " does not answer", Color.Firebrick);
    }

    public void Stop()
    {
        generation++;
        run.Stop();
    }

    static async Task<bool> Answers(string url)
    {
        try { using var r = await Http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead); return true; }
        catch { return false; }
    }

    async void ShowPage(bool page)
    {
        if (web == null) return;
        if (page)
        {
            try
            {
                if (web.CoreWebView2 == null)
                {
                    await web.EnsureCoreWebView2Async(await main.WebEnvironment());
                    // Links that open a new window go to the normal browser.
                    web.CoreWebView2!.NewWindowRequested += (_, e) => { e.Handled = true; main.OpenWebUrl(e.Uri); };
                }
                if (!pageShown) web.CoreWebView2!.Navigate(Def.Url!);
                pageShown = true;
            }
            catch (Exception e)
            {
                Write(e is WritableFolderException ? "[toolset] " + e.Message : "[toolset] could not show the page (WebView2 runtime?): " + e.Message);
                return;
            }
        }
        else if (!run.Running && !outside && pageShown)
        {
            web.CoreWebView2?.Navigate("about:blank");
            pageShown = false;
        }
        web.Visible = page;
        log.Visible = !page;
        if (page) web.BringToFront(); else log.BringToFront();
        toggle.Text = page ? "Show log" : "Show page";
        toggle.Enabled = pageShown || page;
    }

    void UpdateButton()
    {
        bool running = run.Running;
        startStop.Text = running ? "Stop" : Def.IsWeb ? "Start" : "Run";
        startStop.Enabled = !outside || running;
    }

    void SetState(string text, Color color) { state.Text = text; state.ForeColor = color; }

    void Write(string line)
    {
        if (log.TextLength > 2_000_000) log.Clear();
        log.AppendText(line + "\n");
        log.SelectionStart = log.TextLength;
        log.ScrollToCaret();
    }

    void UI(Action a) { if (IsHandleCreated && !IsDisposed) BeginInvoke(a); }

    protected override void Dispose(bool disposing)
    {
        if (disposing) web?.Dispose();
        base.Dispose(disposing);
    }
}

sealed class WritableFolderException(string message) : Exception(message);
