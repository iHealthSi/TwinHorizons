# Twin Horizons Tools reference

Twin Horizons Tools is a desktop companion to the installed game. It starts a local server and opens a browser tab. The game data stays in the player's installation. The source project builds with the .NET 10 SDK.

## Features and inputs

| Area | Reads | Writes or exports |
| --- | --- | --- |
| Saves | A Windows live save, a local backup, or an imported export | An edited save or separate export. Live changes create a backup. |
| Story | Text and scene data from the installed game | Text replacements in a selected mod |
| Models | Models, motions, and textures from the installed game | Model changes in a selected mod, or a video export with FFmpeg |
| Mods | The installed mod folders and load order | New or edited mods and shareable ZIP files |

A recent Windows installation is the supported data source for v0.2.2. Android progress can be moved with a game save export. The Windows tools cannot use the Android classic renderer libraries.

## Build modes

**Default build.** Build the source project with .NET 10. The game library is optional at build time. To use the core tools after starting the program, select your unpacked Windows installation. The default build includes the save, story, mod, and standard model tools.

**Classic renderer build.** Pass the path to the compatible library from your Windows game installation when you compile. The tools read it from the installation when the classic viewer needs it. The build keeps that library out of the program output. Build and run commands are in the [source README](../../modkit/README.md).

**Video export.** Install FFmpeg with libvpx-vp9 on PATH. The model viewer hands frames to the encoder. The tools return the exported WebM after encoding finishes.

## Where the program runs

The browser interface and the local server form one tool. A running instance handles the requests from its own browser page. Closing the program stops the server. Changes made with the Story and Models editors go into the selected mod. Close the game before using the live save editor so the game does not overwrite your changes when it exits.

## Useful checks for contributors

1. Run the smoke test from the [source README](../../modkit/README.md).
2. Start the tool and select an unpacked v0.2.2 Windows installation.
3. Open Saves, Story, Models, and Mods. Open a sample model. If you built with classic support, open a classic model too.
4. Import a throwaway save and export it again. Check the results before testing against a save you care about.
5. Test model or story changes in a new mod, then restart the game to check how the mod loads.

Return to the [documentation index](../README.md).