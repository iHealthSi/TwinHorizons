# Make a Twin Horizons mod

A mod can replace text, pictures, sounds, or an existing model. The game reads mods at startup. Restart the game after you install, enable, disable, or reorder a mod. When two mods replace the same file or text, the later mod wins.

## Make and install a mod

1. Start Twin Horizons Tools and select your Windows game folder.
2. Open **Mods** and make a mod. Select that mod before editing.
3. Use **Story** to find a text key and edit the line. Use **Models** to preview a model or import a replacement for an existing model.
4. Export the mod as a ZIP from **Mods**. To install a mod ZIP, use **Settings > Mods** in the game.
5. Enable the mod and restart the game.

Only share changes and files you have permission to distribute.

## Folder layout

The `mods` folder sits beside `saves`. A mod has its own folder. Keep `mod.json` at its root.

```text
mods/
  example/
    mod.json
    text.json
    files/
  mods.json
```

`mod.json` describes your mod.

```json
{
  "format": 1,
  "name": "Example",
  "version": "1.0",
  "author": "",
  "about": "A sample text change"
}
```

`text.json` is optional. Use the key and section shown by the Story editor. This example uses a placeholder key.

```json
{
  "next": {
    "example.key": "See you at the café."
  }
}
```

Put file replacements under `files/`, using their paths relative to the installed data directory. The game writes `mods.json` to remember mod order and which mods are disabled.

A mod can replace an existing model. It cannot add a new playable character. Package supported data files, such as JSON, text, images, or model data. The game ignores executable code in a mod.

See [installation and save management](setup.md) or [the ModKit build guide](../modkit/README.md).
