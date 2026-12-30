# Twin Horizons

An offline game for Windows and Android: one game, two stories, no account and no connection.

This repository contains the starter source for version **0.2.19** and the shared source for Twin Horizons Tools. It does not include the game library, game data or saves.

## For players

Version 0.2.19 uses a Windows executable or an Android APK and a matching data file for that platform. Each starter can open a local data file. Keep your saves when you update.

The 0.0.8 loader and activation codes belong to the earlier Android app. They cannot install 0.2.19.

## For developers

| Folder | Contents |
|---|---|
| [starter](starter/README.md) | Shared startup code, data installer, packer and Windows launchers |
| [modkit](modkit/README.md) | The editor interface, local web server and video exporter for Twin Horizons Tools |

## Twin Horizons Tools

Open the tools on a computer and select your installed game folder. You can browse both stories, preview models, edit a save or make a mod. Close the game before changing a save. For Android, use the game's save export and import.

The tools need the game file adapters supplied separately. The shared project here builds a library. It does not contain those adapters or the game data.

## Earlier Android app

The [0.0.8 source, Python utilities and installation guide](../../tree/c26a595ccd6dad70675f60aeb7276e76983edc7a) remain available. Use them only with that version.

See the [MIT licence](LICENSE).
