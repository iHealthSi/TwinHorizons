# Security Policy

Twin Horizons is an offline game for Windows and Android. It has no accounts, no server and no online play. This policy covers the game, its starter and data packs, Twin Horizons Tools and the other source in this repository.

## Supported versions

Security fixes go into the latest release. At the moment that is v0.2.2. Older releases (v0.0.x and the old Android app) are not supported.

## Reporting a problem

Most bugs are not security problems. Crashes, wrong text, a stuck stage, a broken tools screen and performance problems should be reported in a public issue, using the bug report form. Public reports let other people check them and help the project.

Report privately only when a problem could hurt another player's device, files, save or privacy before a fix is available. Examples:

- a malicious mod, save or data file that can run code, write outside the game folder or read files it should not;
- the Twin Horizons Tools local server being reachable or controllable from a webpage or another machine;
- the game collecting or sending data anywhere without the user's explicit action, or exposing files it should not read.

Do not open a public issue with details of one of these before it is fixed. Use GitHub's private vulnerability reporting from this repository's Security tab when it is available. Otherwise, email twinhorizons@tutamail.com.

Please include the version and platform (Windows or Android), what the problem is and who it can affect, and the steps to reproduce it. A proof of concept helps. Do not attach game files, saves, keys or other private data. Please give the maintainers time to look at the report before making it public.

When the fix is out, the problem may be described in the changelog. This is a volunteer project: there is no bug bounty.

Why this split: there is no central server to protect, so most of the code can be discussed openly. A report is private only when the details could help someone harm a player before the fix exists — for example by loading a malicious file. Ordinary bugs lose useful review and visibility when they are sent privately.

## Data and network

Twin Horizons is built to work offline. In the game itself:

- there are no accounts, advertising, analytics or telemetry, and no crash reporter;
- the Android player app has no internet permission (its only declared permission is VIBRATE);
- the game does not connect to a server. Saves, settings and logs stay on the device: on Windows in the game's folder, on Android in the app's storage;
- the game writes a problem report only when the player opens **Report a problem** (F8, the button or the tab) and chooses to keep or copy it. The report is stored locally. It can contain the player's description, a screenshot, the current and opening saves, settings, computer details, open windows, server-call records, errors and logs. Nothing is sent by the program; the player decides whether to share the file;
- Twin Horizons Tools runs a local server only on 127.0.0.1 for its own page and makes no other connections. Video export uses the FFmpeg program installed on the same computer;
- downloads and updates are started by the player from a web browser. Neither the game nor the starter checks for updates or contacts a server by itself.

If you find unexpected network traffic, or any collection or sending of data without the user's explicit action, treat it as a security problem and report it privately as described above.
