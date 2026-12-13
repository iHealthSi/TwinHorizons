# Twin Horizons

An offline version of an old Android game with girls, guns and cafe management. Does not require any connection.

This repository contains only the publisher's own code: the **Twin Horizons Loader** app and a few tools. It contains
no game files. You need your own copy of the game files, provided separately.

## Setup Requirements

You need three things:

1. **The loader app**: `TwinHorizons-Loader-<version>.apk` from the **[Releases page](../../releases/latest)**
   (open it on the phone, then tap the `.apk` file under **Assets**).
2. **Your copy of the game files**, downloaded to the phone.
3. **An activation code** for your phone.

A 64-bit Android phone (almost every phone sold since 2017). Free space: about 20 GB during setup, about 14 GB afterwards.

## Installation

Follow these steps to install the software:

1. Install the loader APK and open **Twin Horizons Loader**. Approve, if Android asks to allow installs from your browser or file app.
2. **Activate**: tap **Share** or **Copy** and supply the device code to the publisher. You should receive your activation code back.
   Copy the code, tap **Paste**, then **Activate**. The loader reports whether the activation succeeded.
3. **Game files**: tap **Open game file** and pick your game file (the picker opens in Downloads). You can also tap
   the downloaded file in Files or in your browser's downloads to open the loader.
   This may take a couple of minutes. After it's done, the loader asks whether to delete the downloaded file. The game does not need it to run.
   You can tap **Delete it** to free space, or **Keep it**.
4. **Install**: tap **Install game**. Android asks once to allow installs from the loader: tap **Settings**, switch on
   **Allow from this source**, go back. If Play Protect warns about the app, tap **More details**, then
   **Install anyway**. Then confirm the install.
5. **Ready to play**: tap **Play**. The first start sets up the game data; it takes a few minutes.

Keep the loader installed: the game starts only when the loader on the same phone is activated.

## Update to a new version

1. Install the newest loader from the **[Releases page](../../releases/latest)** over the one you have.
   An older loader cannot install the game app from the update file and says a game file is missing.
2. Open the loader. Tap **Open update file** and pick the update file. One update file brings any older version
   up to date, also when you skipped versions.
3. The loader asks for a new activation code on each update. Get the new code, paste it into the loader, and tap **Activate**.
4. If the loader shows **Update game**, tap it and confirm. The loader builds the new game app from the installed
   one and the small part the update file carries.
5. Tap **Play**. The game keeps the files that did not change and installs the rest.

## Save Management

The start screen of the game has a **Manage saves** button. It offers the following functions:

- **Export** puts a copy of your save in `Download/TwinHorizons`.
- **Import** loads a save file you pick. Your current save is kept as a backup.
- **Load backup** puts back one of the last 7 daily copies or an earlier backup.

If the game cannot read the save at the start, it offers **New save** or **Save manager**. **New save** starts the game with a new clean save.

### Your save from the old offline app

If you played the old offline app before, get the update file from the
**[Save Migration](https://github.com/iHealthSi/TwinHorizons-SaveMigration)** page and open it in the old app. The old app
then copies your save to `Download/TwinHorizons-save`. In Twin Horizons, tap **Manage saves**, then **Import**, and
pick `TwinHorizons-save.json`. That page has all the steps.

## PC tools (no phone needed)

The PC tools are a save manager, a story editor, a Live2D viewer and a toolset window that holds them all. They work
from your own copy of the game files on a Windows PC. You need Python 3.10 or newer and the `cryptography` package
(`pip install cryptography`).

1. **PC id**: run `python tools/th_unpack.py id`, choose a password, and send the PC id it prints to the publisher with
   your name. You get an activation code back that also works on a PC with that password. Keep the password: a lost
   password means a new PC id and a new code.
2. **Unpack**: `python tools/th_unpack.py unpack <your game files> --code <your activation code> --out <game folder>`.
   Give the full game file; later, give each update file. Extra files for the PC tools go in the same command.
   `python tools/th_unpack.py check --game <game folder>` checks the folder later.
3. **Start**: build the toolset with `pc\toolset\build.cmd`, start `pc\toolset\out\TwinHorizons-Toolset.exe`, set your
   game folder under **Tools > Edit toolset.local.json**. Or start a tool on its own: each folder in `pc/` has a
   launcher (`.cmd`) and a README; every tool takes `--game <game folder>`.

The story editor's characters and the Live2D viewer need the Live2D Cubism Core, which we may not ship: each tool
tells you where to download it and where to put it.

## Repository content

Only the publisher's own code. No game files, copyrighted material or assets.

- `loader/`: the Twin Horizons Loader app. Build: `python loader/build.py --help` (Android build-tools, `android.jar` 34+, a JDK 17+).
- `tools/`: the publisher's tools, the PC unpack tool (`th_unpack.py`) and a save tool for a PC:
  `python tools/th_save.py --help` (adb and USB debugging; back up, restore or wipe the save).
  Tests: `python tools/test_th_save.py`, `python tools/test_th_unpack.py`.
- `pc/`: the PC tools (`save-manager/`, `story-editor/`, `l2d-viewer/`, `toolset/`), each with its README and tests.

Licence: see [LICENSE](LICENSE).
