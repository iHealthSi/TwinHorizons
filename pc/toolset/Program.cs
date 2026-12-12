namespace ThToolset;

static class Program
{
    /// <summary>
    /// TwinHorizons-Toolset.exe [--root &lt;repository folder&gt;] [--config &lt;toolset.json&gt;]
    /// Default root: the first folder above the exe that holds pc\toolset\toolset.json.
    /// Default config: &lt;root&gt;\pc\toolset\toolset.json, plus toolset.local.json next to it when it exists.
    /// </summary>
    [STAThread]
    static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        string? root = null, config = null;
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--root" && i + 1 < args.Length) root = args[++i];
            else if (args[i] == "--config" && i + 1 < args.Length) config = args[++i];
        }
        root ??= FindRoot(AppContext.BaseDirectory) ?? FindRoot(Environment.CurrentDirectory);
        if (root == null)
        {
            MessageBox.Show("The repository folder (with pc\\toolset\\toolset.json) was not found above " + AppContext.BaseDirectory +
                            ".\nStart the app with --root <repository folder>.", "Twin Horizons Toolset", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }
        root = Path.GetFullPath(root);
        config ??= Path.Combine(root, "pc", "toolset", "toolset.json");
        Application.Run(new MainForm(root, Path.GetFullPath(config)));
    }

    static string? FindRoot(string start)
    {
        for (var d = new DirectoryInfo(start); d != null; d = d.Parent)
            if (File.Exists(Path.Combine(d.FullName, "pc", "toolset", "toolset.json")))
                return d.FullName;
        return null;
    }
}
