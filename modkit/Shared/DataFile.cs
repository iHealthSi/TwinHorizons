// Files of the game data. For a phone the large ones are packed with gzip and keep their names (tools/android/pack2.py): prefabs shrink to a thirtieth. The first bytes tell.
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;

namespace TwinHorizons.ToolData
{
    public static class DataFile
    {
        private static bool Packed(ReadOnlySpan<byte> b) => b.Length > 18 && b[0] == 0x1f && b[1] == 0x8b && b[2] == 8;

        private static readonly ConcurrentDictionary<string, Dictionary<string, string>> folders = new();
        /// <summary>The file as it is spelled on the disk. Windows takes "MESH.txt" for "Mesh.txt", a phone does not.</summary>
        public static string Real(string file)
        {
            file = Mods.At(file);
            if (OperatingSystem.IsWindows() || File.Exists(file)) return file;
            var there = folders.GetOrAdd(Path.GetDirectoryName(file), d =>
            {
                var all = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                if (Directory.Exists(d)) foreach (string f in Directory.EnumerateFiles(d)) all.TryAdd(Path.GetFileName(f), f);
                return all;
            });
            return there.GetValueOrDefault(Path.GetFileName(file)) ?? file;
        }

        public static byte[] Bytes(string file)
        {
            byte[] raw = File.ReadAllBytes(Real(file));
            if (!Packed(raw)) return raw;
            var all = new byte[BitConverter.ToUInt32(raw, raw.Length - 4)];
            using var z = new GZipStream(new MemoryStream(raw), CompressionMode.Decompress);
            z.ReadExactly(all);
            return all;
        }
        public static string Text(string file) { using var r = new StreamReader(new MemoryStream(Bytes(file))); return r.ReadToEnd(); }

        /// <summary>How long the file is, unpacked.</summary>
        public static long Size(string file)
        {
            using var f = File.OpenHandle(Real(file));
            long n = RandomAccess.GetLength(f); Span<byte> b = stackalloc byte[19];
            if (n <= 18 || RandomAccess.Read(f, b, 0) < 19 || !Packed(b)) return n;
            return RandomAccess.Read(f, b[..4], n - 4) == 4 ? BitConverter.ToUInt32(b) : n;
        }
    }
}
