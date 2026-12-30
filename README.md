# Twin Horizons

An offline game for Windows and Android: one game, two stories, no account and no connection.

This repository contains the starter source for version **0.2.19** and the tools for the earlier Android app. It does not include the game library, game data or saves.

## For players

Version 0.2.19 uses a Windows executable or an Android APK and a matching data file for that platform. Each starter can open a local data file. Keep your saves when you update.

The 0.0.8 loader and activation codes belong to the earlier Android app. They cannot install 0.2.19.

## For developers

| Folder | Contents |
|---|---|
| [starter](starter/README.md) | Shared startup code, data installer, packer and Windows launchers |
| [pc](pc/README.md) | Windows tools for the earlier app, including the save manager, story editor and model viewer |
| [tools](tools/) | Pack, unpack and save utilities for the earlier app |

The [earlier source and installation guide](../../tree/c26a595ccd6dad70675f60aeb7276e76983edc7a) remain available for 0.0.8. The tools in this repository do not edit 0.2.19 saves.

See the [MIT licence](LICENSE).
