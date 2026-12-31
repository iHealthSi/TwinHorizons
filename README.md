# Twin Horizons

A decompilation of a certain game about girls, guns and running a cafe business. Currently supports Windows and Android.
This version works offline with no server emulation. Save data is local.

This repository contains the starter source for version **0.2.2** and the source for Twin Horizons Tools. It contains only original code and does not include the game library, game data or saves.
You must provide original game resources on your own.

## For players

Version 0.2.2 uses a Windows executable or an Android APK and a matching data file for that platform. Each version uses its own data file to work.

See [CHANGELOG.md](CHANGELOG.md) for everything that changed since the last public release, v0.0.8.

## System requirements

These are estimates. The game has been tested on one Windows laptop and on a Samsung Galaxy S24+ (Exynos 2400, Android 17, 2340x1080). Other hardware has not been benchmarked.

### Windows

| | Minimum | Recommended |
|---|---|---|
| System | Windows 10 or 11, 64-bit | Windows 11, 64-bit |
| Processor | 4-core 64-bit x86 CPU | 6 cores or more |
| Memory | 8 GB RAM | 16 GB RAM |
| Graphics | Vulkan or DirectX 12, 2 GB video memory | Vulkan or DirectX 12, 4 GB video memory |
| Storage | About 15 GB free after setup | SSD, with room for the 7.8 GB data pack during setup |
| Display | 1280 x 720 | 1920 x 1080 |

A graphics card of the GeForce GTX 1650 or Radeon RX 570 class is estimated to give 60 frames a second at 1080p. Keyboard and mouse, a controller, or touch controls can be used.

### Android

| | Minimum | Recommended |
|---|---|---|
| System | Android 7.0 or newer, 64-bit ARM (arm64-v8a) | Android 13 or newer |
| Processor | 64-bit ARM | A recent flagship-class phone (Snapdragon 8 Gen 2 or Exynos 2400 class) |
| Memory | 4 GB RAM | 6 GB RAM or more |
| Graphics | Vulkan | Vulkan |
| Storage | About 16 GB free during setup (5.9 GB data pack and 10.2 GB installed game) | More free space for saves and mods |

## For developers

| Folder | Contents |
|---|---|
| [starter](starter/README.md) | Shared startup code, data installer, packer and Windows launchers |
| [modkit](modkit/README.md) | Buildable source for Twin Horizons Tools, including its editors, local web server, and video export |

## Twin Horizons Tools

Open the tools on a computer and select your installed game folder. You can browse story content, preview l2d models, edit a save or make a mod. 
Tools are currently only provided for the Windows version. Tools read the installed Windows game folder that the starter creates.
Use the starter first to unpack the data.

You can build the tools from source with .NET 10. See the [build instructions](modkit/README.md) for the optional classic model renderer.

## Documentation

[Open the documentation index](docs/README.md) for the full player handbook and technical reference.

- [Install, update, and back up saves](docs/setup.md)
- [Use and create mods](docs/mods.md)
- [Setting and lore overview (spoilers)](docs/lore.md)

See the [MIT licence](LICENSE).
