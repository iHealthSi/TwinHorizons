# Twin Horizons Toolset

One Windows window with a tab for each PC tool. Each tab starts its tool and shows the tool's own page or console
output. The toolset only starts and stops the tools; it changes nothing by itself.

## Build and start

Needs the .NET 10 SDK to build; the .NET 10 Desktop Runtime and the WebView2 runtime to run.

```
pc\toolset\build.cmd
pc\toolset\out\TwinHorizons-Toolset.exe
```

The app finds the repository folder above its exe (`--root <folder>` names it). Its browser profile is the folder
`webview2` next to the exe.

## Tabs

- **Save manager**, **Story editor** and **Live2D viewer**: tools with their own page. The tab starts the tool's launcher
  without opening the browser, waits for the page and shows it. A tool already running is shown, not started twice.
- **Unpack** and **Save tool**: console tools. The command line is editable; press **Enter** or **Run**.
- The bar has **Stop**, **Reload**, **Open in browser** and **Show log**. Stop, closing the app or a crash of the app
  ends the tool and every process it started.

## Your game folder and your own tools

Every tool reads the game folder that `tools/th_unpack.py unpack --out <folder>` made. Set it once:
**Tools > Edit toolset.local.json**, then put the folder in `"game"` and **Tools > Reload**. Every tool then gets it
as `TH_GAME`.

`toolset.local.json` (next to `toolset.json`, not in git) may also set `"python"` (the python.exe for `{python}`),
`"env"` (environment of every tool) and add tools of your own (a tool with the title of a listed tool replaces it):

```json
{
  "game": "C:\\Games\\TwinHorizons",
  "env": { "TH_STORY_WORK": "C:\\Games\\story-work" },
  "tools": [
    { "title": "My tool", "exe": "C:\\path\\to\\tool.exe", "args": "--flag" }
  ]
}
```

Tool fields: `title`, `exe` (a `.cmd` runs through cmd.exe), `args`, `url` (a tool with a page), `env`, `note`.
Placeholders: `{root}` (repository folder), `{python}` (Python 3.10 or newer, found as `py -3` or `python`),
`{env:NAME}`.

## Icon

`app.ico` is drawn by `make_icon.py` (Pillow); no image goes in.
