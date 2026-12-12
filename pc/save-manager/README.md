# Twin Horizons save manager

A small web page on your PC for the saves of Twin Horizons. It lists saves stored on the PC, shows what a save holds,
edits one into a new save, and downloads or adds save files. With a phone connected it also backs up the phone's
save, puts a stored save on the phone and wipes it. Before it changes the phone it stops the game and backs the
phone's save up here first. The page listens on this PC only.

## Requirements
- Python 3.10 or newer.
- For phone actions only: adb (Android platform tools) and USB debugging on the phone, with this PC allowed.
- For editing: the PC pack. Unpack it into your game folder; the names map is read from `extra/pc/names.json`.

## Start
Double-click `save-manager.cmd`, or run `py -3 save_gui.py`. The browser opens at http://127.0.0.1:8765.

## Flags
- `--port N` page port (default 8765); `--no-open` do not open the browser
- `--store DIR` where saves are kept (default `./saves`)
- `--adb PATH` adb program (default: `adb` on PATH); `--serial S` the device, if several are connected
- `--game DIR` the game folder (or set `TH_GAME`); `--names FILE` a names map file instead

## Without a phone
The page works without adb. The phone box says "not reachable". Use "Add a save file" to put a `.json` save in the
store, open it in the summary or the Edit tab, and download the result. A file that is not a JSON object is refused.
Without the names map the Edit tab says so; summaries and downloads still work.

## Tests
`py -3.10 -I test_save_gui.py` (no phone and no game data needed).

Bad Hedgehog Studio, MIT licence.
