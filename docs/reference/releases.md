# Release and installation reference

Twin Horizons v0.2.2 ships for Windows and Android. On each platform, a starter installs the matching data pack and starts the game. Keep the two files for your platform together through setup.

| Platform | Starter | Matching data pack |
| --- | --- | --- |
| Windows | TwinHorizons.exe |  |
| Android | TwinHorizons.apk |  |

The starters have separate builds because the platforms use different runtimes and native libraries. An Android data pack and a Windows starter are incompatible. A starter can run setup after you download the two files. It can also start the installed game offline.

## What each file does

**Starter.** The starter opens the setup screen, checks the selected local data pack, and installs the game files. On later runs it checks the installation and starts the game.

**Data pack.** The pack contains the files installed by setup. Keep the filename intact so you can identify its platform and version. Select the pack with **Open File** inside the game.

**License notices.** The starter release has a companion ZIP with the third-party licenses for the runtimes and libraries that come with the starters.

**Tools.** Twin Horizons Tools is a separate Windows program. It reads an existing installation. It does not install game files. See the [tools reference](tools.md).

## Update an existing install

1. Use **Manage saves** to export a backup.
2. Use the starter and data pack for the new release and for the same platform.
3. On Windows, keep the updated starter in the existing game location. On Android, install the updated APK over the current Twin Horizons app.
4. Start the game. If it requests new data, select the matching pack and wait for setup to finish.

Game data and saves have separate locations. Windows keeps a game folder beside the starter, with separate areas for binaries, assets, and saves. Android keeps the live save inside the app. To move progress, use the exported file. See [save behavior](saves-and-mods.md).

## Check a setup problem

| Symptom | What to check |
| --- | --- |
| The installer rejects the pack | Check the platform and version in both filenames. Download the matching pack if they differ. |
| Windows setup cannot write files | Move the starter to a normal folder you can write to and try again. |
| Setup stops before installation finishes | Reopen the starter and select the same local pack. Keep the pack until installation has finished. |
| The tools do not find the game | Finish game setup first. Select the Windows game folder that contains the installed data. |
| A save is missing after a move | Import the save export from **Manage saves**. Copying only the starter or the data pack does not move progress. |

Return to the [documentation index](../README.md) or follow the [player setup guide](../setup.md).