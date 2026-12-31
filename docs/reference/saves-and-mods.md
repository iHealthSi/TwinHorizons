# Save and mod format reference

This page describes the behavior of the files that Twin Horizons and its tools use. Start with the [setup guide](../setup.md) if you only need to move a save, or the [mod guide](../mods.md) if you are making your first mod.

## Save operations

| Operation | Input | Result |
| --- | --- | --- |
| Export in the game | Current progress | A separate save file you can keep or transfer |
| Import in the game | A supported save export | The exported progress becomes active. The game keeps a backup of the previous save. |
| Open an export in the tools | A copy of a save file | The tools can view or edit the imported copy. |
| Edit a live save in the tools | A supported Windows install | The tools write the edited save and preserve a backup. Close the game first. |
| Restore a backup | A backup listed by the game or tools | The selected progress becomes active. |

Use the game's export and import flow for Windows-to-Android or Android-to-Windows transfers. To edit an Android save, export it first. Move the export to Windows, edit it in the tools, then import the edited export on Android.

An export is a versioned JSON document. It can group several sections of progress and settings-related state. Use the game or the tools to edit it so the format version and section keys stay intact. Keep device preferences such as display and sound in the game settings.

## Mod files and load order

| File or folder | Scope | Purpose |
| --- | --- | --- |
| mod.json | One mod | Declares format version, display name, version, author, and description |
| text.json | One mod | Maps story or interface keys to replacement text |
| files/ | One mod | Holds file replacements at their installed relative paths |
| mods.json | Installation | Records mod order and which entries are disabled |

The release uses mod format 1. A mod may provide only metadata and text, only metadata and files, or both kinds of changes. Using keys from the Story tool is the easiest way to create a text-only mod.

File replacements match paths relative to the game data directory. Text replacements match the key and section. Keep these names exact. If two active mods replace the same path or text key, the later mod wins. Restart the game after changing mod order or contents.

A ZIP can carry a mod to another installation. Put the manifest in the mod folder, import the ZIP from **Settings > Mods**, and enable it. Mods can replace supported game data and existing models. They're a data format for player changes.

## Check compatibility before sharing

- Make an export of your save before testing changes that affect progress.
- Check the mod on a clean install with only that mod enabled. Add any intended companion mods afterwards.
- State which game version you tested and describe the files or text you changed.
- Share your own replacements or files you have permission to distribute.

Return to the [documentation index](../README.md).