# Live2D viewer

Part of the Twin Horizons PC tools. A local page that shows every Live2D model of the game the way the game plays
it: the idle sequence, the touch reactions, look-at and hair physics. It saves a model as standard Cubism files and
exports a seamless loop video with a transparent background. It also plays the Spine animations (dress-up skins,
animated cards with their backgrounds, the title girls), the sprite-rig animations, and shows the title screens.

This folder holds code only. It reads the game folder you made on your PC; no game picture, model or table is in
the repository. Author and copyright: Bad Hedgehog Studio.

## Requirements

- Python 3.10 or newer with `UnityPy`, `Pillow` and `numpy`.
- A browser with WebGL.
- The game folder from the unpack tool: `data/`, optional `game.apk`, optional `extra/pc/cards.json` (card names).
- Live2D Cubism Core and Framework (see Setup). Live2D's licence does not let this project ship them.
- Export only: Node 24 or newer, Playwright (`npm install -g playwright`), Microsoft Edge, and ffmpeg with ffprobe
  on `PATH`.

## Setup: the Live2D runtime

1. Cubism Core for Web: download it from the official page https://www.live2d.com/en/sdk/download/web/ (the file
   `live2dcubismcore.min.js`; tested with Core 5.1), then run `python l2d_viewer.py setup --core <file>`.
2. Cubism Web Framework: clone https://github.com/Live2D/CubismWebFramework (tested with 5-r.5), then run
   `python l2d_viewer.py setup --framework-src <clone>`. This turns its sources into browser modules in
   `work/vendor/framework/` and copies its WebGL shaders to `work/vendor/shaders/`. Node's own TypeScript support
   does the work; no npm package is needed.

`python l2d_viewer.py setup` alone says what is still missing. Both parts stay in `work/vendor/`, out of git. The
page and the start log also say it when a part is missing.

## Start

    l2d-viewer.cmd --game <game folder>
    python l2d_viewer.py serve --game <game folder> --open

With `TH_GAME` set, `l2d-viewer.cmd` without arguments starts the page. The page is http://127.0.0.1:4330 (this
computer only). `Ctrl+C` stops it.

`--game` (or `TH_GAME`) sets three parts. A flag replaces one part:
- `--data` (default `<game>/data`): the game data folder.
- `--apk` (default `<game>/game.apk`), optional: it holds a few Live2D models the data folder lacks. Without it
  those models are missing.
- `--cards` (default `<game>/extra/pc/cards.json`), optional: the card table (a JSON list). Without it card models
  are listed by outfit and id.

Everything the tool writes goes to `work/` in this folder (`--cache`, `L2D_VIEWER_CACHE`): tables, unpacked models,
thumbnails, exports. Delete it at any time.

## Commands

| Command | Result |
|---|---|
| `serve [--port 4330] [--open]` | the page |
| `prepare [--force] [--clear]` | unpacks every model once, so the page opens each one at once |
| `list [--girl 04] [--find TEXT]` | the catalog, one model per line |
| `extract girl04/l2d8001 [--out DIR] [--no-patches]` | standard Cubism files: model3, moc3, physics3, motion3, textures |
| `export girl04/l2d8001 [--out DIR] [--seconds 6] [--height 1600]` | loop video (.webm, VP9 with alpha) and a gate report; also Spine keys and `title/...` keys |
| `patches list \| status KEY \| apply KEY ID \| revert KEY ID \| default KEY \| check ID --key KEY` | fixes applied after unpacking ([PATCHES.md](PATCHES.md)) |
| `check DIR` | files-only check of an export folder |
| `setup [--core FILE] [--framework-src DIR]` | installs the Live2D runtime |

The page also has a Settings dialog: unpack the missing models in the background, unpack them all again, or clear
the unpacked data. Layers can be hidden, and a hidden layer is left out of screenshots and exports.

Export ends with `EXPORT OK <dir>` or `EXPORT FAIL <reason>`. The gates check the seam of the loop, the margin,
the motion and the alpha of every frame. `GATE tearing INFO` is a report, not a gate. `card_layouts.json` holds the
measured card layouts the Spine scenes use.

The page server listens on 127.0.0.1 only, answers only requests whose `Host` and `Origin` name it, checks every
export request, and runs one export at a time.

## Tests

Run from this folder. They need no game data; with `TH_GAME` set, the tests on real models run too.

    python -I test_game_data.py        (and every other test_*.py)
    node test_spine_js.mjs

`L2D_REFERENCE` (a folder of an independent extraction) adds a byte comparison to `test_unity_l2d.py`.
