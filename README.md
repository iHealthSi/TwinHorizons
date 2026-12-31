# Twin Horizons

An offline game for Windows and Android. No account required.

This repository contains the starter source for version **0.2.2** and the source for Twin Horizons Tools. It does not include the game library, game data or saves.

## For players

Version 0.2.2 uses a Windows executable or an Android APK and a matching data file for that platform. Each starter can open a local data file. Keep your saves when you update.

## For developers

| Folder | Contents |
|---|---|
| [starter](starter/README.md) | Shared startup code, data installer, packer and Windows launchers |
| [modkit](modkit/README.md) | Buildable source for Twin Horizons Tools, including its editors, local web server, and video export |

## Twin Horizons Tools

Open the tools on a computer and select your installed game folder. You can browse story content, preview models, edit a save or make a mod. Close the game before changing a save. For Android, use the game's save export and import.

You can build the tools from source with .NET 10. See the [build instructions](modkit/README.md) for the optional classic model renderer.

## Documentation

[Open the documentation index](docs/README.md) for the full player handbook and technical reference.

- [Install, update, and back up saves](docs/setup.md)
- [Use and create mods](docs/mods.md)
- [Setting and lore overview (spoilers)](docs/lore.md)

See the [MIT licence](LICENSE).
