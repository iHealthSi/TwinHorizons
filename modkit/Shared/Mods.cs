// Mods: files that count in place of the game's own, which stay as they are. The game reads them, and the modding tools write them (modkit/ compiles this file too), so it knows nothing else of the program.
//
//   mods/<name>/mod.json      {"format":1,"name":"...","version":"1.0","author":"...","about":"..."}
//   mods/<name>/text.json     {"next":{"<key>":"<text>"},"first":{"<table>/<key>":"<text>"}}     next = NEXT HORIZON (lang.json), first = FIRST HORIZON (setting/language)
//   mods/<name>/files/...     the same locations as in the installed data folder
//   mods/mods.json            {"order":["<name>",...],"off":["<name>",...]}     of two mods with the same file the later one counts
//
// Players get mods from strangers. So a mod holds only data (Kinds): no program and no script, and no path that leaves its folder.
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;

namespace TwinHorizons.ToolData
{
    public static class Mods
    {
        public const int Format = 1;
        public const long LargestFile = 512L << 20, Largest = 4L << 30;
        public const int MostFiles = 50000;
        public static string[] Roots { get; private set; } = { "assets-converted/" };

        public static void UseClassicRoot(string folder) => Roots = new[] { "assets-converted/", folder + "/" };
        public static readonly HashSet<string> Kinds = new(StringComparer.OrdinalIgnoreCase) { ".json", ".txt", ".xml", ".png", ".jpg", ".ogg", ".ogv", ".mp4", ".moc3", ".bin", ".ttf", ".bytes" };

        public sealed class Mod
        {
            public string Id, Folder, Name, Version = "", Author = "", About = "";
            /// <summary>Why the game leaves it out, or null.</summary>
            public string Problem;
            public bool On;
            /// <summary>Place in the data folder, with "/": the file.</summary>
            public readonly Dictionary<string, string> Files = new(StringComparer.OrdinalIgnoreCase);
            public Dictionary<string, string> Next = new(), First = new();
            /// <summary>Files that a mod may not hold; they are not used.</summary>
            public readonly List<string> Refused = new();
        }

        /// <summary>All mods of the folder, in their order, those that are off too.</summary>
        public static IReadOnlyList<Mod> All { get; private set; } = Array.Empty<Mod>();
        public static string Folder { get; private set; }
        /// <summary>The texts of NEXT HORIZON that count.</summary>
        public static IReadOnlyDictionary<string, string> Texts => texts;

        private static Dictionary<string, string> files = new(StringComparer.OrdinalIgnoreCase), texts = new();
        private static Dictionary<string, Dictionary<string, string>> tables = new(StringComparer.OrdinalIgnoreCase);
        private static (string At, string Rel)[] roots = Array.Empty<(string, string)>();

        /// <param name="mods">the folder of the mods; null: none</param>
        /// <param name="data">the folder with assets-converted</param>
        /// <param name="first">the folder of FIRST HORIZON's files</param>
        public static void Open(string mods, string data, string first)
        {
            Folder = mods;
            All = mods == null ? Array.Empty<Mod>() : Read(mods);
            var (f, t, b) = (new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase), new Dictionary<string, string>(), new Dictionary<string, Dictionary<string, string>>(StringComparer.OrdinalIgnoreCase));
            foreach (var m in All.Where(m => m.On && m.Problem == null))
            {
                foreach (var (k, v) in m.Files) f[k] = v;
                foreach (var (k, v) in m.Next) t[k] = v;
                foreach (var (k, v) in m.First)
                {
                    int cut = k.LastIndexOf('/');
                    if (cut <= 0) continue;
                    if (!b.TryGetValue(k[..cut], out var rows)) b[k[..cut]] = rows = new(StringComparer.Ordinal);
                    rows[k[(cut + 1)..]] = v;
                }
            }
            roots = new[] { (Whole(Path.Combine(data, "assets-converted")), "assets-converted"), (Whole(first), Path.GetFileName(first)) };
            (files, texts, tables) = (f, t, b);
        }

        private static string Whole(string path) => Path.GetFullPath(path).Replace('\\', '/').TrimEnd('/');

        /// <summary>The file that counts for this one of the game: a mod's, or the same.</summary>
        public static string At(string file)
        {
            if (files.Count == 0 || file == null) return file;
            return Place(file) is { } rel && files.TryGetValue(rel, out string own) ? own : file;
        }

        private static string Place(string file)
        {
            string p = file.Replace('\\', '/');
            if (!Path.IsPathRooted(file) || p.Contains("/../", StringComparison.Ordinal) || p.Contains("//", StringComparison.Ordinal)) p = Whole(file);
            foreach (var (at, rel) in roots)
                if (p.Length > at.Length && p[at.Length] == '/' && p.StartsWith(at, StringComparison.OrdinalIgnoreCase)) return rel + p[at.Length..];
            return null;
        }

        /// <summary>What mods add to or replace in a folder of the game: the path below it, and the file.</summary>
        public static IEnumerable<(string Rel, string File)> Below(string folder)
        {
            if (files.Count == 0 || Place(Path.Combine(folder, "x")) is not { } probe) return Array.Empty<(string, string)>();
            string stem = probe[..^1];
            return files.Where(f => f.Key.StartsWith(stem, StringComparison.OrdinalIgnoreCase)).Select(f => (f.Key[stem.Length..], f.Value)).ToList();
        }

        /// <summary>A text table of FIRST HORIZON ("language/talk") with the texts of the mods in the column that the game shows. It is named "Chinese" and holds our English.</summary>
        public static string Table(string name, string text)
        {
            name = name.Replace('\\', '/');
            if (tables.Count == 0 || !tables.TryGetValue(name.StartsWith("language/", StringComparison.OrdinalIgnoreCase) ? name["language/".Length..] : name, out var rows)) return text;
            return Merge(text, rows);
        }

        public static string Merge(string text, IReadOnlyDictionary<string, string> rows)
        {
            var lines = text.Split('\n');
            int column = -1;
            for (int i = 0; i < lines.Length; i++)
            {
                bool cr = lines[i].EndsWith('\r');
                var cells = (cr ? lines[i][..^1] : lines[i]).Split('\t');
                if (column < 0) { column = Array.FindIndex(cells, c => c.Trim() == "Chinese"); continue; }
                if (cells.Length <= column || !rows.TryGetValue(cells[0].Trim().TrimStart('\ufeff'), out string own)) continue;
                cells[column] = own.Replace('\t', ' ').Replace("\r", "").Replace("\n", "\\n");
                lines[i] = string.Join('\t', cells) + (cr ? "\r" : "");
            }
            return string.Join('\n', lines);
        }

        // ---- the folder ----

        private static List<string> Names(JsonElement e, string part) =>
            e.ValueKind == JsonValueKind.Object && e.TryGetProperty(part, out var v) && v.ValueKind == JsonValueKind.Array ? v.EnumerateArray().Where(x => x.ValueKind == JsonValueKind.String).Select(x => x.GetString()).ToList() : new();

        private static (List<string> Order, HashSet<string> Off) Choice(string mods)
        {
            try
            {
                using var d = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(mods, "mods.json")));
                return (Names(d.RootElement, "order"), Names(d.RootElement, "off").ToHashSet(StringComparer.OrdinalIgnoreCase));
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { return (new(), new(StringComparer.OrdinalIgnoreCase)); }
        }

        public static List<Mod> Read(string mods)
        {
            if (!Directory.Exists(mods)) return new();
            var (order, off) = Choice(mods);
            var all = new List<Mod>();
            foreach (var d in new DirectoryInfo(mods).GetDirectories().Where(d => !d.Name.StartsWith('.') && !Link(d)))
            {
                var m = One(d.FullName);
                m.On = !off.Contains(m.Id);
                all.Add(m);
            }
            int Rank(Mod m) { int i = order.FindIndex(o => string.Equals(o, m.Id, StringComparison.OrdinalIgnoreCase)); return i < 0 ? int.MaxValue : i; }
            return all.OrderBy(Rank).ThenBy(m => m.Id, StringComparer.OrdinalIgnoreCase).ToList();
        }

        private static bool Link(FileSystemInfo f) => (f.Attributes & FileAttributes.ReparsePoint) != 0;

        /// <summary>One mod. It never throws: a mod with a fault says so and is left out.</summary>
        public static Mod One(string folder)
        {
            var m = new Mod { Folder = folder, Id = Path.GetFileName(folder.TrimEnd('/', '\\')) };
            m.Name = m.Id;
            try
            {
                string about = Path.Combine(folder, "mod.json"), text = Path.Combine(folder, "text.json"), own = Path.Combine(folder, "files");
                if (!File.Exists(about)) { m.Problem = "it has no mod.json"; return m; }
                using (var d = JsonDocument.Parse(File.ReadAllBytes(about)))
                {
                    string Word(string part) => d.RootElement.TryGetProperty(part, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : "";
                    if (Word("name") is { Length: > 0 } n) m.Name = n;
                    (m.Version, m.Author, m.About) = (Word("version"), Word("author"), Word("about"));
                    if (!d.RootElement.TryGetProperty("format", out var f) || !f.TryGetInt32(out int format)) { m.Problem = "mod.json names no format"; return m; }
                    if (format > Format) { m.Problem = "it is made for a newer version of the game"; return m; }
                }
                if (File.Exists(text))
                    using (var d = JsonDocument.Parse(File.ReadAllBytes(text)))
                    {
                        Dictionary<string, string> Part(string part) => d.RootElement.TryGetProperty(part, out var v) && v.ValueKind == JsonValueKind.Object
                            ? v.EnumerateObject().Where(p => p.Value.ValueKind == JsonValueKind.String).GroupBy(p => p.Name).ToDictionary(p => p.Key, p => p.Last().Value.GetString()) : new();
                        (m.Next, m.First) = (Part("next"), Part("first"));
                    }
                if (Directory.Exists(own)) Walk(m, new DirectoryInfo(own), "");
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException or InvalidOperationException) { m.Problem = "it cannot be read: " + e.Message; }
            return m;
        }

        private static void Walk(Mod m, DirectoryInfo at, string rel)
        {
            foreach (var f in at.EnumerateFileSystemInfos())
            {
                if (Link(f)) { m.Refused.Add(rel + f.Name); continue; }
                if (f is DirectoryInfo d) { Walk(m, d, rel + f.Name + "/"); continue; }
                if (Allowed(rel + f.Name)) m.Files[rel + f.Name] = f.FullName; else m.Refused.Add(rel + f.Name);
            }
        }

        /// <summary>Whether a mod may hold a file for this place.</summary>
        public static bool Allowed(string rel) =>
            Kinds.Contains(Path.GetExtension(rel)) && Roots.Any(r => rel.StartsWith(r, StringComparison.OrdinalIgnoreCase)) && !rel.Contains('\\') && !rel.Contains(':') && rel.Split('/').All(p => p is not ("" or "." or ".."));

        // ---- changes ----

        public static readonly JsonSerializerOptions Nice = new() { WriteIndented = true, Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

        /// <summary>Order and which are off, as they stand in the list.</summary>
        public static void Keep(string mods, IEnumerable<Mod> all)
        {
            var list = all.ToList();
            Directory.CreateDirectory(mods);
            Write(Path.Combine(mods, "mods.json"), JsonSerializer.SerializeToUtf8Bytes(new { order = list.Select(m => m.Id), off = list.Where(m => !m.On).Select(m => m.Id) }, Nice));
        }

        public static void Write(string file, byte[] what)
        {
            string part = file + ".new";
            File.WriteAllBytes(part, what);
            File.Move(part, file, true);
        }

        /// <summary>A folder name for a mod: small letters, digits and dashes.</summary>
        public static string IdOf(string name)
        {
            var s = new StringBuilder();
            foreach (char c in name.Normalize(NormalizationForm.FormD).ToLowerInvariant())
                if (c is >= 'a' and <= 'z' or >= '0' and <= '9') s.Append(c);
                else if (s.Length > 0 && s[^1] != '-' && !char.IsControl(c) && char.GetUnicodeCategory(c) != System.Globalization.UnicodeCategory.NonSpacingMark) s.Append('-');
            string id = s.ToString().Trim('-');
            if (id.Length > 60) id = id[..60].Trim('-');
            return id is "" or "con" or "nul" or "prn" or "aux" ? "mod" + (id == "" ? "" : "-" + id) : id;
        }

        /// <summary>Unpacks a mod from a zip file into the folder of the mods; one with the same name is replaced. Throws InvalidDataException with words for the player.</summary>
        public static Mod Install(string zip, string mods)
        {
            Directory.CreateDirectory(mods);
            string part = Path.Combine(mods, ".new-" + Guid.NewGuid().ToString("N")[..8]);
            try
            {
                using (var z = Open(zip))
                {
                    var about = z.Entries.Where(e => e.Name == "mod.json").OrderBy(e => e.FullName.Length).FirstOrDefault() ?? throw new InvalidDataException("This is no mod: it has no mod.json.");
                    string stem = about.FullName.Replace('\\', '/')[..^"mod.json".Length];
                    var list = z.Entries.Where(e => e.Name != "").Select(e => (Entry: e, Name: e.FullName.Replace('\\', '/'))).Where(e => e.Name.StartsWith(stem, StringComparison.Ordinal)).Select(e => (e.Entry, Rel: e.Name[stem.Length..])).ToList();
                    if (list.Count > MostFiles) throw new InvalidDataException("This mod has too many files.");
                    long all = 0;
                    foreach (var (e, rel) in list)
                    {
                        bool own = rel.StartsWith("files/", StringComparison.Ordinal);
                        if (own ? !Allowed(rel["files/".Length..]) : rel is not ("mod.json" or "text.json")) { if (own) throw new InvalidDataException("This mod holds a file that is not allowed: " + rel); continue; }
                        string to = Path.GetFullPath(Path.Combine(part, rel));
                        if (!to.StartsWith(Path.GetFullPath(part) + Path.DirectorySeparatorChar, StringComparison.Ordinal)) throw new InvalidDataException("This mod holds a wrong path.");
                        Directory.CreateDirectory(Path.GetDirectoryName(to));
                        // The size in the zip can lie: what comes out is counted.
                        using var from = e.Open(); using var into = new FileStream(to, FileMode.CreateNew);
                        var b = new byte[1 << 16]; long size = 0;
                        for (int n; (n = from.Read(b)) > 0; into.Write(b, 0, n)) if ((size += n) > LargestFile || (all += n) > Largest) throw new InvalidDataException("This mod is too large.");
                    }
                }
                var made = One(part);
                if (made.Problem != null) throw new InvalidDataException("This mod cannot be used: " + made.Problem + ".");
                string id = IdOf(made.Name == made.Id ? Path.GetFileNameWithoutExtension(zip) : made.Name), at = Path.Combine(mods, id), old = Path.Combine(mods, ".old-" + id);
                if (Directory.Exists(old)) Directory.Delete(old, true);
                if (Directory.Exists(at)) Directory.Move(at, old);
                try { Directory.Move(part, at); } catch { if (Directory.Exists(old) && !Directory.Exists(at)) Directory.Move(old, at); throw; }
                if (Directory.Exists(old)) Directory.Delete(old, true);
                return One(at);
            }
            finally { try { if (Directory.Exists(part)) Directory.Delete(part, true); } catch (Exception e) when (e is IOException or UnauthorizedAccessException) { } }
        }

        private static ZipArchive Open(string zip)
        {
            try { return ZipFile.OpenRead(zip); } catch (InvalidDataException) { throw new InvalidDataException("This is no zip file, or it is damaged."); }
        }

        /// <summary>Packs a mod for others.</summary>
        public static void Pack(Mod m, string zip)
        {
            string part = zip + ".new";
            using (var z = new ZipArchive(new FileStream(part, FileMode.Create), ZipArchiveMode.Create))
            {
                foreach (string name in new[] { "mod.json", "text.json" }) if (File.Exists(Path.Combine(m.Folder, name))) z.CreateEntryFromFile(Path.Combine(m.Folder, name), name);
                foreach (var (rel, file) in m.Files.OrderBy(f => f.Key, StringComparer.Ordinal)) z.CreateEntryFromFile(file, "files/" + rel);
            }
            File.Move(part, zip, true);
        }
    }
}
