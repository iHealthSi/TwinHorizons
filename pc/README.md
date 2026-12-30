# Twin Horizons PC tools for the earlier Android app

These tools use the file formats of version 0.0.8. Use them only with the earlier app. They require a Windows PC. No phone is needed. Each tool has its own folder, launcher and README.

This folder holds the publisher's code only. You bring your own copy of the game files.

## What the tools do

| Tool | What it does | Files it needs |
|---|---|---|
| [`toolset/`](toolset/README.md) | One window with a tab for each tool below. It starts and stops them. It also has tabs for the unpack tool and the save tool. | none (it passes your game folder to the tools) |
| [`save-manager/`](save-manager/README.md) | A page on your PC for saves. It lists stored saves, shows what a save holds, edits a save into a new one, and adds or downloads save files. With a phone and adb it also backs up, restores and wipes the phone's save. | none for storing and viewing saves; **PC pack** for editing |
| [`story-editor/`](story-editor/README.md) | A page for translators. It shows every story cutscene, the stage talk and the phone chats, with the original text next to the English. You rewrite lines, and the tool tags each line as original, machine translated or human translated. Export writes your edits to a file. | **full pack** and **PC pack**; **classic pack** for the optional Classic tab |
| [`l2d-viewer/`](l2d-viewer/README.md) | A page that plays every Live2D, Spine and sprite model the way the game does. It saves a model as standard Cubism files and exports a loop video with a transparent background. | **full pack**; **PC pack** is optional (card names) |

The story editor and the Live2D viewer also need the Live2D Cubism Core and Framework. Their licence does not let this
project ship them. Each tool tells you where to download them.

## Packs

You need these files, provided separately by the publisher:

| Pack file | What it is | Needed for |
|---|---|---|
| `TwinHorizons-full.thpack` | Everything, always the latest version. | story editor, Live2D viewer |
| `TwinHorizons-0.0.1-to-0.0.5-update.thpack` | Update for players who have 0.0.1 or a later version. The name changes with each release (`TwinHorizons-<from>-to-<version>-update.thpack`). | instead of the full pack, on top of an unpacked folder |
| `TwinHorizons-pc.thpack` | Data for the PC tools: names, card table, official English tables, stage talk list. | save manager (editing), story editor, Live2D viewer (optional) |
| `TwinHorizons-classic.thpack` | The classic client. | story editor, Classic tab (optional) |

Also needed:

- An **activation code** with a PC part.
- The **password of your PC id**.

## Decrypt the packs

You need Python 3.10 or newer and the `cryptography` package (`pip install cryptography`). Run the commands from the
repository folder.

1. **Make your PC id.** Run:

       python tools/th_unpack.py id

   Choose a password. The tool prints your PC id. Send in the PC id and your name to get an activation
   code for the PC.
   Keep the password. If you lose it, you need a new PC id and a new code.

2. **Unpack.** Give every pack you downloaded in one command, in any order:

       python tools/th_unpack.py unpack TwinHorizons-full.thpack TwinHorizons-pc.thpack --code <activation code> --out <game folder>

   `--code` takes the code itself or a text file that holds it. The tool asks for your password. Files that are
   already unpacked and whole are kept, so you can run it again.

   - **Update:** run the same command with the update pack and the same `--out` folder.
   - **Classic pack:** add `TwinHorizons-classic.thpack` to the command.

3. **Check** the folder later:

       python tools/th_unpack.py check --game <game folder>

`python tools/th_unpack.py info <pack files>` shows what each pack is. It needs no code.

The game folder holds `data/` (the game data), `game.apk`, `extra/<name>/` (one folder per extra pack) and
`release.json`.

## Start the tools

1. Set your game folder once. Either set the `TH_GAME` environment variable, or in the toolset use
   **Tools > Edit toolset.local.json** and put the folder in `"game"`.
2. Build and start the toolset:

       pc\toolset\build.cmd
       pc\toolset\out\TwinHorizons-Toolset.exe

   Or start one tool on its own with its launcher and `--game <game folder>`:

       pc\save-manager\save-manager.cmd
       pc\story-editor\story-editor.cmd --game <game folder>
       pc\l2d-viewer\l2d-viewer.cmd --game <game folder>

Every page listens on this PC only (`127.0.0.1`).
