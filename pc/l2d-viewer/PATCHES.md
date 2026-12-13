# Patches: asset fixes after extraction

A patch is a small Python file that fixes a model after the viewer unpacks it from the game data. Examples: the
base bodies play their outfit's clips, and Lida's base body gets the skin tone of her outfits. A patch holds code
only, never game files. It can be switched on and off for each model, and switching it off restores the game's own
files exactly.

This file is for people and for agents (also small local models) that write or run patches. Follow it step by step.

## How it works

1. The extractor (`unity_l2d.py`) writes the model folder `work/models/<girl>/<model>/`: `extract.json`,
   `<name>.model3.json`, `textures/`, `motions/`, `start.json`. **A patch never changes these files.**
2. For each patch that applies to the model and is switched on, the viewer calls `apply(ctx)`. The patch writes
   new files only into its own folder `patches/<patch id>/` inside the model folder, and returns *overrides*:
   textures and clips that replace or add to the extractor's, and extra fields for the model record.
3. The viewer composes the result, in patch order: `model.json` (the record the page, the export, the zip and
   `extract` read) and `<name>.patched.model3.json` (the model file the page loads).
4. Switching a patch off deletes its folder and composes again. Switching it on runs it again. Other patches are
   not run again.

| File | What |
|---|---|
| `patches/<file>.py` | one patch (this folder of the tool; files that start with `_` are ignored) |
| `work/models/<key>/patches/<id>/` | the files one patch wrote for one model |
| `work/models/<key>/patch-state.json` | each patch's result for this model and its version |
| `work/models/<key>/model.json` | the composed model record |
| `work/patch-choices.json` | your on/off choices per model; kept when you clear or unpack again |

States a patch shows for a model:

| State | Meaning |
|---|---|
| applied | it ran and changed something |
| not needed | it ran, measured, and found nothing to fix (the reason says why) |
| failed | it raised an error or broke a rule below; the model loads without it (the reason has the error) |
| off | switched off for this model (or off by default) |

## Use patches

- **Page:** the **Patches** section of the right panel lists the patches of the open model. A tick switches one on
  or off; the model reloads. **Settings** lists every patch.
- **Export:** a video shows the model as its patches stand. The export prints `PATCHES <id> v<n>, ...` and writes
  them to `report.json`.
- **Commands** (with the same `--data` and `--apk` as `serve`):

| Command | Result |
|---|---|
| `l2d_viewer.py patches list` | every patch: id, order, default, version, title, description. `BROKEN ...` lines name patch files that do not load; exit code 1 when there is one |
| `l2d_viewer.py patches status <key>` | the patches of one model, their state, and each patch's `details` |
| `l2d_viewer.py patches apply <key> <id>` | switch a patch on for one model; exit code 1 when it ends up not applied |
| `l2d_viewer.py patches revert <key> <id>` | switch a patch off for one model; its files are deleted |
| `l2d_viewer.py patches default <key> [<id>]` | forget your choice (one patch, or all): the patch default applies again |
| `l2d_viewer.py patches check <id> --key <key>` | the contract check on a fresh extraction (below); last line `PATCH OK ...` or `PATCH FAIL ...` |
| `l2d_viewer.py extract <key> --no-patches --out DIR` | the model exactly as the game data holds it |

## Write a patch

### Rules

1. Read only the extractor's output: `ctx.rep` (extract.json), `ctx.start` (start.json), `ctx.original(path)`,
   and other bundles of the same girl in `ctx.girl_dir`. Never read another patch's files: each patch must work
   alone.
2. Write only with `ctx.path(name)`, `ctx.clip_path(clip)`. Never write anywhere else, never change an extractor
   file, never delete a file.
3. A clip file must carry the clip's name: write clips with `ctx.clip_path(clip)` and return `ctx.clip_rel(clip)`.
   The page names a clip after its file.
4. Same input, same output: no clock, no random numbers without a fixed seed, no network.
5. Every number the patch uses names its source in the docstring or a comment: a measurement with its date (as in
   `base_models.py`), a game table, or `[INFER]`.
6. When the patch's output changes, raise `VERSION`. Every model then runs the patch again.
7. `DEFAULT = True` only for a fix that makes the model look or move the way the game shows it (or would, for
   models no screen shows). A change of taste is `DEFAULT = False`.
8. No game files in the repository: the patch computes everything from the game data at run time.
9. Close every file you open (`with open(...)`). On Windows an open file stops the cleanup of a failed patch.
10. `applies(key)` must not raise. A patch whose `applies` raises applies to no model and is listed as broken.
11. Return plain JSON only (dict, list, text, number, bool, null): the result is stored in `patch-state.json`.

The viewer reads the patch files once, when it starts: restart `serve` after you add or change a patch. Do not
switch patches from the command line while an export of the same model runs.

### Template

Copy this into `patches/<short_name>.py`:

```python
"""<One sentence: what is wrong in the game data, and what the patch does.>

<Evidence: what you measured, on which models, with numbers and the date. Which models it applies to.>
"""
ID = "my-fix"                 # [a-z0-9-], unique, never changed once shipped
TITLE = "Short title for the page"
DESCRIPTION = "One or two sentences for the page and Settings."
ORDER = 100                   # lower runs first; on a clash (same texture or clip) the later one wins
DEFAULT = True                # on for every model it applies to, until the user switches it off
VERSION = 1                   # raise when the output changes


def applies(key):             # optional; key = "girlNN/l2dSUIT". Cheap: no file reads.
    return key.endswith("/l2d00")


def apply(ctx):
    # measure first; return "not needed" when there is nothing to fix
    if nothing_to_fix:
        return {"applied": False, "reason": "why, with the number", "details": {"measured": 1.0}}
    # write new files into the patch folder only
    img = ...                                      # e.g. PIL image from ctx.original(ctx.rep["textures"][0])
    img.save(ctx.path("textures/texture_00.png"))
    return {"applied": True,
            "textures": {"0": ctx.rel("textures/texture_00.png")},
            "details": {"measured": 12.3}}
```

### What `apply` returns

| Field | Type | Meaning |
|---|---|---|
| `applied` | bool, required | true = the patch changed something |
| `reason` | text, required when `applied` is false | why nothing was needed, with the measured number |
| `textures` | `{"index": path}` | texture `index` (text, 0-based, as `ctx.rep["textures"]`) is replaced by `path` |
| `motions` | `{clip name: entry or null}` | a clip is added or replaced; `null` removes it. Entry: `{"file": ctx.clip_rel(name), "duration": seconds, "loop": bool}` and any other fields |
| `info` | dict | fields added to the composed model record (`model.json`). Fields of `extract.json` and `patches` are reserved |
| `details` | dict | measurements, kept in `patch-state.json` and shown by `patches status`; not used by the viewer |

A path in `textures` or `motions` must be in the patch's own folder (`ctx.rel(...)`) or an extractor file listed in
`ctx.rep`. Anything else fails the patch.

### `ctx`

| Name | What |
|---|---|
| `ctx.key`, `ctx.girl`, `ctx.suit` | `"girl11/l2d00"`, `"girl11"`, `"l2d00"` |
| `ctx.rep` | `extract.json` (a copy): `model3`, `textures`, `motions` `{name: {file, duration, loop, curves}}`, ... |
| `ctx.start` | `start.json`: the prefab start values `{"Parameters": {id: value}, "Parts": {id: opacity}}` |
| `ctx.original(path)` | absolute path of an extractor file, e.g. `ctx.original(ctx.rep["textures"][0])` |
| `ctx.bundle`, `ctx.girl_dir` | the model's `.u` file, and its folder with the girl's other bundles (`unity_l2d.Bundle(...)` reads one) |
| `ctx.path(name)` | absolute path of a new file `patches/<id>/<name>` (folders are made) |
| `ctx.rel(name)` | the same file as the model-relative path to return |
| `ctx.clip_path(clip)`, `ctx.clip_rel(clip)` | the same for a clip file named after the clip |
| `ctx.shared` | a dict shared by the patches of one run, for slow scans (see `base_models.candidates`) |

Patches can import the tool's modules: `base_models`, `unity_l2d` (bundles, clips: `Bundle(path).clips(...)`,
`sort_curves`), `catalog`. Clip curves must stay in framework order (`unity_l2d.sort_curves`).

### Test it (every step must pass)

1. `python l2d_viewer.py patches list`: your patch is listed, no `BROKEN` line.
2. `python l2d_viewer.py patches check <id> --key <a model it fixes> --game <game folder>`:
   last line `PATCH OK <id> <key>: applied: ...`. It applies the patch to a fresh extraction, checks that no
   extractor file changed, that every file is in the patch folder and every file the model file names exists,
   then reverts and checks that the folder is as the extractor left it.
3. The same with a model it applies to but should leave alone: `PATCH OK ... not needed: <reason>`.
4. `patches status <key>`, then open the model on the page: tick the patch off and on and look at the model.
5. Add a test: a synthetic one like `test_patches.py`, or one on real models that skips without `TH_GAME`, like
   `test_base_models.py`. Then run `python -m unittest discover -p "test_*.py"`.

Report the `PATCH OK` lines and the test result.

## The shipped patches

| Id | Order | Applies to | What |
|---|---|---|---|
| `base-body-clips` | 10 | base bodies (`l2d00`) | plays the clips of the girl's outfit with the closest rig; parameters those clips leave alone keep the base clip's first value; the base body's own clip stays as `<clip>_own` (`patches/base_body_clips.py`, measurements in `base_models.py`) |
| `skin-tone` | 20 | base bodies (`l2d00`) | recolours the textures when the base skin differs from the median skin of the girl's outfits by more than deltaE 8. Only Lida (girl 11, deltaE 13.8); the other 15 report "not needed" (`patches/skin_tone.py`) |
| `base-body-blush` | 30 | base bodies (`l2d00`) | a Multiply layer (blush) whose art differs from the same layer (id, texture, UV box) in every other model of the girl, while those models agree, gets the outfits' pixels inside its triangles, in a copy of the texture. Only Yui (girl 16: D_PSD_634, D_PSD_635); the other 15 report "not needed" (`patches/base_body_blush.py`, numbers in `base_models.py`, moc3 reader `moc3.py`) |
