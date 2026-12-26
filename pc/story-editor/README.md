# Story editor

A local page for translators of Twin Horizons. It shows every main-story and event-story cutscene, the stage talk and
the phone chats, with the Chinese original next to the English. You rewrite a line; the tool tags each line as
original English, machine translated, human translated or custom (you never set the tag by hand). An optional tab, **Classic**,
shows the classic client (2017) the same way.

This folder holds code only. It reads the game folder you made with the unpack tool. No game text, picture or model
is in the repository.

**Custom** lines are not from the game: some stages call a talk that no version of the game has text for, so the
publisher wrote one. The editor shows why each talk is there under its tag. To see them all, pick "with custom lines"
in the Show box. A custom line that you rewrite becomes human translated.

## Requirements

- Python 3.10 or newer and a browser with WebGL. `story-editor.cmd` finds Python (on Windows it can install it).
- UnityPy: `start.py` installs it into a private environment in the work folder.
- A game folder made by the unpack tool (it holds `data/`, optionally `game.apk` and `extra/`).

## Start

Windows: `story-editor.cmd --game <game folder>`. Other systems: `python start.py --game <game folder>`.
Or set `TH_GAME` to the game folder and start without arguments. The first run asks for the folder once and remembers
it. The page opens at http://127.0.0.1:4310 (this computer only). `Ctrl+C` stops it.

To run the server without the launcher: `python story_editor.py --game <game folder> --open`.

## Flags

| Flag | Meaning |
|---|---|
| `--game DIR` | the game folder (env `TH_GAME`). Every flag below overrides one part of it. |
| `--data DIR` | the game data (default: `<game>/data`) |
| `--work DIR` | where the editor writes everything (env `TH_STORY_WORK`; default: `work` next to this file) |
| `--lang FILE` | the text table to show and to patch (default: the one in the data folder) |
| `--official FILE` | an official English table; repeat for more (default: every table in `<game>/extra/pc/official/`) |
| `--source FILE` | the Chinese table (default: the one in `<game>/game.apk`, else the data folder) |
| `--stage-calls FILE` | the stage talk list (default: `<game>/extra/pc/stage-calls.json`) |
| `--stage-texts FILE` | the custom stage talk (default: `<game>/extra/pc/stage-texts.json`) |
| `--classic DIR` | the classic client folder (default: `<game>/extra/classic`); without it the Classic tab is hidden |
| `--vgmstream FILE`, `--ffmpeg FILE` | the sound decoder and the optional Ogg encoder (see vgmstream) |
| `--l2d-viewer DIR`, `--l2d-cache DIR` | the Live2D viewer (default: `../l2d-viewer`) and its cache |
| `--prepare KINDS` | unpack what the stories use (`all`, or `pictures`, `characters`, `audio`), then exit |
| `--port N`, `--rebuild`, `--export`, `--open` | port (4310); read the data again; write the export and exit; open the browser |

A missing optional part (official English, stage talk list, classic folder) is reported in one line at start. The
editor then works without it.

## Characters: Cubism Core and Framework

Characters need two things from Live2D. Their licences do not let this project ship them, and the editor never
downloads them.

1. **Cubism Core**: the file `live2dcubismcore.min.js` is in the Cubism SDK for Web, from
   https://www.live2d.com/en/sdk/download/web/ (direct file: https://cubism.live2d.com/sdk-web/cubismcore/live2dcubismcore.min.js).
   Put it at `<work>/vendor/live2dcubismcore.min.js`. The editor uses it from the next start.
2. **Cubism Web Framework** (the `framework` and `shaders` folders in `<work>/vendor`): source at
   https://github.com/Live2D/CubismWebFramework. The setup step of the Live2D viewer (`../l2d-viewer`) builds it.
   Without it, characters stand in their start pose.

`start.py` and the page (the `?` button next to Characters) show these steps while a file is missing.

## vgmstream

Music and sounds play after vgmstream decodes them. `start.py` offers to download a pinned release (open source,
SHA-256 checked) into `<work>/vendor/vgmstream` and asks first. ffmpeg on PATH makes a smaller cache (Ogg instead
of WAV).

## Where edits go

Nothing outside the work folder is written: the Python environment, `cache`, `vendor`, `config.json`, `edits.json`
and `export`. Edits are saved at once in `<work>/edits.json` (keys of Classic lines start with `classic.`).
**Export** (the button, or `--export`) writes into `<work>/export/` the text table with your edits and
`story-edits.json` (each edited key with its text, tag and the text before). Send the export to the publisher.
Classic edits stay in `edits.json` and are not part of the export.

## Tests

Run each file from this folder, for example `python -I test_classic_options.py`. The files are `test_classic_options.py`,
`test_start.py`, `test_story_audio.py`, `test_game_audio.py`, `test_game_audio_files.py` and `test_l2d_bundle.py`.
They need no game data.

Copyright Bad Hedgehog Studio.
