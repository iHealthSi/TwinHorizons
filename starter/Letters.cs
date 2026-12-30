// Letters of our own windows and of the game before they are drawn. In the small file, because the data screen needs it too; Fonts.cs is the game's side of it.
using System.Collections.Generic;
using Godot;

namespace TwinHorizons
{
    public static class Letters
    {
        // ---- new letters and the drawing thread ----
        // The engine keeps the letters of a font in pictures and writes a new letter into them on this thread, while a drawing thread of its own (a phone, project.godot) may still read the last state
        // of the same picture: for a moment its memory has no owner. So new letters are written before the text is drawn, all at once, when the other thread has nothing left to read.
        private static readonly bool apart = !RenderingServer.IsOnRenderThread();
        private static readonly HashSet<(Font, int, int, int)> written = new();
        private static readonly List<(Font Font, int Size, int Outline, int Char)> fresh = new();
        private static readonly Dictionary<Font, Godot.Collections.Array<Rid>> parts = new();

        /// <summary>This letter is about to be drawn; Write must follow before it is.</summary>
        public static void Need(Font font, int size, int letter, int outline = 0) { if (apart && letter > ' ' && written.Add((font, size, outline, letter))) fresh.Add((font, size, outline, letter)); }

        /// <summary>Writes the letters that were new.</summary>
        public static void Write()
        {
            if (fresh.Count == 0) return;
            {
                RenderingServer.ForceSync();
                var server = TextServerManager.GetPrimaryInterface();
                foreach (var (font, size, outline, letter) in fresh)
                {
                    if (!parts.TryGetValue(font, out var all)) parts[font] = all = font.GetRids();
                    foreach (var one in all)
                    {
                        if (!server.FontHasChar(one, letter)) continue;
                        long index = server.FontGetGlyphIndex(one, size, letter, 0);
                        server.FontRenderGlyph(one, new Vector2I(size, 0), index); if (outline > 0) server.FontRenderGlyph(one, new Vector2I(size, outline), index);
                        break;
                    }
                }
                fresh.Clear();
            }
        }

        /// <summary>A whole text at once, before it is drawn.</summary>
        public static void Ready(Font font, string text, int size, int outline = 0) { if (Collect(font, text, size, outline)) Write(); }
        internal static bool Collect(Font font, string text, int size, int outline) { if (!apart || text == null) return false; foreach (char c in text) Need(font, size, c, outline); return fresh.Count > 0; }
        internal static int Waiting => fresh.Count;

        /// <summary>The letters of a window of our own, when it opens: the engine draws these texts by itself.</summary>
        public static void Ready(Node window) { if (Collect(window)) Write(); }
        internal static bool Collect(Node window)
        {
            if (!apart) return false;
            void Walk(Node n)
            {
                if (n is Control c && (n is Label ? ((Label)n).Text : n is Button ? ((Button)n).Text : n is TextEdit ? ((TextEdit)n).PlaceholderText + ((TextEdit)n).Text : null) is { Length: > 0 } text)
                {
                    var (font, size) = (c.GetThemeFont("font"), c.GetThemeFontSize("font_size")); foreach (char x in text) Need(font, size, x);
                }
                foreach (var k in n.GetChildren()) Walk(k);
            }
            Walk(window); return fresh.Count > 0;
        }
    }
}
