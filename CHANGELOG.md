# Changelog

This changelog covers the public GitHub releases. The previous public release was v0.0.8 (2026-12-26); v0.2.2 is the next one.

## v0.2.2 — 2027-01-01

Twin Horizons is now one offline program for Windows and Android, with two stories in it: NEXT HORIZON and FIRST HORIZON.

### One game for Windows and Android

- Windows is supported for the first time. The same program, features, fixes and version number are on Windows and Android.
- Both stories are in the same program: NEXT HORIZON (the newer game) and FIRST HORIZON (the 2017 game). FIRST HORIZON stays hidden until the end of chapter 1 of NEXT HORIZON. After that, the two can be crossed between from the title screen.
- FIRST HORIZON is playable: its title music, opening animation, lessons, all 112 normal stages from 3-1 to 11-12, and its side modes. Played to a result by the test player: Bounty Hunt, Experience Hunt, the three exercises, Abyss Battlefield, Absolute Domain, White Operation 1 to 20, New Year Heist, Begonia Project zone 1-A, Rampage Operation, Star Night Watchman 1 and 2, Trauma Response Group 1 and 2, a co-op stage, and Full Territory Defense to wave 15.
- NEXT HORIZON: all 162 campaign stages of difficulty 1 were won by the test player, plus story 6-1, an event stage, Data Drill, bounty, Rescue Operation, Phantom Vanguard and Dark Sphere.
- The experience choice (Free to play, Monthly budget, Whale) is made once for both stories. The monthly ¥1000 allowance and FIRST HORIZON's VIP level are shared between them.
- A shared opening film and title screens were made for Twin Horizons, including the water logo, the world reveal and the dark cafe title. Both stories can use the same settings window.
- A new player can start from an empty save and play the opening and the first stages in both stories.

### Install, data and saves

- The small starters — `TwinHorizons.exe` on Windows and `TwinHorizons.apk` on Android — now contain only our own code and open-source parts. The game data is installed from a matching data pack: `` for Windows or `` for Android. Use **Open File** on the first screen to choose the pack; setup then works offline.
- Setup can be stopped and resumed. The starter keeps going from where it stopped and only writes the files or blocks that changed.
- On Windows the game lives in one folder next to the starter (bin, assets, saves and mods). It needs no installation, no internet after setup, and the folder can be moved. It must be in a place where the game can write.
- **Manage saves** (title screen and Settings): export, import (also a save from Android), load a backup, new game. Both stories use one save set; seven daily backups are kept. A second copy of the game on the same save is refused.
- A save cannot be written half way: a call that fails changes nothing. Writes are retried when another program holds the file, and a failed write is reported. Saves and settings are written in a folder the player can find.
- The release icon is the Bad Hedgehog. The game has no internet permission on Android and no server emulation on either platform.
- A save exported on Android can be imported with **Manage saves** on Windows, edited, and exported back.

### Controls and settings

- Windows: W A S D walk; the mouse aims; left mouse button shoots; Space shoots where the game aims; 1 2 3 or Q E R cast skills (hold to aim, release to cast); Shift or mouse button 4 dashes; right mouse button locks onto the enemy at the cursor; F calls the helper; T is Auto Mode; Esc pauses or goes back; F11 or Alt+Enter is full screen; F and J play the music game.
- **Settings > Keys** changes the keys in both games. A controller uses the same layout in both stories. Touch controls are off by default on the PC and can be turned on in Settings > Operation.
- One settings window (F10, or the Settings button of either game) covers screen (window, borderless, full screen, resolution, frames, V-Sync), picture, sound, controls and sound levels for both games.
- The lessons now name the real key or button. The overlay that showed every key over the first fight was removed.
- Skills can be aimed and cast at the cursor; the dash goes in the direction of the held keys; the lock-on ring shows the target. A fight without Auto Mode pauses when the window loses focus.
- Auto Mode can walk around walls to reach an enemy when no target is in sight. It won all 162 campaign stages of difficulty 1.
- Touch, a controller and the keyboard all work on Android as well. The Android app supports two fingers, the on-screen keyboard and the back gesture, and does not close when the phone is turned.

### Fixes and stability

- Fixed black bars and masks in stories and movies; missing window shapes; coloured garbage and dark squares at screen changes; pictures drawn out of order or in front of the wrong window; and the repeated stage fade-in in FIRST HORIZON.
- Fixed the hangs and crashes found by review: the `TextFit` black-hole hang, runs that never ended in loop and tween code, the two FIRST HORIZON prologue hangs, the 1-7 friend call crash, a save lock after White Operation, and crashes after a failed component, tween or timer.
- Fixed two music tracks playing at once, loop tails that never stopped, delayed sounds, and the music crossing between the two stories.
- Fixed camera shake stepping, Live2D motion blending, hair and cloth stepping, cutscene camera movement and reflections.
- Fixed the loading bar so it runs evenly and never goes backwards; loading is now prepared on several cores, which cut the longest stops (for example FIRST HORIZON's cafe from 3.6 s to 0.5 s and its 1-1 load from 1.1 s to 0.4 s).
- Fixed a memory leak that grew with every stage, and the memory of old pictures and prefab files. After 20 different stages in one run the game held about 4.5 GB instead of 5.2 GB; the video memory for 272 card pictures fell from 2,590 MB to 814 MB.
- The game now runs significantly faster: a fight at 1600x900 went from 106/79 to 195-277/139-169 frames a second (first/second half) on the test PC, with 158-167 at 3840x2160. FIRST HORIZON runs at about 220.
- Windows locale fixes: saves and tables no longer break with a decimal comma or another calendar. Damaged saves and files that cannot be written now say so. Window size and full-screen state are kept.
- Many save and game-data reads were fixed so a number keeps its type across saves; rules that depend on a number no longer read 0.
- Fixed the screens and transitions that showed the wrong piece: tutorial rings and skill buttons on scaled windows, girls and particles out of draw order, and the wrong screen after a story or movie.
- Fixed content and UI faults: star chests and gift-pack limits; the 04:00 refresh while the game is open; event and club missions; letters at login; comic panels; held parameters in stories; the card-draw camera and the missing girls in draw rooms; large pictures kept only once.
- FIRST HORIZON fixes: Battlefield Processor; module levelling, taking apart and exchange; Synthesizer; the daily count 17; a boss or climb fight over 04:00; clocks in the future; goods over 9,999 refused before payment; Abyss Battlefield reward and boss; Escape and B closing windows; Auto-Aim being one switch in the pause menu and settings.
- English text for FIRST HORIZON was cleaned up (10,609 lines), and 474 story lines that showed only a number after an answer are back.
- Android: fixed long-screen scaling; the skill that could be cast by a home swipe; changing text losing its letter fixes; the lesson mentioning a mouse; the unreadable experience choice; screen going dark after an update; play time counting background hours; a full disk stopping the start.
- The opening film was compressed to 1280x720 for the rich movies, removing a 25 ms frame cost; shaders are compiled ahead of time; the frame pacing is fixed.
- The Android drawing thread and the engine template now wait for each other when the phone is turned, so rotating the phone no longer freezes the game. Screen memory was lowered and the game now holds a steady frame rate on the test phone.
- FIRST HORIZON content corrections: stage 1-7's friend call, the 1-4 lesson's missing third weapon, the 3-6 module cores, co-op message decoding, the new-weapon window, and many text and UI faults.
- Fixed "MESSAGE NOT FOUND" battle text, missing English titles, talking tiles and the other text shown in the wrong place; over 10,000 FIRST HORIZON lines were corrected.

### Mods

- Both stories read mods from the `mods` folder beside their saves. A mod can replace text, pictures, sounds and Live2D models; Settings > Mods switches, orders and adds them.
- Mod format: `mod.json`, `text.json` and a `files/` folder. A mod can be shared as a ZIP and installed in Settings > Mods. A mod never contains programs; mods only replace data.
- Mods can be made and exported with Twin Horizons Tools.

### Twin Horizons Tools

- New unified program: one web interface in the browser for saves, story, models and mods. It replaces the old Python tools and the old toolset.
- Saves: outfits, mood, experience mode, bulk edits, unlocks with the stages before them, backup restore, VIP level and clamped EXP.
- Story: stage talk, phone chats, playback with pictures, sound and Live2D, and search results that open where the line is played.
- Models: loops, sequences, expressions, tap reactions, loop video export to WebM; FIRST HORIZON and Spine models; base bodies; the Hall, Sky, Snow and Shards titles; skin-tone and blush patches for base bodies; classic idle, touch, tap zones and layers.
- It reads an installed Windows v0.2.2 game folder (the one the starter creates). Android saves are edited through the game's export/import flow. The source builds with .NET 10; video export needs FFmpeg with libvpx-vp9.
- Not brought back: talking to a phone (the game's own export/import does that), the Sky title's particles, and animated rendering of the earlier City title. The Linux build exists but was not started.

### Release checks

- PcTests 828 passed (1 skipped), UiTests 1,956 passed, ModKitTests 12 passed, texture-patch tests 5 passed, classic-view tests 7 passed, delivery tests 21 passed, uploader tests 16 passed, FIRST HORIZON tiers 99 passed, isolation 0 ties.
- Clean installs from the release packs were tested on Windows and Android, and both stories are present in each.
- The test PC: Intel Core Ultra 9 290HX Plus, 64 GB RAM, NVIDIA GeForce RTX 5090 Laptop GPU. The test phone: Samsung Galaxy S24+ (Exynos 2400), Android 17, 2340x1080.
