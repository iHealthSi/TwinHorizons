// The one way in which the program reads and writes its small files: a virus scanner, a backup or a sync program can hold a file for a moment, and
// a power cut must not leave half a file or an empty one.
using System;
using System.IO;
using System.Text;
using System.Threading;

namespace TwinHorizons.ToolData
{
    internal static class SafeFile
    {
        /// <summary>How often a file that another program holds is tried, and the pause between.</summary>
        internal const int Tries = 10, PauseMs = 100;

        /// <summary>The whole file. Not there: FileNotFoundException at once, so that the caller can begin a new one. Held: tried again before the error goes out.</summary>
        public static byte[] Read(string file, int tries = Tries)
        {
            for (int i = 1; ; i++)
                try
                {
                    using var f = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
                    using var all = new MemoryStream();
                    f.CopyTo(all);
                    return all.ToArray();
                }
                catch (Exception e) when (i < tries && e is not (FileNotFoundException or DirectoryNotFoundException) && e is (IOException or UnauthorizedAccessException))
                {
                    Thread.Sleep(PauseMs);
                }
        }

        /// <summary>The same as text, without the mark that some editors put at the start.</summary>
        public static string Text(string file, int tries = Tries)
        {
            using var r = new StreamReader(new MemoryStream(Read(file, tries)), new UTF8Encoding(false), true);
            return r.ReadToEnd();
        }

        public static void Write(string file, string text, int tries = Tries, int pause = PauseMs) => Write(file, new UTF8Encoding(false).GetBytes(text), tries, pause);

        /// <summary>A second file takes the place of the first, when it is on the disk: the file is always the old one or the new one.</summary>
        public static void Write(string file, byte[] bytes, int tries = Tries, int pause = PauseMs)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(file))!);
            Patiently(file, () =>
            {
                using (var f = new FileStream(file + ".tmp", FileMode.Create)) { f.Write(bytes); f.Flush(true); }
                File.Move(file + ".tmp", file, true);
            }, tries, pause);
        }

        public static void Patiently(string file, Action what, int tries = Tries, int pause = PauseMs)
        {
            for (int i = 1; ; i++)
                try { what(); return; }
                catch (Exception e) when (i < tries && !Full(e) && e is (IOException or UnauthorizedAccessException))
                {
                    Writable(file); Writable(file + ".tmp"); Thread.Sleep(pause);
                }
        }

        /// <summary>A full disk is not free again in a second, and the game would stand still meanwhile.</summary>
        private static bool Full(Exception e) => (e.HResult & 0xFFFF) is 39 or 112 || !OperatingSystem.IsWindows() && (e.HResult & 0xFFFF) == 28;

        /// <summary>A file that came from a DVD or an archive can be marked read-only; the game has to write it.</summary>
        public static void Writable(string file)
        {
            try { if (File.Exists(file) && File.GetAttributes(file) is var a && (a & FileAttributes.ReadOnly) != 0) File.SetAttributes(file, a & ~FileAttributes.ReadOnly); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        }
    }
}
