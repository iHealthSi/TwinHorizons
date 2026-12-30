// The game itself is a library in the data (folder "program"), not in the small file: TwinHorizonsGame.dll and what it needs. It goes into the same load context as this program, so both
// see the same Godot and the same Lua; the engine learns its script classes from LookupScriptsInAssembly. Always from files: the runtime maps them and runs the machine code in them (Android).
using System;
using System.IO;
using System.Runtime.Loader;
using System.Collections.Generic;
using Godot;

namespace TwinHorizons
{
    internal static class Library
    {
        public const string Name = "TwinHorizonsGame";
        private static string folder;
        public static string Folder => folder ??= Path.GetFullPath(Start.Args.GetValueOrDefault("program") ?? (OS.HasFeature("template") ? Path.Combine(Start.Data, "program") : Path.Combine(ProjectSettings.GlobalizePath("res://"), "..", "library", "bin", "Debug")));

        /// <summary>The root of the game, ready to be added to the tree.</summary>
        public static Node Open()
        {
            var clock = System.Diagnostics.Stopwatch.StartNew();
            var home = AssemblyLoadContext.GetLoadContext(typeof(Library).Assembly);
            home.Resolving += (at, name) => { string file = Path.Combine(Folder, name.Name + ".dll"); return File.Exists(file) ? at.LoadFromAssemblyPath(file) : null; };
            var game = home.LoadFromAssemblyPath(Path.Combine(Folder, Name + ".dll"));
            Godot.Bridge.ScriptManagerBridge.LookupScriptsInAssembly(game);
            var root = (Node)Activator.CreateInstance(game.GetType("TwinHorizons.Shell", true));
            GD.Print($"game library: {clock.ElapsedMilliseconds} ms, {System.Runtime.JitInfo.GetCompiledMethodCount()} methods compiled so far");   // on a phone few: its machine code is in the file
            return root;
        }
    }
}
