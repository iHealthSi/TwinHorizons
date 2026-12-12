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

Free space: about 20 GB during setup, about 14 GB afterwards.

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

1. Open the loader. Tap **Open update file** and pick the update file.
   If you skipped an update, pick every update file you missed (you can pick several at once).
2. The loader asks for a new activation code on each update. Get the new code, paste it into the loader, and tap **Activate**.
3. If the loader shows **Update game**, tap it and confirm.
4. Tap **Play**. The game keeps the files that did not change and installs the rest.

## Save Management

The start screen of the game has a **Manage saves** button. It offers the following functions:

- **Export** puts a copy of your save in `Download/TwinHorizons`.
- **Import** loads a save file you pick. Your current save is kept as a backup.
- **Load backup** puts back one of the last 7 daily copies or an earlier backup.

If the game cannot read the save at the start, it offers **New save** or **Save manager**. **New save** starts the game with a new clean save.

## Repository content

Only the publisher's own code. No game files, copyrighted material or assets.

- `loader/`: the Twin Horizons Loader app. Build: `python loader/build.py --help` (Android build-tools, `android.jar` 34+, a JDK 17+).
- `tools/`: the publisher's tools, and a save tool for a PC: `python tools/th_save.py --help` (adb and USB debugging;
  back up, restore or wipe the save). Test: `python tools/test_th_save.py`.

Licence: see [LICENSE](LICENSE).
