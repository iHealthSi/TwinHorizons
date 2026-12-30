# Twin Horizons

An offline game for Windows and Android: one game, two stories, no account and no connection.

This repository holds only the publisher's own code. It contains no game files, no code of any other game and no artwork but our own logo.

| Folder | What it is |
|---|---|
| [`starter/`](starter/README.md) | the program that a player starts: the first screen, which takes the game file and unpacks it, the logo, and the Windows files around it. The game itself is a library in the game file and is not here |
| [`pc/`](pc/README.md) | tools for a Windows PC: save manager, story editor, Live2D viewer, and a window that holds them all |
| `tools/` | the unpack tool and the save tool that the PC tools use |

## For players

One small file for each platform is planned for the [Releases page](../../releases/latest). It asks for the game file, which you bring yourself, and says what to do.
The release that is there now (0.0.8) belongs to the earlier app.

## The earlier app

Up to 0.0.8 the game was a different app with a loader and activation codes. It is no longer developed. Its code and guide are in the branch [`legacy`](../../tree/legacy).
The PC tools still read its files; they are being changed over to the current game.

Licence: see [LICENSE](LICENSE).
