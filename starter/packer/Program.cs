// Makes the data file of a release and its card, and installs from one for tests (the format: game/Delivery.cs). make_package.py runs it.
//   thpack pack LIST OUT.thp CARD --version V [--platform PC] [--id PACK]     LIST: lines "path in the game<TAB>source file<TAB>its size" (the size may be left out: asking for it takes long)
//   thpack install CARD FOLDER STATE FILE [--sweep] [--kill-after N]     N: ends the process hard after N blocks, as a power cut does
//   thpack selftest                                           the cipher against the numbers of RFC 8439
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using TwinHorizons.Delivery;

static class Program
{
    static string Option(string[] a, string name, string other = "") { int i = Array.IndexOf(a, name); return i < 0 ? other : a[i + 1]; }

    static int Main(string[] a)
    {
        Thp.Sha = (data, n) => SHA256.HashData(data.AsSpan(0, n));
        try
        {
            switch (a.Length == 0 ? "" : a[0])
            {
                case "pack": Pack(a); return 0;
                case "install": return Install(a);
                case "selftest": return SelfTest();
            }
            Console.Error.WriteLine("thpack pack | install | selftest"); return 2;
        }
        catch (Exception e) when (e is DeliveryException or IOException) { Console.Error.WriteLine("RESULT FAIL " + e.GetType().Name + ": " + e.Message); return 1; }
    }

    static void Pack(string[] a)
    {
        var clock = System.Diagnostics.Stopwatch.StartNew(); var lines = File.ReadAllLines(a[1]).Where(l => l != "").Select(l => l.Split('\t')).OrderBy(l => l[0], StringComparer.Ordinal).ToArray();
        if (lines.Select(l => l[0].ToLowerInvariant()).Distinct().Count() != lines.Length) throw new DeliveryException("two files differ only in upper and lower case");
        var index = new Contents { Files = new Entry[lines.Length] }; var many = new ParallelOptions { MaxDegreeOfParallelism = 16 };
        Parallel.For(0, lines.Length, many, i => index.Files[i] = new Entry { Path = lines[i][0], Size = lines[i].Length > 2 ? long.Parse(lines[i][2]) : new FileInfo(lines[i][1]).Length });
        long sum = 0; foreach (var f in index.Files) { f.At = sum; sum += f.Size; }
        Console.WriteLine($"{lines.Length} files, {sum / 1e9:0.00} GB, listed in {clock.Elapsed.TotalSeconds:0} s");
        byte[] key = RandomNumberGenerator.GetBytes(32), number = RandomNumberGenerator.GetBytes(8); int count = (int)((sum + Thp.BlockSize - 1) / Thp.BlockSize); index.Blocks = new Block[count];
        string part = a[2] + ".part", cardText; long at = Thp.Head; int shown = -1;
        using (var o = new FileStream(part, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 20))
        {
            o.Write("THP2"u8); o.Write(number);
            var first = new int[count]; for (int i = 0, b = 0; b < count; b++) { while (index.Files[i].At + index.Files[i].Size <= (long)b * Thp.BlockSize) i++; first[b] = i; }
            const int Window = 32; var made = new byte[Window][];
            for (int w = 0; w < count; w += Window)
            {
                int n = Math.Min(Window, count - w);
                Parallel.For(0, n, many, j =>
                {
                    int b = w + j; long start = (long)b * Thp.BlockSize, end = Math.Min(sum, start + Thp.BlockSize); var raw = new byte[end - start];
                    for (int i = first[b]; i < index.Files.Length && index.Files[i].At < end; i++)
                    {
                        var f = index.Files[i]; long from = Math.Max(f.At, start), to = Math.Min(f.At + f.Size, end); if (to <= from) continue;
                        using var s = new FileStream(lines[i][1], FileMode.Open, FileAccess.Read, FileShare.Read, 1);
                        if (s.Length != f.Size) throw new DeliveryException("changed while it was packed: " + lines[i][1]);
                        s.Seek(from - f.At, SeekOrigin.Begin); s.ReadExactly(raw, (int)(from - start), (int)(to - from));
                        if (to - from == f.Size) f.Hash = SHA256.HashData(raw.AsSpan((int)(from - start), (int)f.Size))[..Thp.HashSize];
                    }
                    var m = new MemoryStream(raw.Length); using (var z = new DeflateStream(m, CompressionLevel.SmallestSize, true)) z.Write(raw);
                    bool smaller = m.Length < raw.Length * 0.98; var packed = smaller ? m.ToArray() : raw;
                    Thp.Cipher(key, (uint)b, packed, packed.Length); made[j] = packed;
                    index.Blocks[b] = new Block { Packed = packed.Length, Raw = raw.Length, Deflated = smaller, Hash = Thp.Hash(packed, packed.Length) };
                });
                for (int j = 0; j < n; j++) { index.Blocks[w + j].At = at; o.Write(made[j]); at += made[j].Length; made[j] = null; }
                if ((w + n) * 10 / count > shown) { shown = (w + n) * 10 / count; Console.WriteLine($"  {shown * 10,3} %  {at / 1e9:0.00} GB  {clock.Elapsed.TotalSeconds:0} s"); }
            }
            Parallel.For(0, lines.Length, many, i =>
            {
                if (index.Files[i].Hash != null) return;
                using var s = new FileStream(lines[i][1], FileMode.Open, FileAccess.Read, FileShare.Read, 1 << 20); if (s.Length != index.Files[i].Size) throw new DeliveryException("changed while it was packed: " + lines[i][1]);
                index.Files[i].Hash = SHA256.HashData(s)[..Thp.HashSize];
            });
            var tail = index.Write(); Thp.Cipher(key, uint.MaxValue, tail, tail.Length); o.Write(tail); o.Write(Thp.Label(Option(a, "--version"), Option(a, "--platform")));
            var card = new Card { Version = Option(a, "--version"), Platform = Option(a, "--platform"),
                Content = Thp.Hex(SHA256.HashData(Encoding.UTF8.GetBytes(string.Join("\n", index.Files.Select(f => f.Path + "\t" + f.Size + "\t" + Thp.Hex(f.Hash))))))[..32], Rooms = Enumerable.Range(0, 7).Select(i => index.Files.Sum(f => Thp.Up(f.Size, 4096L << i))).ToArray(), Pack = Option(a, "--id"), Name = Path.GetFileName(a[2]), Number = number, Key = key, Unpacked = sum, IndexAt = at, IndexSize = tail.Length, IndexHash = Thp.Hash(tail, tail.Length), Size = at + tail.Length + Thp.LabelSize };
            cardText = card.Write();
        }
        File.Move(part, a[2], true); File.WriteAllText(a[3], cardText);   // in this order: a card never names a file that is not there
        Console.WriteLine($"RESULT ok {a[2]}: {new FileInfo(a[2]).Length} bytes, {count} blocks, {clock.Elapsed.TotalSeconds:0} s");
    }

    static int Install(string[] a)
    {
        var card = Card.Read(File.ReadAllText(a[1])); var source = new FileSource(a[4]); string wrong = source.Check(card); if (wrong != null) throw new WrongFileException(wrong);
        var clock = System.Diagnostics.Stopwatch.StartNew(); var i = new Installer(card, a[2], a[3], source) { Sweep = a.Contains("--sweep"), Log = Console.WriteLine, Lanes = int.Parse(Option(a, "--lanes", "3")) };
        string kill = Option(a, "--kill-after"); if (kill != "") new Thread(() => { string work = Path.Combine(a[3], "work"); while (true) { try { if (File.Exists(work)) { using var s = new FileStream(work, FileMode.Open, FileAccess.Read, FileShare.ReadWrite); if (new StreamReader(s).ReadToEnd().Split('\n').Length > int.Parse(kill) + 1) System.Diagnostics.Process.GetCurrentProcess().Kill(); } } catch (IOException) { } Thread.Sleep(1); } }) { IsBackground = true }.Start();
        i.Run(); Console.WriteLine($"RESULT ok in {clock.Elapsed.TotalSeconds:0.0} s"); return 0;
    }

    static int SelfTest()
    {
        // RFC 8439, 2.3.2 has a nonce that is not ours (09 00 00 00 4a ...), so the test takes A.1 vector 1: key 0, nonce 0, counter 0, and vector 2 (counter 1).
        var data = new byte[128]; Thp.Cipher(new byte[32], 0, data, 128);
        bool one = Thp.Hex(data.Take(64).ToArray()) == "76b8e0ada0f13d90405d6ae55386bd28bdd219b8a08ded1aa836efcc8b770dc7da41597c5157488d7724e03fb8d84a376a43b8f41518a11cc387b669b2ee6586";
        bool two = Thp.Hex(data.Skip(64).ToArray()) == "9f07e7be5551387a98ba977c732d080dcb0f29a048e3656912c6533e32ee7aed29b721769ce64e43d57133b074d839d531ed1f28510afb45ace10a1f4b794d6f";
        // Independent of the length: the cut at the end of a block.
        var a = new byte[1000]; var b = new byte[1000]; var key = RandomNumberGenerator.GetBytes(32); Thp.Cipher(key, 7, a, 1000); Thp.Cipher(key, 7, b, 777); bool three = a.Take(777).SequenceEqual(b.Take(777)) && b.Skip(777).All(x => x == 0);
        var speed = new byte[64 << 20]; var clock = System.Diagnostics.Stopwatch.StartNew(); Thp.Cipher(key, 1, speed, speed.Length);
        Console.WriteLine($"{(one && two && three ? "RESULT ok" : $"RESULT FAIL {one} {two} {three}")} {64 / clock.Elapsed.TotalSeconds:0} MB/s"); return one && two && three ? 0 : 1;
    }
}
