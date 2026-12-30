// How the game comes to a player: one data file (*.thp) and a small program that holds its card. This file is the whole format and the installer without its windows. It is compiled twice:
// into the game (DataSetup.cs and DataScreen.cs use it, on a PC and on a phone) and into the packer (tools/dist/thpack).
//
// The data file: "THP2", 8 random bytes (its number), then blocks, then the index, and at the end 32 bytes that say in plain letters what it is for ("THPV0.0.8 PC"). All files lie one after another in one long row, cut into blocks of 8 MB. Each block is packed (deflate), enciphered
// (ChaCha20, the block's number as nonce) and has its SHA-256 in the index. So a block can be checked and written alone: a stop costs one block for each lane, and an update
// unpacks only the blocks that hold a changed file.
// The card (text, "name=value" lines) lies in the small program: key, place and hash of the index, the web page that has the data file. The key is new for each data file.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace TwinHorizons.Delivery
{
    /// <summary>Trouble that the player should read as it stands.</summary>
    public class DeliveryException : Exception { public DeliveryException(string message) : base(message) { } }
    /// <summary>The file that the player chose is not the right one, or is damaged.</summary>
    public sealed class WrongFileException : DeliveryException { public WrongFileException(string message) : base(message) { } }
    public sealed class StoppedException : Exception { }
    /// <summary>Words by.</summary>
    public sealed class SpaceException : DeliveryException { public readonly long Need; public SpaceException(long need, long free) : base("Not enough free space. " + Words(need, free)) { Need = need; } public static string Words(long need, long free) { return "Needs " + Text.Size(need) + "; available " + Text.Size(free); } }

    public sealed class Entry { public string Path; public long Size, At; public byte[] Hash; }
    public sealed class Block { public long At; public int Packed, Raw; public bool Deflated; public byte[] Hash; }

    public static class Thp
    {
        public const int BlockSize = 8 << 20, Head = 12, HashSize = 16;
        /// <summary>Words by.</summary>
        public const string Unknown = "Data not recognized or corrupted.";
        public static long Up(long size, long piece) { return (size + piece - 1) / piece * piece; }
        public const int LabelSize = 32;
        /// <summary>The end of a data file: version and platform, for a player who took the wrong one.</summary>
        public static byte[] Label(string version, string platform) { var b = new byte[LabelSize]; var w = Encoding.ASCII.GetBytes("THPV" + version + (platform == "" ? "" : " " + platform)); Buffer.BlockCopy(w, 0, b, 0, Math.Min(w.Length, LabelSize)); return b; }
        public static string Label(Stream s) { if (s.Length < LabelSize) return ""; var b = new byte[LabelSize]; s.Seek(-LabelSize, SeekOrigin.End); Full(s, b, b.Length); string w = Encoding.ASCII.GetString(b); return w.StartsWith("THPV", StringComparison.Ordinal) ? w.Substring(4).TrimEnd('\0') : ""; }
        /// <summary>SHA-256 of the first n bytes. A phone has no library for it (TwinHorizons.Sha256).</summary>
        public static Func<byte[], int, byte[]> Sha;

        public static byte[] Hash(byte[] data, int count) { var h = new byte[HashSize]; Array.Copy(Sha(data, count), h, HashSize); return h; }
        public static bool Same(byte[] a, byte[] b) { if (a == null || b == null || a.Length != b.Length) return false; for (int i = 0; i < a.Length; i++) if (a[i] != b[i]) return false; return true; }
        public static string Hex(byte[] b) { return BitConverter.ToString(b).Replace("-", "").ToLowerInvariant(); }
        public static byte[] Hex(string s) { var b = new byte[s.Length / 2]; for (int i = 0; i < b.Length; i++) b[i] = Convert.ToByte(s.Substring(2 * i, 2), 16); return b; }

        /// <summary>ChaCha20 (RFC 8439). The same call enciphers and deciphers.</summary>
        public static void Cipher(byte[] key, uint number, byte[] data, int count)
        {
            unchecked
            {
                uint k0 = BitConverter.ToUInt32(key, 0), k1 = BitConverter.ToUInt32(key, 4), k2 = BitConverter.ToUInt32(key, 8), k3 = BitConverter.ToUInt32(key, 12),
                     k4 = BitConverter.ToUInt32(key, 16), k5 = BitConverter.ToUInt32(key, 20), k6 = BitConverter.ToUInt32(key, 24), k7 = BitConverter.ToUInt32(key, 28);
                var o = new uint[16]; uint counter = 0;
                for (int at = 0; at < count; at += 64, counter++)
                {
                    uint a0 = 0x61707865, a1 = 0x3320646e, a2 = 0x79622d32, a3 = 0x6b206574, b0 = k0, b1 = k1, b2 = k2, b3 = k3, c0 = k4, c1 = k5, c2 = k6, c3 = k7, d0 = counter, d1 = number, d2 = 0, d3 = 0;
                    for (int i = 0; i < 10; i++)
                    {
                        a0 += b0; d0 ^= a0; d0 = d0 << 16 | d0 >> 16; c0 += d0; b0 ^= c0; b0 = b0 << 12 | b0 >> 20; a0 += b0; d0 ^= a0; d0 = d0 << 8 | d0 >> 24; c0 += d0; b0 ^= c0; b0 = b0 << 7 | b0 >> 25;
                        a1 += b1; d1 ^= a1; d1 = d1 << 16 | d1 >> 16; c1 += d1; b1 ^= c1; b1 = b1 << 12 | b1 >> 20; a1 += b1; d1 ^= a1; d1 = d1 << 8 | d1 >> 24; c1 += d1; b1 ^= c1; b1 = b1 << 7 | b1 >> 25;
                        a2 += b2; d2 ^= a2; d2 = d2 << 16 | d2 >> 16; c2 += d2; b2 ^= c2; b2 = b2 << 12 | b2 >> 20; a2 += b2; d2 ^= a2; d2 = d2 << 8 | d2 >> 24; c2 += d2; b2 ^= c2; b2 = b2 << 7 | b2 >> 25;
                        a3 += b3; d3 ^= a3; d3 = d3 << 16 | d3 >> 16; c3 += d3; b3 ^= c3; b3 = b3 << 12 | b3 >> 20; a3 += b3; d3 ^= a3; d3 = d3 << 8 | d3 >> 24; c3 += d3; b3 ^= c3; b3 = b3 << 7 | b3 >> 25;
                        a0 += b1; d3 ^= a0; d3 = d3 << 16 | d3 >> 16; c2 += d3; b1 ^= c2; b1 = b1 << 12 | b1 >> 20; a0 += b1; d3 ^= a0; d3 = d3 << 8 | d3 >> 24; c2 += d3; b1 ^= c2; b1 = b1 << 7 | b1 >> 25;
                        a1 += b2; d0 ^= a1; d0 = d0 << 16 | d0 >> 16; c3 += d0; b2 ^= c3; b2 = b2 << 12 | b2 >> 20; a1 += b2; d0 ^= a1; d0 = d0 << 8 | d0 >> 24; c3 += d0; b2 ^= c3; b2 = b2 << 7 | b2 >> 25;
                        a2 += b3; d1 ^= a2; d1 = d1 << 16 | d1 >> 16; c0 += d1; b3 ^= c0; b3 = b3 << 12 | b3 >> 20; a2 += b3; d1 ^= a2; d1 = d1 << 8 | d1 >> 24; c0 += d1; b3 ^= c0; b3 = b3 << 7 | b3 >> 25;
                        a3 += b0; d2 ^= a3; d2 = d2 << 16 | d2 >> 16; c1 += d2; b0 ^= c1; b0 = b0 << 12 | b0 >> 20; a3 += b0; d2 ^= a3; d2 = d2 << 8 | d2 >> 24; c1 += d2; b0 ^= c1; b0 = b0 << 7 | b0 >> 25;
                    }
                    o[0] = a0 + 0x61707865; o[1] = a1 + 0x3320646e; o[2] = a2 + 0x79622d32; o[3] = a3 + 0x6b206574; o[4] = b0 + k0; o[5] = b1 + k1; o[6] = b2 + k2; o[7] = b3 + k3;
                    o[8] = c0 + k4; o[9] = c1 + k5; o[10] = c2 + k6; o[11] = c3 + k7; o[12] = d0 + counter; o[13] = d1 + number; o[14] = d2; o[15] = d3;
                    int n = Math.Min(64, count - at);
                    if (n == 64)
                        for (int i = 0, p = at; i < 16; i++, p += 4) { uint w = o[i]; data[p] ^= (byte)w; data[p + 1] ^= (byte)(w >> 8); data[p + 2] ^= (byte)(w >> 16); data[p + 3] ^= (byte)(w >> 24); }
                    else for (int i = 0; i < n; i++) data[at + i] ^= (byte)(o[i >> 2] >> 8 * (i & 3));
                }
            }
        }

        public static void Full(Stream s, byte[] to, int count)
        {
            for (int at = 0; at < count;) { int got = s.Read(to, at, count - at); if (got <= 0) throw new EndOfStreamException("the data ended too early"); at += got; }
        }
    }

    /// <summary>What the small program knows of its data file.</summary>
    public sealed class Card
    {
        public string Version = "", Pack = "", Name = "", Page = "", Platform = "", Content = ""; public byte[] Key, Number, IndexHash; public long Size, IndexAt, Unpacked; public long[] Rooms = new long[0]; public int IndexSize;

        public static Card Read(string text)
        {
            var c = new Card();
            foreach (string line in text.Split('\n'))
            {
                int eq = line.IndexOf('='); if (eq < 1) continue;
                string v = line.Substring(eq + 1).Trim();
                switch (line.Substring(0, eq).Trim())
                {
                    case "version": c.Version = v; break; case "pack": c.Pack = v; break; case "name": c.Name = v; break; case "page": c.Page = v; break; case "platform": c.Platform = v; break; case "content": c.Content = v; break; case "rooms": c.Rooms = v.Split(',').Select(N).ToArray(); break;
                    case "key": c.Key = Thp.Hex(v); break; case "number": c.Number = Thp.Hex(v); break; case "indexhash": c.IndexHash = Thp.Hex(v); break;
                    case "size": c.Size = N(v); break; case "indexat": c.IndexAt = N(v); break; case "indexsize": c.IndexSize = (int)N(v); break; case "unpacked": c.Unpacked = N(v); break;
                }
            }
            if (c.Key == null || c.Key.Length != 32 || c.Number == null || c.IndexHash == null || c.IndexSize <= 0) throw new DeliveryException("Program corrupted. Download it again.");
            return c;
        }
        /// <summary>What the game takes on a disk that gives room in pieces of so many bytes: 117,000 files of 13.7 GB are 25.7 GB on a drive with pieces of 128 KB.</summary>
        public long Room(long cluster) { int i = 0; while ((4096L << i) < cluster) i++; return Rooms.Length == 0 ? Unpacked : Rooms[Math.Min(i, Rooms.Length - 1)]; }
        private static long N(string v) { return long.Parse(v, CultureInfo.InvariantCulture); }

        public string Write()
        {
            var b = new StringBuilder();
            Action<string, object> add = (k, v) => b.Append(k).Append('=').Append(Convert.ToString(v, CultureInfo.InvariantCulture)).Append('\n');
            add("version", Version); add("platform", Platform); add("content", Content); if (Rooms.Length > 0) add("rooms", string.Join(",", Rooms)); add("pack", Pack); add("name", Name); add("size", Size); add("unpacked", Unpacked); add("number", Thp.Hex(Number)); add("key", Thp.Hex(Key));
            add("indexat", IndexAt); add("indexsize", IndexSize); add("indexhash", Thp.Hex(IndexHash)); if (Page != "") add("page", Page);
            return b.ToString();
        }
    }

    /// <summary>The list of files and blocks.</summary>
    public sealed class Contents
    {
        public Entry[] Files = new Entry[0]; public Block[] Blocks = new Block[0];

        public byte[] Write()
        {
            var m = new MemoryStream();
            using (var z = new DeflateStream(m, CompressionMode.Compress, true)) using (var w = new BinaryWriter(z, new UTF8Encoding(false)))
            {
                w.Write(Files.Length); foreach (var f in Files) { w.Write(f.Path); w.Write(f.Size); w.Write(f.Hash); }
                w.Write(Blocks.Length); foreach (var b in Blocks) { w.Write(b.At); w.Write(b.Packed); w.Write(b.Raw); w.Write(b.Deflated); w.Write(b.Hash); }
            }
            return m.ToArray();
        }

        public static Contents Read(byte[] data, int count)
        {
            var x = new Contents(); long at = 0;
            using (var z = new DeflateStream(new MemoryStream(data, 0, count), CompressionMode.Decompress)) using (var r = new BinaryReader(z, new UTF8Encoding(false)))
            {
                x.Files = new Entry[r.ReadInt32()];
                for (int i = 0; i < x.Files.Length; i++)
                {
                    var f = x.Files[i] = new Entry { Path = r.ReadString(), Size = r.ReadInt64(), At = at }; f.Hash = r.ReadBytes(Thp.HashSize); at += f.Size;
                    if (f.Path.Length == 0 || f.Path[0] == '/' || f.Path.IndexOf('\\') >= 0 || f.Path.IndexOf(':') >= 0 || f.Path.Split('/').Any(p => p == ".." || p == "." || p == "")) throw new DeliveryException(Thp.Unknown);
                }
                x.Blocks = new Block[r.ReadInt32()];
                for (int i = 0; i < x.Blocks.Length; i++) { var b = x.Blocks[i] = new Block { At = r.ReadInt64(), Packed = r.ReadInt32(), Raw = r.ReadInt32(), Deflated = r.ReadBoolean() }; b.Hash = r.ReadBytes(Thp.HashSize); }
            }
            return x;
        }
    }

    /// <summary>The data file on the player's disk, or behind an address of the phone's file window.</summary>
    public sealed class FileSource
    {
        private readonly Func<Stream> open;
        public FileSource(string path) : this(() => new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 1 << 16, FileOptions.SequentialScan)) { }
        public FileSource(Func<Stream> open) { this.open = open; }
        public Stream Open() { return open(); }

        private static string Other(Card card, string label)
        {
            var w = label.Split(' '); string version = w[0], platform = w.Length > 1 ? w[1] : ""; bool foreign = platform != "" && card.Platform != "" && platform != card.Platform;
            string of = version == "" || version == card.Version && !foreign ? "a different version" : version + (foreign ? " (" + platform + ")" : "");
            return "Version error. File is for " + of + "; your version " + card.Version + (foreign ? " (" + card.Platform + ")" : "");
        }

        /// <summary>null: this is the file of the card. Else what to tell the player.</summary>
        public string Check(Card card)
        {
            try
            {
                using (var s = open())
                {
                    var head = new byte[Thp.Head]; if (s.Length < Thp.Head) return Thp.Unknown;
                    Thp.Full(s, head, head.Length);
                    if (head[0] != 'T' || head[1] != 'H' || head[2] != 'P' || head[3] != '2') return Thp.Unknown;
                    if (!Thp.Same(head.Skip(4).ToArray(), card.Number)) return Other(card, Thp.Label(s));
                    if (s.Length != card.Size) return "File not complete. Has " + Text.Size(s.Length) + "; needs " + Text.Size(card.Size);
                    return null;
                }
            }
            catch (Exception e) { if (e is IOException || e is UnauthorizedAccessException) return "Cannot read the file: " + e.Message; throw; }
        }
    }

    public static class Text
    {
        public static string Size(long n) { return n >= 1000000000 ? (n / 1e9).ToString("0.0", CultureInfo.InvariantCulture) + " GB" : n >= 1000000 ? (n / 1e6).ToString("0", CultureInfo.InvariantCulture) + " MB" : Math.Max(1, n / 1000) + " KB"; }
        public static string Time(double seconds) { return seconds < 60 ? "less than 1 min" : seconds < 5400 ? Math.Round(seconds / 60) + " min" : (seconds / 3600).ToString("0.0", CultureInfo.InvariantCulture) + " h"; }
    }

    /// <summary>Brings a folder to the state of a data file: takes what is missing, leaves the rest. Can be stopped at any moment and called again.</summary>
    public sealed class Installer
    {
        public enum Step { Look, Compare, Fetch, Finish }
        private readonly Card card; private readonly string root, state; private readonly FileSource source;
        /// <summary>Free bytes where the game goes; null: not asked.</summary>
        public Func<long> Free;
        /// <summary>The disk gives room in pieces of so many bytes.</summary>
        public long Cluster = 4096;
        /// <summary>Takes away every file that is not in the list (the phone: the folder is ours alone). Else only files of the version before go.</summary>
        public bool Sweep;
        public int Lanes = 3; public Action<string> Log = s => { };
        public Step Now { get; private set; }
        private long all, done; private volatile bool stop; private Exception fault; private readonly object gate = new object();
        /// <summary>Bytes to do and done in this step.</summary>
        public long All { get { return Interlocked.Read(ref all); } } public long Done { get { return Interlocked.Read(ref done); } }
        public void Stop() { stop = true; }

        public Installer(Card card, string root, string state, FileSource source) { this.card = card; this.root = Path.GetFullPath(root).TrimEnd('/', '\\'); this.state = state; this.source = source; }
        /// <summary>Windows takes Foo.png and foo.png for one file, a phone does not.</summary>
        private static readonly StringComparer Names = Path.DirectorySeparatorChar == '\\' ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal;
        /// <summary>Called when the first change is about to be made: from here on the folder is no whole version.</summary>
        public Action Begins = () => { };
        private string HaveFile { get { return Path.Combine(state, "have"); } }
        private string WorkFile { get { return Path.Combine(state, "work"); } }
        private string IdFile { get { return Path.Combine(state, "id"); } }
        private string Id { get { return Thp.Hex(card.Number); } }

        /// <summary>The number of the data file that is in place as a whole, "" for none.</summary>
        public static string Inside(string state) { return Line(state, 0); }
        /// <summary>The same for what is in it: two data files of the same files have two numbers and one content.</summary>
        public static string Content(string state) { return Line(state, 1); }
        private static string Line(string state, int n) { try { string f = Path.Combine(state, "id"); var l = File.Exists(f) ? File.ReadAllText(f).Split('\n') : new string[0]; return n < l.Length ? l[n].Trim() : ""; } catch (IOException) { return ""; } }
        public static bool Begun(string state) { return File.Exists(Path.Combine(state, "work")); }
        /// <summary>The next run compares every file with its hash and brings back what is damaged or missing.</summary>
        public static void CheckAgain(string state) { foreach (string n in new[] { "id", "have", "work" }) File.Delete(Path.Combine(state, n)); }

        private string Full(string rel) { return root + Path.DirectorySeparatorChar + rel.Replace('/', Path.DirectorySeparatorChar); }

        public void Run()
        {
            Directory.CreateDirectory(root); Directory.CreateDirectory(state);
            Now = Step.Look; var index = GetIndex(); Check();
            int longest = index.Files.Length == 0 ? 0 : index.Files.Max(f => f.Path.Length);
            if (Path.DirectorySeparatorChar == '\\' && root.Length + 1 + longest > 259) throw new DeliveryException("Folder path too long. Needs to be " + (root.Length + 1 + longest - 259) + " letters shorter");
            var there = Walk();
            var have = Have(index, there); Check();
            var need = index.Files.Where(f => { byte[] h; return !have.TryGetValue(f.Path, out h) || !Thp.Same(h, f.Hash); }).ToList();
            Begins(); File.Delete(IdFile);
            // From here on the list has the files that this run leaves alone; those it will write stand there without a hash, so that a later version knows them as ours.
            var wanted = index.Files.ToDictionary(f => f.Path, Names); var before = have.Keys.Where(p => !wanted.ContainsKey(p)).ToList();
            var missing = new HashSet<string>(need.Select(f => f.Path), Names);
            WriteHave(index.Files.Select(f => new KeyValuePair<string, byte[]>(f.Path, missing.Contains(f.Path) ? new byte[Thp.HashSize] : f.Hash)).Concat(before.Select(p => new KeyValuePair<string, byte[]>(p, have[p]))));

            var ready = ReadWork();
            foreach (string p in before) Remove(p);   // first, because a new folder may have the name of an old file, or the other way round
            long room = need.Sum(f => { long n; return Thp.Up(f.Size, Cluster) - (there.TryGetValue(f.Path, out n) ? Thp.Up(n, Cluster) : 0); });
            if (Free != null) { long free = Free(); if (free < room + (200 << 20)) throw new SpaceException(room + (200 << 20), free); }
            foreach (var f in need.Where(f => f.Size == 0)) { Folder(Full(f.Path)); File.WriteAllBytes(Full(f.Path), new byte[0]); }
            // Blocks of a stopped run: the power may have gone before their files were on the disk, or somebody has taken a file away. So those files are compared at the end, and fetched again where they differ.
            var full = need.Where(f => f.Size > 0).ToList(); var old = Over(index, full, ready);
            for (int round = 0; ; round++)
            {
                Fetch(index, full, ready); if (old.Count == 0) break;
                var wrong = Compare(old, false); if (wrong.Count == 0) break; if (round == 2) throw new DeliveryException("Disk error. File not written correctly: " + wrong[0].Path);
                Log("not right after a stop: " + wrong.Count + " files, for example " + wrong[0].Path); foreach (int b in Blocks(index, wrong)) ready.Remove(b); WriteWork(ready); old = wrong;
            }

            Now = Step.Finish;
            there = Walk(); var lost = index.Files.Where(f => { long n; return !there.TryGetValue(f.Path, out n) || n != f.Size; }).ToList();
            if (lost.Count > 0) { CheckAgain(state); throw new DeliveryException(lost.Count + " game files are not in place, for example " + lost[0].Path + ". Open the file again to repair them."); }
            if (Sweep) foreach (string p in there.Keys.Where(p => !wanted.ContainsKey(p)).ToList()) File.Delete(Full(p));
            Settle();
            WriteHave(index.Files.Select(f => new KeyValuePair<string, byte[]>(f.Path, f.Hash)));
            Safe(IdFile, Encoding.ASCII.GetBytes(Id + "\n" + card.Content)); File.Delete(WorkFile);
        }

        private void Check() { if (stop) throw new StoppedException(); if (fault != null) throw new StoppedException(); }

        private Contents GetIndex()
        {
            var data = new byte[card.IndexSize]; string kept = Path.Combine(state, "index");
            if (File.Exists(kept) && new FileInfo(kept).Length == data.Length) { data = File.ReadAllBytes(kept); if (Thp.Same(Thp.Hash(data, data.Length), card.IndexHash)) return Plain(data); data = new byte[card.IndexSize]; }
            Reading(() =>
            {
                using (var s = source.Open()) { s.Seek(card.IndexAt, SeekOrigin.Begin); Thp.Full(s, data, data.Length); }
                if (!Thp.Same(Thp.Hash(data, data.Length), card.IndexHash)) throw new WrongFileException(Damaged);
            });
            Safe(kept, data);
            return Plain(data);
        }
        private Contents Plain(byte[] data) { Thp.Cipher(card.Key, uint.MaxValue, data, data.Length); return Contents.Read(data, data.Length); }

        /// <summary>Every file below the folder with its size.</summary>
        private Dictionary<string, long> Walk()
        {
            var found = new Dictionary<string, long>(Names); var todo = new Stack<DirectoryInfo>(); todo.Push(new DirectoryInfo(root)); string own = Path.GetFullPath(state).TrimEnd('/', '\\');
            while (todo.Count > 0)
            {
                Check(); var d = todo.Pop();
                foreach (var e in d.EnumerateFileSystemInfos())
                {
                    var sub = e as DirectoryInfo;
                    if (sub != null) { if (!Names.Equals(sub.FullName, own)) todo.Push(sub); }
                    else found[e.FullName.Substring(root.Length + 1).Replace('\\', '/')] = ((FileInfo)e).Length;
                }
            }
            return found;
        }

        /// <summary>The files that are in place already. Without a list (another way of install, or a check) the files themselves are asked.</summary>
        private Dictionary<string, byte[]> Have(Contents index, Dictionary<string, long> there)
        {
            var have = new Dictionary<string, byte[]>(Names); var sizes = index.Files.ToDictionary(f => f.Path, f => f, Names);
            if (File.Exists(HaveFile))
            {
                using (var r = new BinaryReader(new MemoryStream(File.ReadAllBytes(HaveFile))))
                    for (int n = r.ReadInt32(); n > 0; n--)
                    {
                        string p = r.ReadString(); byte[] h = r.ReadBytes(Thp.HashSize); long size; Entry f;
                        if (there.TryGetValue(p, out size) && !(sizes.TryGetValue(p, out f) && Thp.Same(f.Hash, h) && f.Size != size)) have[p] = h;
                    }
                return have;
            }
            var ask = index.Files.Where(f => { long n; return there.TryGetValue(f.Path, out n) && n == f.Size; }).ToList(); if (ask.Count == 0) return have;
            foreach (var f in Compare(ask, true)) have[f.Path] = f.Hash;
            return have;
        }

        /// <summary>Reads the files and gives back those that are right (or those that are not).</summary>
        private List<Entry> Compare(List<Entry> ask, bool right)
        {
            Now = Step.Compare; all = Math.Max(1, ask.Sum(f => f.Size)); done = 0; int next = -1; var found = new List<Entry>(); var large = new object();
            Together(Math.Max(Lanes, 4), lane =>
            {
                for (int i; (i = Interlocked.Increment(ref next)) < ask.Count;)
                {
                    Check(); var f = ask[i]; bool good;
                    if (f.Size < 32 << 20) good = Right(f); else lock (large) good = Right(f);   // one large file at a time: a phone has no memory for four films
                    if (good == right) lock (found) found.Add(f);
                    Interlocked.Add(ref done, f.Size);
                }
            });
            return found;
        }
        private bool Right(Entry f)
        {
            string file = Full(f.Path); var info = new FileInfo(file); if (!info.Exists || info.Length != f.Size) return false;
            try { byte[] b = File.ReadAllBytes(file); return Thp.Same(Thp.Hash(b, b.Length), f.Hash); } catch (IOException) { return false; }   // a file that cannot be read is fetched again
        }

        private static IEnumerable<int> Blocks(Contents index, List<Entry> files) { return files.SelectMany(f => Enumerable.Range((int)(f.At / Thp.BlockSize), (int)((f.At + f.Size - 1) / Thp.BlockSize - f.At / Thp.BlockSize) + 1)).Distinct().ToList(); }
        /// <summary>The files that have a part in one of these blocks.</summary>
        private static List<Entry> Over(Contents index, List<Entry> files, HashSet<int> blocks) { return blocks.Count == 0 ? new List<Entry>() : files.Where(f => { for (long b = f.At / Thp.BlockSize; b <= (f.At + f.Size - 1) / Thp.BlockSize; b++) if (blocks.Contains((int)b)) return true; return false; }).ToList(); }
        private void Remove(string rel) { string file = Full(rel); try { File.Delete(file); for (string d = Path.GetDirectoryName(file); d.Length > root.Length && !Directory.EnumerateFileSystemEntries(d).Any(); d = Path.GetDirectoryName(d)) Directory.Delete(d); } catch (Exception e) { if (e is DirectoryNotFoundException) return; if (e is IOException || e is UnauthorizedAccessException) throw Trouble(file, e); throw; } }

        /// <summary>What was written in the last minute may still be on its way to the disk. Only when it has arrived is the version called whole.</summary>
        private void Settle()
        {
            long since = DateTime.UtcNow.Ticks - TimeSpan.TicksPerMinute; List<string> late; lock (written) late = written.Where(w => w.Value > since).Select(w => w.Key).ToList(); int next = -1;
            Together(8, lane => { for (int i; (i = Interlocked.Increment(ref next)) < late.Count;) { Check(); using (var s = new FileStream(late[i], FileMode.Open, FileAccess.Write, FileShare.ReadWrite)) s.Flush(true); } });
        }
        private readonly Dictionary<string, long> written = new Dictionary<string, long>();

        private void WriteHave(IEnumerable<KeyValuePair<string, byte[]>> files)
        {
            var list = files.ToList(); var m = new MemoryStream();
            using (var w = new BinaryWriter(m)) { w.Write(list.Count); foreach (var f in list) { w.Write(f.Key); w.Write(f.Value); } w.Flush(); Safe(HaveFile, m.ToArray()); }
        }
        /// <summary>Either the old file or the whole new one, also when the power goes.</summary>
        private static void Safe(string file, byte[] data)
        {
            using (var s = new FileStream(file + ".new", FileMode.Create, FileAccess.Write)) { s.Write(data, 0, data.Length); s.Flush(true); }
            File.Delete(file); File.Move(file + ".new", file);
        }

        /// <summary>The blocks that a stopped run of the same data file has written.</summary>
        private HashSet<int> ReadWork()
        {
            var ready = new HashSet<int>();
            if (File.Exists(WorkFile))
            {
                var lines = File.ReadAllText(WorkFile).Split('\n');   // the last piece has no line end when the power went in the middle: it does not count
                if (lines[0] == Id) { for (int i = 1; i < lines.Length - 1; i++) { int n; if (int.TryParse(lines[i], out n)) ready.Add(n); } }
            }
            WriteWork(ready);   // without the piece of a line: the next number would join it
            return ready;
        }
        private void WriteWork(HashSet<int> ready) { Safe(WorkFile, Encoding.ASCII.GetBytes(Id + "\n" + string.Concat(ready.Select(n => n + "\n")))); }

        private readonly HashSet<string> made = new HashSet<string>();
        private void Folder(string file) { string d = Path.GetDirectoryName(file); lock (made) if (made.Contains(d)) return; try { Directory.CreateDirectory(d); } catch (Exception e) { if (e is IOException || e is UnauthorizedAccessException) throw Trouble(d, e); throw; } lock (made) made.Add(d); }
        /// <summary>Does it for all, some at a time; the first fault comes out as it is.</summary>
        private static void Many(List<Entry> list, Action<Entry> work) { try { Parallel.ForEach(list, new ParallelOptions { MaxDegreeOfParallelism = 6 }, work); } catch (AggregateException e) { System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(e.Flatten().InnerExceptions[0]).Throw(); } }

        private void Fetch(Contents index, List<Entry> need, HashSet<int> ready)
        {
            Now = Step.Fetch; var blocks = new List<int>(); var parts = new Dictionary<int, List<Entry>>(); long start = 0; int k = 0;
            for (int i = 0; i < index.Blocks.Length; i++)
            {
                long end = start + index.Blocks[i].Raw; while (k < need.Count && need[k].At + need[k].Size <= start) k++;
                var here = new List<Entry>(); for (int j = k; j < need.Count && need[j].At < end; j++) here.Add(need[j]);
                if (here.Count > 0) { blocks.Add(i); parts[i] = here; }
                start = end;
            }
            all = Math.Max(1, blocks.Sum(i => (long)index.Blocks[i].Packed)); var left = blocks.Where(i => !ready.Contains(i)).ToList(); done = all - left.Sum(i => (long)index.Blocks[i].Packed);
            if (left.Count == 0) return;
            Log("blocks " + left.Count + " of " + index.Blocks.Length + ", files " + need.Count + " of " + index.Files.Length);
            // Each lane has one stretch of the file and reads it from its start to its end.
            long sum = left.Sum(i => (long)index.Blocks[i].Packed), run = 0; int lanes = Math.Max(1, Math.Min(Lanes, left.Count)); var share = new List<int>[lanes]; for (int i = 0; i < lanes; i++) share[i] = new List<int>();
            foreach (int i in left) { share[(int)Math.Min(lanes - 1, run * lanes / sum)].Add(i); run += index.Blocks[i].Packed; }
            var starts = new long[index.Blocks.Length]; for (int i = 1; i < starts.Length; i++) starts[i] = starts[i - 1] + index.Blocks[i - 1].Raw;
            using (var log = new FileStream(WorkFile, FileMode.Append, FileAccess.Write, FileShare.Read))
                Together(lanes, lane =>
                {
                    byte[] packed = new byte[Thp.BlockSize + 1024], raw = new byte[Thp.BlockSize]; Stream s = null;
                    try
                    {
                        Reading(() => s = source.Open());
                        foreach (int n in share[lane])
                        {
                            Check(); var b = index.Blocks[n]; if (packed.Length < b.Packed) packed = new byte[b.Packed];
                            Reading(() => { s.Seek(b.At, SeekOrigin.Begin); Thp.Full(s, packed, b.Packed); });
                            if (!Thp.Same(Thp.Hash(packed, b.Packed), b.Hash)) throw new WrongFileException(Damaged);
                            Thp.Cipher(card.Key, (uint)n, packed, b.Packed); byte[] plain = packed;
                            if (b.Deflated) { using (var d = new DeflateStream(new MemoryStream(packed, 0, b.Packed), CompressionMode.Decompress)) Thp.Full(d, raw, b.Raw); plain = raw; }
                            var put = parts[n]; if (put.Count < 4) foreach (var f in put) Put(f, plain, starts[n], b.Raw); else Many(put, f => Put(f, plain, starts[n], b.Raw));   // to make a file takes longer than to fill it
                            byte[] line = Encoding.ASCII.GetBytes(n + "\n"); try { lock (log) { log.Write(line, 0, line.Length); log.Flush(); ready.Add(n); } } catch (IOException e) { throw Trouble(WorkFile, e); }
                            Interlocked.Add(ref done, b.Packed);
                        }
                    }
                    finally { if (s != null) s.Dispose(); }
                });
        }

        private void Put(Entry f, byte[] plain, long start, int count)
        {
            long from = Math.Max(f.At, start), to = Math.Min(f.At + f.Size, start + count); string file = Full(f.Path); Folder(file); bool whole = to - from == f.Size;
            try
            {
                using (var o = new FileStream(file, whole ? FileMode.Create : FileMode.OpenOrCreate, FileAccess.Write, FileShare.ReadWrite, 4096))
                {
                    if (!whole) { if (o.Length != f.Size) o.SetLength(f.Size); o.Seek(from - f.At, SeekOrigin.Begin); }
                    o.Write(plain, (int)(from - start), (int)(to - from));
                }
                lock (written) written[file] = DateTime.UtcNow.Ticks;
            }
            catch (UnauthorizedAccessException e) { throw Trouble(file, e); }
            catch (IOException e) { throw Trouble(file, e); }
        }
        /// <summary>A fault of the disk in words. Not to be taken for one of the game file.</summary>
        private static DeliveryException Trouble(string file, Exception e)
        {
            int code = e.HResult & 0xffff;
            if (e is IOException && (code == 112 || code == 39 || code == 28 || e.Message.IndexOf("No space", StringComparison.OrdinalIgnoreCase) >= 0)) return new DeliveryException("Disk full. Free some space, then open the file again.");
            return new DeliveryException("Cannot write:\n" + file + "\n" + (e is UnauthorizedAccessException ? "" : e.Message + "\n") + "If the game is running, close it.");
        }

        private const string Damaged = Thp.Unknown;
        /// <summary>A fault here is one of the game file, not of the disk that the game goes to.</summary>
        private static void Reading(Action work)
        {
            try { work(); } catch (DeliveryException) { throw; }
            catch (Exception e) { if (e is IOException || e is UnauthorizedAccessException || e is ObjectDisposedException) throw new WrongFileException("Cannot read the file: " + e.Message); throw; }
        }

        private void Together(int lanes, Action<int> work)
        {
            var threads = new Thread[lanes];
            for (int i = 0; i < lanes; i++)
            {
                int lane = i; threads[i] = new Thread(() =>
                {
                    try { work(lane); } catch (StoppedException) { }
                    catch (Exception e) { lock (gate) if (fault == null) fault = e; }
                }) { IsBackground = true, Name = "delivery " + lane };
                threads[i].Start();
            }
            foreach (var t in threads) t.Join();
            var f = fault; if (f != null) { var known = f as DeliveryException; if (known != null) { if (f is WrongFileException) throw new WrongFileException(f.Message); throw new DeliveryException(f.Message); } throw new IOException(f.Message, f); }
            Check();
        }
    }
}
