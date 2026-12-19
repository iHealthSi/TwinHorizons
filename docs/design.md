# Twin Horizons: design

Status 2026-12-12: version 0.0.1, first release of this layout.

## Parts

| Part | Where it lives | Contains | Public? |
|---|---|---|---|
| Loader app (`loader/`) | this repository | our code, our publisher public key, our icon | yes |
| Pack tool (`tools/th_pack.py`) | this repository | our code | yes |
| Docs (`docs/`, `README.md`) | this repository | our text | yes |
| Release file (`TwinHorizons-<version>.thpack`, and an update file per update) | the publisher's storage, handed to players | every game file: game APK, game data, server, our patches, all encrypted | no (encrypted) |
| Publisher private key, content keys, activation list | the publisher's PC only | signing and decryption secrets | never |

Rule: nothing in this repository comes from the game. Everything that holds game files or is built from them goes
into the encrypted release file.

## What a player has

1. The loader app (`TwinHorizons-Loader.apk`, from this repository's releases).
2. The release file `TwinHorizons-<version>.thpack`, and later one update file per update.
3. An activation code from the publisher, made for that player's phone.

Nothing else: no PC, no other app, no network for the game data.

## Release file (`.thpack`)

One file that carries `release.thp` and the `.thp` files of a release. A full release file carries every file; an
update file carries only the files that are new since the previous release. The loader unpacks it into its own
storage (`files/release/` of the loader app); after that the player can delete the downloaded file.

Layout (big-endian), format `THR1`:

```
"THR1"                 4 bytes
sequence               u32 (the release's sequence)
kind                   u8: 0 full release, 1 update
release id             u16 length + UTF-8
count                  u32
count times:           u16 length + file name (ASCII, a plain *.thp name, never a path), u64 size, SHA-256 (32 bytes)
the files' bytes       in the same order; release.thp comes last
```

Unpacking: a file already unpacked with the same name and size is skipped (names carry the content hash). A new
file is written as `<name>.part`, checked against its SHA-256 and renamed. `release.thp` is renamed last, after every
other file arrived whole, and only when the file's sequence is not lower than the unpacked release's: opening an
older release file never takes a player back. After the loader reads a signed release, it deletes the unpacked files
that release no longer lists. The SHA-256 in the header only finds broken downloads early; the protection is the
encryption and the signatures below.

## Release folder (the publisher's side)

`th_pack.py release` writes a folder; `th_pack.py pack` puts it into the release file. The loader's own storage
holds the same files after unpacking.

```
release-<version>/
  release.thp          the release index (fixed name; each release replaces it)
  g-<16 hex>.thp       the game APK
  p-<16 hex>.thp       game data packs (zip, stored, at most 180 MiB before encryption)
  s-<16 hex>.thp       the game server payload (zip)
```

The `<16 hex>` part is the start of the SHA-256 of the file's plain content. A file that did not change keeps its
name, so a new release adds only new files. Names tell nothing about the content.

### `release.thp` (after decryption)

UTF-8 JSON:

```json
{"format": "twin-horizons-release", "version": 1, "body": "<base64>", "signature": "<base64>"}
```

`signature` is SHA256withRSA over the `body` bytes, made with the publisher key. The loader checks it with the
publisher public key it carries (`loader/res/raw/publisher.der`). `body` is UTF-8 JSON:

```json
{
  "release": "th-0.0.1",
  "sequence": 1,
  "game": {"file": "g-….thp", "size": 0, "sha256": "…", "versionCode": 10144, "launcher": 1, "label": "Twin Horizons"},
  "manifest": "<base64 of the game's data manifest>",
  "manifestSignature": "<base64>",
  "files": ["g-….thp", "p-….thp", "s-….thp"]
}
```

- `game`: the game APK the loader installs. `launcher` is the loader protocol version the APK speaks.
- `manifest`: the game's own signed data manifest (kind `full`), with the same publisher key. Each pack row has
  `"url": "loader:<pack id>"`; the server payload row has `"pack": "<pack id>"`. The game checks this signature itself.
- `files`: every `.thp` file this release needs. The loader deletes unpacked files that are not in this list.

## Encrypted file format (`.thp`, version 1)

Header, 48 bytes, all integers big-endian:

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | magic `THP1` |
| 4 | 8 | key id: first 8 bytes of SHA-256 of the content key |
| 12 | 1 | chunk size as a power of two (20 = 1 MiB) |
| 13 | 3 | zero |
| 16 | 16 | random salt |
| 32 | 8 | plain size in bytes |
| 40 | 8 | zero |

Body: the plain content cut into chunks of the chunk size (the last one shorter; an empty file has one empty chunk).
Each chunk is AES-256-GCM ciphertext followed by its 16-byte tag.

- File key: HKDF-SHA256(input = content key, salt = header salt, info = `twin-horizons pack v1`, length 32).
- Nonce of chunk `i`: 4 zero bytes, then `i` as 8 bytes.
- Associated data of chunk `i`: the 48 header bytes, then one byte: 1 for the last chunk, else 0.

A cut, reordered or extended file fails the tag check. The host sees only random bytes and the 48-byte header.

## Keys

| Key | Kind | Where |
|---|---|---|
| Publisher key | RSA 2048, signs `release.thp` bodies and game manifests | private: publisher's PC; public: in the loader and in the game APK |
| Content key | 32 random bytes, encrypts `.thp` files; a new one for each release | publisher's PC (`keys/content-<id>.key`, the key ring); on phones only inside an activation |
| Device key | RSA 2048 in the phone's Android Keystore, made by the loader | never leaves the phone's secure hardware |

Each release encrypts its new files with a new content key. Files that did not change keep the key they were made
with, so a release can hold files of several keys. The header of each `.thp` file names its key.

### Activation (one per player and phone, renewed with each release)

1. The loader shows the phone's **device code**: `THD1-` + base64url of the device public key (X.509 SubjectPublicKeyInfo).
2. The player sends it to the publisher.
3. The publisher runs `th_pack.py activate --device-code … --keys keys/ --name …`. The tool makes the
   **activation code** `THA2-` + base64url of three parts:
   - 256 bytes: a random 32-byte AES key, encrypted with RSA-OAEP (SHA-256, MGF1 SHA-1) to the device key;
   - 12 bytes: the AES-GCM nonce;
   - the AES-256-GCM ciphertext (associated data `THA2`) of
     `02 | key count (1) | (key id (8) | content key (32)) × count | name (UTF-8, at most 64 bytes)`.

   The code carries every content key of the key ring. The tool adds a line to `keys/activations.csv`
   (date, name, device code, key ids).
4. The player pastes the activation code into the loader. Only the phone that holds the device key can open it.

The loader keeps the activation code, not the content keys. It opens a content key in memory when it needs it.
A new code adds its keys to the ones the loader already has.
A copied activation code does nothing on another phone. A new phone, a factory reset or a reinstall of the loader
needs a new activation. For a new release, `th_pack.py activate-all --keys keys/ --log keys/activations.csv --out <file>`
makes a new code for every device code in the log.

### PC use: PC id and THA3 (2026-12-13, Alex: one code per player, option B "with a password")

A player with only a PC (no phone) uses the PC tools. Rules: no separate PC code; no emulator. The player's one code
also opens on a PC, protected by a password the player chose.

1. `th_unpack.py id`: the player picks a password; the tool prints the **PC id** `THP1-` + base64url of
   `01 | N log2 | r | p | salt (16) | X25519 public key (32) | first 4 bytes of SHA-256 of all before`. The private key
   is scrypt(password, salt, N, r, p, 32 bytes) (default N = 2^17, r = 8, p = 1), so the same password gives the same
   key on any PC; the salt travels in the id and comes back in the code.
2. The player sends the PC id (and the device code if they also have a phone). The publisher runs
   `th_pack.py activate --name … [--device-code THD1-…] --pc-id THP1-…`: a **THA3** code. A phone-only player keeps
   THA2 (every loader reads it).
3. THA3 = `THA3-` + base64url of `03 | flags (1 phone part, 2 PC part) | nonce (12) | [phone part] | [PC part] | ring`:
   - ring key R: 32 random bytes; ring = AES-256-GCM(R, nonce, the THA2 ring bytes, associated data `THA3` + every
     byte before the ring);
   - phone part (256): RSA-OAEP (SHA-256, MGF1 SHA-1) of R for the device key, as THA2;
   - PC part (143): `N log2 | r | p | salt (16) | PC public (32) | one-time public (32) | nonce (12) | AES-GCM(W, R)
     (48, associated data "THA3 pc")`, W = HKDF-SHA256(X25519(one-time, PC), salt = one-time public + PC public,
     info `twin-horizons pc slot v1`).
4. `th_unpack.py unpack <files> --code THA3-… --out <game folder>` asks for the password, opens the PC part, checks
   the publisher signatures and writes the game folder: `data/` (the release data, each file checked against the
   signed manifest), `game.apk`, `extra/<id>/`, `release.json`, `manifest.json` + `manifest.sig`. Update files go on
   top (kept files are not unpacked again); the tool never goes back to a lower sequence without `--force`.

Loader 0.0.6 reads THA3 (its phone part; a PC-only code is refused with a message). Loaders 0.0.1 and 0.0.5 read only
THA2: a release that hands out THA3 codes to phone players ships loader 0.0.6 in the same GitHub release.
Exposure: the PC part is a password-protected copy of the content keys; a leaked code alone opens nothing; a leaked
code plus its password opens the files on any PC (as a player can already read the installed data on their phone).

### Extra files (THX1)

Optional files for the PC tools, same container as the release file with magic `THX1` (the loader refuses them):
`th_pack.py extra --input DIR --id ID --label TEXT --key … --sign … --out TwinHorizons-<id>.thpack`. Inside: stored
zips of DIR (`x-<sha16>.thp`, at most 180 MiB each, THP1 with the content key) and `release.thp` = a signed index
(format `twin-horizons-extra`: id, label, every zip with its size, SHA-256 and file list). The PC unpack tool writes
them to `<game folder>/extra/<id>/`.
- `pc`: the names map (save manager), the card table (Live2D viewer), the official English text tables and the stage
  talk list (story editor): data the public tools would otherwise need a private table reader for.
- `classic`: the 2017 client for the story editor's Classic tab.

## Loader and game

The loader (`app.twinhorizons.loader`) and the game (`app.twinhorizons.game`) are two apps. The game starts only
with the official loader on the same phone.

| Call | From | To | What |
|---|---|---|---|
| Install game | loader | Android installer | the decrypted game APK, streamed into an install session |
| Play | loader | game start screen (explicit intent) | opens the game |
| `status` (provider call) | game | loader | activated or not, release id, sequence, key id of the release |
| `content://app.twinhorizons.loader.data/release/manifest`, `/release/signature` | game | loader | the game manifest and its signature |
| `content://app.twinhorizons.loader.data/pack/<id>` | game | loader | one decrypted pack, streamed through a pipe |

The loader answers only the game package with the game's signing certificate. The game accepts the loader only
when its signing certificate is the pinned loader certificate. A loader built from this source by someone else
has another certificate and is refused.

The publisher's own test phone can run the game without the loader: a developer unlock file, signed with the
publisher key for that one phone, lets the game read unencrypted data from its own folder.

## Saves

The save is one file in the game's private storage. It is not part of the game data, and no update touches it.

- The game keeps one copy a day of the last 7 days next to it.
- **Manage saves** (a button on the start screen):
  - **Export**: writes a copy of the save to `Download/TwinHorizons` on the phone.
  - **Import**: picks a save file, checks that it can be read, and replaces the current save. The old save is kept
    as a backup.
  - **Load backup**: lists the daily copies and the backups, and puts the chosen one back.
- At start the game checks the save. When it cannot read it, it shows **Can't read save data** with two choices:
  **New save** (the broken file is kept as a backup) or **Save manager**.

## Routes

### Clean installation

1. Install the loader. Open it.
2. **Open release file**: the `.thpack` file (Android's file picker). The loader unpacks it and offers to delete the
   downloaded file.
3. Send the device code to the publisher; paste the activation code.
4. **Install game**: the loader decrypts the game APK straight into Android's installer. Android asks once for
   "Install unknown apps" and Play Protect asks to confirm.
5. **Play**: the game starts, finds no data, and installs the data from the loader (decrypted on the fly, each
   file checked against the signed manifest). Then the game starts.

Storage: the loader's unpacked copy (about 6 GB) plus the installed data (about 6 GB) plus one pack in flight. While
unpacking, the downloaded release file (about 6 GB) is also there; the loader offers to delete it when it is done.

### Update (a player has an older version)

1. **Open release file**: the update file. The loader unpacks its new files next to the kept ones.
2. Paste the new activation code (it carries the new release's key).
3. When `game.launcher` or the game APK is newer than the installed game, **Update game** installs the new APK over
   the old one. Same signing key, so Android keeps the app data and the save.
4. **Play**: the game sees a newer release in the loader. It keeps every file that already matches the new
   manifest and installs only the changed packs, in one transaction with rollback. The save is not part of the
   game data and is never touched.

A player on an older version of this game line (any data release) takes the same route: files that match are kept,
the rest comes from the packs.

The game is its own app. It does not read the data or the saves of other apps. A save file the player already has
can be loaded with **Manage saves → Import**.

## Publisher steps for a release

1. Build the game APK and the data on the publisher's PC (private build, outside this repository).
2. `th_pack.py keygen --keys keys/`: a new content key for this release.
3. `th_pack.py release --input <release input folder> --keys keys/ --key keys/content-<new id>.key --sign <keystore>
   --password <password file> --previous out/<last release>/ --out out/<release>/`: encrypts the new files with the
   new key, copies the unchanged files from the last release, writes `release.thp`.
4. `th_pack.py pack --folder out/<release>/ --out TwinHorizons-<version>.thpack`: the full release file for new
   players. Add `--update` and name it `TwinHorizons-update.thpack`: the update file (the files an older player
   lacks). Files that changed once are packed apart in small packs (`hotFiles` in `index.json`), so the next change
   of one of them sends a few MB.
5. `th_pack.py verify --pack <each file> --keys keys/ --publisher <publisher public key>`.
6. `th_pack.py activate-all --keys keys/ --log keys/activations.csv --out <codes file>`: a new activation code for
   every phone.
7. Upload the full release file and the update file. Hand the activation codes to the players.

## Game app updates by delta

A new game APK differs from the installed one in a few MB (dex files, `lua.u`, signature), not in its native
libraries. `th_pack.py release --apk-base <older APK>` adds one delta file `d-<old sha16>-<new sha16>.thp` per older
APK (THD1: copies of unchanged member bytes from the installed APK, plus the rest; format in `th_pack.py`). The signed
release lists them in `apkDeltas` (source SHA-256, size, SHA-256). The update file leaves the game APK out when every
older public APK has a delta. The loader (`ApkDelta.java`) decrypts the delta, rebuilds the APK from the installed one
straight into the install session, and commits it only when the SHA-256 equals the signed game entry. A phone whose
installed APK has no delta needs the full file.
