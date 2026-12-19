"""Twin Horizons pack tool: content keys, encrypted .thp files, activations, release folders.

Needs Python 3.10+ and the `cryptography` package.

Keys: every release gets a new content key (keygen). New and changed files of a release are encrypted with it;
files kept from earlier releases keep their key. The key folder holds every key; an activation carries all of them.

Commands:
  keygen        --keys DIR                   make a new content key: DIR/content-<id>.key
  encrypt       IN OUT --key FILE            one file into a .thp file
  decrypt       IN OUT --keys DIR            one .thp file back (checks every chunk)
  activate      --keys DIR --name NAME [--device-code THD1-...] [--pc-id THP1-...] [--log FILE]
                                             print the activation code of one player (all keys of DIR): THA2 for a
                                             phone only; THA3 when the player also (or only) uses a PC
  activate-all  --keys DIR --log FILE --out FILE
                                             new activation codes for every player in the log (after a keygen)
  extra         --input DIR --id ID --label TEXT --key FILE --sign P12 --password FILE --out FILE.thpack
                                             an extra file (THX1): an optional folder of files for the PC tools,
                                             encrypted with --key and signed; the loader refuses it
  release       --input DIR --keys DIR --key FILE --sign P12 --password FILE --out DIR [--previous DIR] [--apk-base APK ...]
                                             build a release folder; --key is this release's new key
  pack          --folder DIR --out FILE.thpack [--update]
                                             the release file players get: release.thp and the .thp files of a release
                                             folder in one file; --update takes only the files new since the previous
                                             release (index.json newSincePrevious)
  verify        (--folder DIR | --pack FILE.thpack) --keys DIR --publisher DER
                                             decrypt and check every file a release lists (an update file: the files it
                                             carries; the rest must come from the full release file)

Release input folder:
  release.json        {"release": "th-0.0.1", "sequence": 1, "packageName": "...", "minApkVersionCode": 1}
  game.apk            the game APK
  game.json           {"versionCode": 1, "launcher": 1, "label": "Twin Horizons", "signerSha256": "<hex>"}
  data/...            the complete game data tree
  server/payload.zip  optional: the server payload
"""
import argparse
import base64
import csv
import datetime
import hashlib
import io
import json
import os
import secrets
import re
import shutil
import struct
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import pkcs12

MAGIC = b'THP1'
PACK_MAGIC = b'THR1'
EXTRA_MAGIC = b'THX1'
PC_INFO = b'twin-horizons pc slot v1'
PC_KDF = (17, 8, 1)          # scrypt N = 2**17, r = 8, p = 1: 128 MiB, about a second on a PC
PACK_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,95}\.thp')
MAX_ENTRIES = 10000          # the same limits as the loader's ReleaseFile.java
MAX_RELEASE_LEN = 64
MAX_FILE_SIZE = 1 << 36
MIN_RSA_BITS = 2048
HEADER = 48
CHUNK_LOG2 = 20
INFO = b'twin-horizons pack v1'
MAX_PACK = 180 * 1024 * 1024
PACK_TARGET = 170 * 1024 * 1024
RECUT_TARGET = 32 * 1024 * 1024  # packs cut again on an update: a later change of one file there sends 32 MB, not 170
ZIP_TIME = (2020, 1, 1, 0, 0, 0)


# ---------- content keys and the .thp format ----------

def key_id(key):
    return hashlib.sha256(key).digest()[:8]


def load_key(path):
    data = Path(path).read_bytes()
    text = data.strip()
    key = bytes.fromhex(text.decode('ascii')) if len(text) == 64 else data
    if len(key) != 32:
        sys.exit(f'{path}: a content key is 32 bytes (or 64 hex digits)')
    return key


def load_keys(folder):
    """Every content key of a key folder, by key id."""
    keys = {}
    for path in sorted(Path(folder).glob('content-*.key')):
        key = load_key(path)
        keys[key_id(key)] = key
    if not keys:
        sys.exit(f'{folder}: no content-*.key files (run keygen)')
    return keys


def key_for(keys, path):
    """The key a .thp file was made with (from its header)."""
    with open(path, 'rb') as f:
        head = f.read(HEADER)
    if len(head) != HEADER or head[:4] != MAGIC:
        raise ValueError(f'{path}: not a THP1 file')
    if head[4:12] not in keys:
        raise ValueError(f'{path}: made with key {head[4:12].hex()}, which is not in the key folder')
    return keys[head[4:12]]


def file_key(key, salt):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=INFO).derive(key)


def header(key, salt, size):
    return MAGIC + key_id(key) + bytes([CHUNK_LOG2, 0, 0, 0]) + salt + size.to_bytes(8, 'big') + bytes(8)


def nonce(i):
    return bytes(4) + i.to_bytes(8, 'big')


def encrypt_stream(key, src, size, dst):
    """Encrypt `size` bytes of the readable `src` into the writable `dst`. Returns the SHA-256 of the plain bytes."""
    salt = secrets.token_bytes(16)
    head = header(key, salt, size)
    aes = AESGCM(file_key(key, salt))
    dst.write(head)
    chunk = 1 << CHUNK_LOG2
    count = max(1, -(-size // chunk))
    digest = hashlib.sha256()
    left = size
    for i in range(count):
        part = src.read(min(chunk, left))
        if len(part) != min(chunk, left):
            raise IOError('input ended early')
        left -= len(part)
        digest.update(part)
        dst.write(aes.encrypt(nonce(i), part, head + bytes([1 if i == count - 1 else 0])))
    if left or src.read(1):
        raise IOError('input is longer than its size')
    return digest.hexdigest()


def encrypt_file(key, src, dst):
    src, dst = Path(src), Path(dst)
    tmp = dst.with_name(dst.name + '.tmp')
    with open(src, 'rb') as i, open(tmp, 'wb') as o:
        plain = encrypt_stream(key, i, src.stat().st_size, o)
    os.replace(tmp, dst)
    return plain


def decrypt_stream(key, src, dst):
    """Decrypt a .thp stream; raises on any change. Returns (plain size, plain SHA-256)."""
    head = src.read(HEADER)
    if len(head) != HEADER or head[:4] != MAGIC:
        raise ValueError('not a THP1 file')
    if head[4:12] != key_id(key):
        raise ValueError('made with another content key')
    if head[12] != CHUNK_LOG2 or head[13:16] != bytes(3) or head[40:48] != bytes(8):
        raise ValueError('unsupported THP1 header')
    salt, size = head[16:32], int.from_bytes(head[32:40], 'big')
    aes = AESGCM(file_key(key, salt))
    chunk = 1 << CHUNK_LOG2
    count = max(1, -(-size // chunk))
    digest = hashlib.sha256()
    left = size
    for i in range(count):
        n = min(chunk, left)
        block = src.read(n + 16)
        if len(block) != n + 16:
            raise ValueError('file is cut short')
        plain = aes.decrypt(nonce(i), block, head + bytes([1 if i == count - 1 else 0]))
        left -= n
        digest.update(plain)
        if dst is not None:
            dst.write(plain)
    if src.read(1):
        raise ValueError('extra bytes after the last chunk')
    return size, digest.hexdigest()


# ---------- signatures ----------

def load_signer(p12, password_file):
    password = Path(password_file).read_text(encoding='utf8').strip().encode()
    private, cert, _ = pkcs12.load_key_and_certificates(Path(p12).read_bytes(), password)
    return private


def public_der(private):
    return private.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def sign(private, data):
    return private.sign(data, padding.PKCS1v15(), hashes.SHA256())


def verify_sig(public, data, signature):
    serialization.load_der_public_key(public).verify(signature, data, padding.PKCS1v15(), hashes.SHA256())


# ---------- activation ----------

def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def unb64url(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def device_key(device_code):
    """The RSA public key of a THD1 device code (after the prefix): refuses other key types and keys under 2048 bits."""
    try:
        key = serialization.load_der_public_key(unb64url(device_code[5:]))
    except Exception:
        sys.exit('the device code is not a valid key')
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size < MIN_RSA_BITS:
        sys.exit(f'the device code must hold an RSA key of at least {MIN_RSA_BITS} bits')
    return key


def activation(device_code, keys, name):
    """THA2: RSA-OAEP (SHA-256, MGF1 SHA-1) seals a one-time AES key for the phone's device key; AES-256-GCM
    carries 02 | key count | (key id 8, key 32) per key | name (UTF-8, at most 64 bytes)."""
    device_code = ''.join(device_code.split())
    if not device_code.startswith('THD1-'):
        sys.exit('a device code starts with THD1-')
    public = device_key(device_code)
    if not 0 < len(keys) < 256:
        sys.exit('an activation carries 1 to 255 keys')
    ring = b'\x02' + bytes([len(keys)]) + b''.join(kid + key for kid, key in sorted(keys.items())) + name.encode('utf8')[:64]
    seal, iv = secrets.token_bytes(32), secrets.token_bytes(12)
    sealed = public.encrypt(seal, padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA256(), label=None))
    body = AESGCM(seal).encrypt(iv, ring, b'THA2')
    return 'THA2-' + b64url(sealed + iv + body), hashlib.sha256(unb64url(device_code[5:])).hexdigest()[:16]


# ---------- PC use: the PC id (THP1) and the THA3 code ----------

def pc_secret(password, salt, kdf=PC_KDF):
    """The X25519 private key of a player's PC part: scrypt of the password; the same on any PC."""
    n_log2, r, p = kdf
    if not (14 <= n_log2 <= 20 and 1 <= r <= 16 and 1 <= p <= 4):
        raise ValueError('unsupported password parameters')
    raw = hashlib.scrypt(password.encode('utf8'), salt=salt, n=1 << n_log2, r=r, p=p, dklen=32,
                         maxmem=256 * 1024 * 1024 + 1024 * 1024)
    return X25519PrivateKey.from_private_bytes(raw)


def x25519_raw(public):
    return public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def make_pc_id(password, salt=None, kdf=PC_KDF):
    """THP1: 01 | N log2 | r | p | salt 16 | X25519 public key 32 | first 4 bytes of SHA-256 of all before."""
    salt = salt or secrets.token_bytes(16)
    body = bytes([1, *kdf]) + salt + x25519_raw(pc_secret(password, salt, kdf).public_key())
    return 'THP1-' + b64url(body + hashlib.sha256(body).digest()[:4])


def parse_pc_id(pc_id):
    """(kdf, salt, public key bytes) of a THP1 PC id; exits on a typo."""
    pc_id = ''.join(pc_id.split())
    if not pc_id.startswith('THP1-'):
        sys.exit('a PC id starts with THP1-')
    try:
        raw = unb64url(pc_id[5:])
    except ValueError:
        sys.exit('the PC id is not complete: copy all of it')
    if len(raw) != 56 or raw[0] != 1 or hashlib.sha256(raw[:52]).digest()[:4] != raw[52:]:
        sys.exit('the PC id is not complete or has a typo: copy all of it')
    return tuple(raw[1:4]), raw[4:20], raw[20:52]


def activation3(device_code, pc_id, keys, name):
    """THA3: 03 | flags (1 phone part, 2 PC part) | ring nonce 12 | [phone part] | [PC part] | ring.
    Phone part: RSA-OAEP (SHA-256, MGF1 SHA-1) of the ring key R for the phone's device key (as THA2).
    PC part: N log2 | r | p | salt 16 | PC public 32 | one-time public 32 | nonce 12 | AES-GCM of R (48), the AES key
    = HKDF-SHA256(X25519(one-time, PC), salt = one-time public + PC public, info PC_INFO).
    Ring: AES-256-GCM with R of the THA2 ring bytes, associated data b'THA3' + every byte before it."""
    if not 0 < len(keys) < 256:
        sys.exit('an activation carries 1 to 255 keys')
    ring_key, iv = secrets.token_bytes(32), secrets.token_bytes(12)
    flags, parts = 0, b''
    if device_code:
        device_code = ''.join(device_code.split())
        if not device_code.startswith('THD1-'):
            sys.exit('a device code starts with THD1-')
        public = device_key(device_code)
        flags |= 1
        parts += public.encrypt(ring_key, padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA256(), label=None))
    if pc_id:
        kdf, salt, pc_public = parse_pc_id(pc_id)
        once = X25519PrivateKey.generate()
        once_public = x25519_raw(once.public_key())
        shared = once.exchange(X25519PublicKey.from_public_bytes(pc_public))
        wrap = HKDF(algorithm=hashes.SHA256(), length=32, salt=once_public + pc_public, info=PC_INFO).derive(shared)
        iv2 = secrets.token_bytes(12)
        flags |= 2
        parts += bytes(kdf) + salt + pc_public + once_public + iv2 + AESGCM(wrap).encrypt(iv2, ring_key, b'THA3 pc')
    if not flags:
        sys.exit('give a device code, a PC id, or both')
    head = bytes([3, flags]) + iv + parts
    ring = b'\x02' + bytes([len(keys)]) + b''.join(kid + key for kid, key in sorted(keys.items())) + name.encode('utf8')[:64]
    return 'THA3-' + b64url(head + AESGCM(ring_key).encrypt(iv, ring, b'THA3' + head))


def parse_ring(ring):
    """{key id: content key}, name of THA2/THA3 ring bytes."""
    if len(ring) < 2 or ring[0] != 2 or len(ring) < 2 + 40 * ring[1]:
        raise ValueError('not a key ring')
    n = ring[1]
    keys = {ring[2 + 40 * i:10 + 40 * i]: ring[10 + 40 * i:42 + 40 * i] for i in range(n)}
    return keys, ring[2 + 40 * n:].decode('utf8', 'replace')


def code_needs_password(code):
    """True when the code has a PC part (a THA3 code with flag 2)."""
    code = ''.join(code.split())
    try:
        raw = unb64url(code[5:]) if code.startswith('THA3-') else b''
    except ValueError:
        return False
    return len(raw) > 2 and raw[0] == 3 and bool(raw[1] & 2)


def open_pc_code(code, password):
    """The content keys and name in the PC part of a THA3 code. Raises ValueError with a message for the player."""
    code = ''.join(code.split())
    if code.startswith('THA2-'):
        raise ValueError('this code is for a phone only: ask the publisher for a code with a PC part (send your PC id)')
    if not code.startswith('THA3-'):
        raise ValueError('an activation code starts with THA3-')
    try:
        raw = unb64url(code[5:])
    except ValueError:
        raise ValueError('the code is not complete: copy all of it')
    if len(raw) < 14 or raw[0] != 3:
        raise ValueError('not a THA3 code')
    flags, iv, at = raw[1], raw[2:14], 14
    if not flags & 2:
        raise ValueError('this code is for a phone only: ask the publisher for a code with a PC part (send your PC id)')
    if flags & 1:
        at += 256
    slot = raw[at:at + 3 + 16 + 32 + 32 + 12 + 48]
    if len(slot) != 143:
        raise ValueError('the code is not complete: copy all of it')
    kdf, salt, pc_public, once_public, iv2, sealed = slot[:3], slot[3:19], slot[19:51], slot[51:83], slot[83:95], slot[95:]
    secret = pc_secret(password, salt, tuple(kdf))
    if x25519_raw(secret.public_key()) != pc_public:
        raise ValueError('wrong password (or a code made for another PC id)')
    shared = secret.exchange(X25519PublicKey.from_public_bytes(once_public))
    wrap = HKDF(algorithm=hashes.SHA256(), length=32, salt=once_public + pc_public, info=PC_INFO).derive(shared)
    head_end = at + 143
    try:
        ring_key = AESGCM(wrap).decrypt(iv2, sealed, b'THA3 pc')
        ring = AESGCM(ring_key).decrypt(iv, raw[head_end:], b'THA3' + raw[:head_end])
    except Exception:
        raise ValueError('the code is damaged: copy it again')
    return parse_ring(ring)


# ---------- release ----------

def sha_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def write_zip(rows, data_dir, path):
    """A deterministic stored zip of the rows (sorted by path)."""
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_STORED, allowZip64=True) as z:
        for row in sorted(rows, key=lambda r: r['path']):
            info = zipfile.ZipInfo(row['path'], ZIP_TIME)
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o644 << 16
            with open(data_dir / row['path'], 'rb') as src, z.open(info, 'w', force_zip64=row['size'] > 0x7fffffff) as dst:
                for block in iter(lambda: src.read(1 << 20), b''):
                    dst.write(block)


def thp_key_id(path):
    with open(path, 'rb') as f:
        head = f.read(HEADER)
    return head[4:12] if len(head) == HEADER and head[:4] == MAGIC else None


def reuse(prev_dir, out, name, thp_sha):
    """Copy an unchanged encrypted file of the previous release folder into this one."""
    target = out / name
    source = prev_dir / name if prev_dir else None
    if source is None or not source.is_file():
        if target.is_file() and sha_file(target) == thp_sha:
            return
        sys.exit(f'{name}: kept from the previous release, but not found in {prev_dir}')
    if target.is_file() and target.stat().st_size == source.stat().st_size and sha_file(target) == thp_sha:
        return
    # One read: copy and hash at the same time (was: hash the source, then copy it).
    h = hashlib.sha256()
    temp = target.with_name(target.name + '.part')
    with open(source, 'rb') as f, open(temp, 'wb') as o:
        for block in iter(lambda: f.read(1 << 22), b''):
            h.update(block)
            o.write(block)
    if h.hexdigest() != thp_sha:
        temp.unlink()
        sys.exit(f'{name}: kept from the previous release, but not found unchanged in {prev_dir}')
    os.replace(temp, target)


def reuse_or_encrypt(key, keys, prev_dir, out, name, plain_path):
    """Keep an existing encrypted copy of the same content (the name holds its SHA-256) made with any key of the
    ring; else encrypt anew with this release's key."""
    for folder in (out, prev_dir):
        if folder is not None and (folder / name).is_file() and thp_key_id(folder / name) in keys:
            if folder != out:
                shutil.copyfile(folder / name, out / name)
            return True
    encrypt_file(key, plain_path, out / name)
    return False


def hot_files(rows, previous):
    """Files that changed once change again (patched Lua, version data, patched images). Hot: every file the previous
    release marked hot, and every file that is new or changed since the previous release."""
    if not previous:
        return set()
    old = {p: s for pack in previous.get('packs', []) for p, s in pack['files'].items()}
    hot = set(previous.get('hotFiles', []))
    hot.update(r['path'] for r in rows if old.get(r['path']) != r['sha256'])
    return hot & {r['path'] for r in rows}


def plan_packs(rows, previous):
    """Keep every previous pack whose files are all still wanted with the same content; pack the rest anew.
    Hot files (hot_files) go into their own small packs, so the next change of one of them sends a few MB and not a
    whole 170 MB pack of unchanged files. A kept pack that still holds a hot file stays as it is until that file
    changes; then the pack is cut again once, without its hot files. Returns kept packs, new groups, hot paths."""
    wanted = {r['path']: r for r in rows}
    hot = hot_files(rows, previous)
    kept, used = [], set()
    for pack in (previous or {}).get('packs', []):
        members = pack['files']
        if all(p in wanted and wanted[p]['sha256'] == s and p not in used for p, s in members.items()):
            kept.append(pack)
            used.update(members)
    rest = sorted((r for r in rows if r['path'] not in used), key=lambda r: r['path'])
    groups = []
    target = RECUT_TARGET if previous else PACK_TARGET
    for part in ([r for r in rest if r['path'] in hot], [r for r in rest if r['path'] not in hot]):
        current, size = [], 0
        for r in part:
            if r['size'] + 1024 > MAX_PACK:
                sys.exit(f'{r["path"]}: one file larger than a pack')
            if current and size + r['size'] + 1024 > target:
                groups.append(current)
                current, size = [], 0
            current.append(r)
            size += r['size'] + 1024
        if current:
            groups.append(current)
    return kept, groups, hot


def cmd_release(a):
    src, out = Path(a.input), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    key = load_key(a.key)
    keys = load_keys(a.keys)
    if key_id(key) not in keys:
        sys.exit('--key must be one of the keys in --keys')
    private = load_signer(a.sign, a.password)
    info = json.loads((src / 'release.json').read_text(encoding='utf8'))
    game = json.loads((src / 'game.json').read_text(encoding='utf8'))
    previous = json.loads((Path(a.previous) / 'index.json').read_text(encoding='utf8')) if a.previous else None
    prev_dir = Path(a.previous) if a.previous else None
    if previous:
        for p in previous.get('packs', []):
            if bytes.fromhex(p.get('keyId', previous.get('keyId', ''))) not in keys:
                sys.exit(f'{p["file"]}: its key is not in --keys; keep every key of every release')
    signer = game['signerSha256'].replace(':', '').strip().lower()
    if len(signer) != 64 or any(ch not in '0123456789abcdef' for ch in signer):
        sys.exit('game.json signerSha256: 64 hex digits (SHA-256 of the game signing certificate)')
    data = src / 'data'
    rows = []
    # Hash cache: a file whose size and change time match the last run keeps its SHA-256 (the data folder is
    # gigabytes; only a few files change between releases). --no-hash-cache reads every file.
    cache_path = src / '.sha-cache.json'
    cache = {}
    if not a.no_hash_cache and cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding='utf8'))
        except ValueError:
            cache = {}
    fresh, hashed = {}, 0
    # A file changed in the last 3 s may change again within the same time stamp: hash it, but do not cache it.
    young = time.time_ns() - 3_000_000_000
    for p in sorted(data.rglob('*')):
        if p.is_file():
            rel = p.relative_to(data).as_posix()
            st = p.stat()
            hit = cache.get(rel)
            if hit and hit[0] == st.st_size and hit[1] == st.st_mtime_ns:
                digest = hit[2]
            else:
                digest, hashed = sha_file(p), hashed + 1
            if st.st_mtime_ns < young:
                fresh[rel] = [st.st_size, st.st_mtime_ns, digest]
            rows.append({'path': rel, 'size': st.st_size, 'sha256': digest})
    cache_path.write_text(json.dumps(fresh), encoding='utf8')
    print(f'data: {len(rows)} files, {sum(r["size"] for r in rows) / 1e9:.2f} GB ({hashed} read, the rest from the '
          f'hash cache)', flush=True)
    kept, groups, hot = plan_packs(rows, previous)
    packs, files_by_path = [], {}
    for pack in kept:
        packs.append(dict({k: pack[k] for k in ('id', 'size', 'sha256', 'file', 'thpSha256', 'files')},
                          keyId=pack.get('keyId', previous.get('keyId'))))
        reuse(prev_dir, out, pack['file'], pack['thpSha256'])
        print(f'kept {pack["id"]} ({len(pack["files"])} files)', flush=True)
    with tempfile.TemporaryDirectory(dir=out, prefix='.build-') as temp:
        temp = Path(temp)
        for n, group in enumerate(groups):
            z = temp / f'pack-{n}.zip'
            write_zip(group, data, z)
            plain = sha_file(z)
            pid = 'p-' + plain[:16]
            name = pid + '.thp'
            encrypt_file(key, z, out / name)
            packs.append({'id': pid, 'size': z.stat().st_size, 'sha256': plain, 'file': name, 'keyId': key_id(key).hex(),
                          'thpSha256': sha_file(out / name), 'files': {r['path']: r['sha256'] for r in group}})
            z.unlink()
            print(f'new  {pid} ({len(group)} files, {packs[-1]["size"] / 1e6:.0f} MB)', flush=True)
    for pack in packs:
        for path in pack['files']:
            files_by_path[path] = pack['id']
    manifest = {
        'schemaVersion': 1, 'kind': 'full', 'packageName': info['packageName'], 'releaseId': info['release'],
        'baseReleaseId': None, 'minApkVersionCode': info['minApkVersionCode'], 'sequence': info['sequence'],
        'files': [dict(r, pack=files_by_path[r['path']]) for r in rows],
        'packs': [{'id': p['id'], 'url': 'loader:' + p['id'], 'size': p['size'], 'sha256': p['sha256']} for p in packs],
        'remove': [], 'serverPayload': None, 'apk': None,
    }
    # Every path any earlier release shipped and this one does not: the game deletes it on update.
    shipped = set((previous or {}).get('shipped', [])) | {path for p in (previous or {}).get('packs', []) for path in p['files']}
    wanted = {r['path'] for r in rows}
    manifest['remove'] = sorted(shipped - wanted)
    names = [p['file'] for p in packs]
    server = src / 'server' / 'payload.zip'
    if server.is_file():
        plain = sha_file(server)
        sid = 's-' + plain[:16]
        with zipfile.ZipFile(server) as z:
            members = z.infolist()
            expanded = sum(m.file_size for m in members if not m.is_dir())
        reuse_or_encrypt(key, keys, prev_dir, out, sid + '.thp', server)
        manifest['serverPayload'] = {'entry': 'server/payload.zip', 'pack': sid, 'size': server.stat().st_size,
                                     'sha256': plain, 'expandedSize': expanded, 'entries': len(members)}
        names.append(sid + '.thp')
    apk = src / 'game.apk'
    apk_sha = sha_file(apk)
    gname = 'g-' + apk_sha[:16] + '.thp'
    reuse_or_encrypt(key, keys, prev_dir, out, gname, apk)
    names.append(gname)
    # One delta from each older game APK a player may have installed (--apk-base): an update then carries a few MB
    # in place of the whole APK. The loader picks the delta whose source is the installed APK.
    deltas = []
    with tempfile.TemporaryDirectory(dir=out, prefix='.delta-') as temp:
        for base in sorted({sha_file(Path(b)): Path(b) for b in (a.apk_base or [])}.items()):
            base_sha, base_path = base
            if base_sha == apk_sha:
                continue
            plain = Path(temp) / 'delta.bin'
            plain.write_bytes(apk_delta(base_path, apk))
            dname = f'd-{base_sha[:16]}-{apk_sha[:16]}.thp'
            reuse_or_encrypt(key, keys, prev_dir, out, dname, plain)
            deltas.append({'file': dname, 'sourceSha256': base_sha, 'size': plain.stat().st_size, 'sha256': sha_file(plain)})
            names.append(dname)
            print(f'delta {dname} ({deltas[-1]["size"] / 1e6:.1f} MB from {base_path.name})', flush=True)
    manifest_bytes = json.dumps(manifest, separators=(',', ':'), ensure_ascii=False).encode('utf8')
    body = {
        'release': info['release'], 'sequence': info['sequence'],
        'game': {'file': gname, 'size': apk.stat().st_size, 'sha256': apk_sha, 'versionCode': game['versionCode'],
                 'launcher': game['launcher'], 'label': game.get('label', ''), 'signerSha256': signer},
        'manifest': base64.b64encode(manifest_bytes).decode('ascii'),
        'manifestSignature': base64.b64encode(sign(private, manifest_bytes)).decode('ascii'),
        'files': sorted(names),
    }
    if deltas:
        body['apkDeltas'] = deltas
    if a.min_loader_code:
        body['minLoader'] = {'versionCode': a.min_loader_code, 'version': a.min_loader_version or ''}
    body_bytes = json.dumps(body, separators=(',', ':')).encode('utf8')
    index = json.dumps({'format': 'twin-horizons-release', 'version': 1,
                        'body': base64.b64encode(body_bytes).decode('ascii'),
                        'signature': base64.b64encode(sign(private, body_bytes)).decode('ascii')}).encode('utf8')
    with open(out / 'release.thp.tmp', 'wb') as o:
        encrypt_stream(key, io.BytesIO(index), len(index), o)
    os.replace(out / 'release.thp.tmp', out / 'release.thp')
    new = [n for n in body['files'] if not previous or n not in previous.get('folder', [])] + ['release.thp']
    (out / 'index.json').write_text(json.dumps({
        'release': info['release'], 'sequence': info['sequence'], 'keyId': key_id(key).hex(),
        'built': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
        'game': body['game'], 'serverPayload': manifest['serverPayload'], 'packs': packs,
        'folder': body['files'], 'newSincePrevious': new, 'remove': manifest['remove'],
        'shipped': sorted(shipped | wanted), 'hotFiles': sorted(hot), 'apkDeltas': deltas}, indent=1), encoding='utf8')
    print(json.dumps({'release': info['release'], 'files': len(body['files']) + 1, 'newFiles': new[:5] + (['…'] if len(new) > 5 else []),
                      'newCount': len(new), 'out': str(out)}, indent=1))


# ---------- game app deltas (THD1) ----------
# A new game APK differs from an older one in a few MB (dex files, lua.u, signature), not in its 280 MB of native
# libraries. A delta keeps every unchanged member's bytes as a copy from the APK installed on the phone; everything else
# is sent. The loader rebuilds the new APK and installs it only when its SHA-256 equals the signed one.
# THD1 (big-endian): magic, source SHA-256 (32 bytes), target SHA-256 (32), u64 target size, u32 op count, ops,
# then the sent bytes in op order. Op: u8 0 + u64 offset + u64 length (copy from the installed APK), or u8 1 +
# u64 length (the next sent bytes).
DELTA_MAGIC = b'THD1'
MAX_DELTA_OPS = 100000


def member_spans(path):
    """name -> (offset of the member's data, compressed size, method, CRC) for every member with data."""
    out = {}
    with zipfile.ZipFile(path) as z, open(path, 'rb') as f:
        for row in z.infolist():
            f.seek(row.header_offset)
            head = f.read(30)
            if head[:4] != b'PK\x03\x04':
                raise ValueError(f'{path}: bad local header of {row.filename}')
            n, m = struct.unpack_from('<HH', head, 26)
            if row.compress_size:
                out[row.filename] = (row.header_offset + 30 + n + m, row.compress_size, row.compress_type, row.CRC)
    return out


def apk_delta(base, target):
    """THD1 bytes that rebuild `target` from `base`."""
    old, new = member_spans(base), member_spans(target)
    old_bytes, new_bytes = Path(base).read_bytes(), Path(target).read_bytes()
    copies = []
    for name, (off, length, method, crc) in new.items():
        prior = old.get(name)
        if prior and prior[1:] == (length, method, crc) and old_bytes[prior[0]:prior[0] + length] == new_bytes[off:off + length]:
            copies.append((off, length, prior[0]))
    ops, sent, pos = [], [], 0
    for off, length, src in sorted(copies):
        if off < pos:
            raise ValueError('overlapping members in the new APK')
        if off > pos:
            ops.append([1, off - pos]); sent.append(new_bytes[pos:off])
        if ops and ops[-1][0] == 0 and ops[-1][1] + ops[-1][2] == src:
            ops[-1][2] += length
        else:
            ops.append([0, src, length])
        pos = off + length
    if pos < len(new_bytes):
        ops.append([1, len(new_bytes) - pos]); sent.append(new_bytes[pos:])
    if len(ops) > MAX_DELTA_OPS:
        raise ValueError('too many delta operations')
    head = DELTA_MAGIC + hashlib.sha256(old_bytes).digest() + hashlib.sha256(new_bytes).digest()
    head += struct.pack('>QI', len(new_bytes), len(ops))
    head += b''.join(struct.pack('>BQQ', 0, op[1], op[2]) if op[0] == 0 else struct.pack('>BQ', 1, op[1]) for op in ops)
    return head + b''.join(sent)


def apply_delta(base, delta):
    """Reference rebuild (the loader's ApkDelta.java does the same): new APK bytes, checked against the header."""
    if delta[:4] != DELTA_MAGIC or len(delta) < 80:
        raise ValueError('not a THD1 delta')
    source, target = delta[4:36], delta[36:68]
    size, count = struct.unpack_from('>QI', delta, 68)
    if count > MAX_DELTA_OPS:
        raise ValueError('too many delta operations')
    old = Path(base).read_bytes()
    if hashlib.sha256(old).digest() != source:
        raise ValueError('the delta is for another APK')
    at, ops = 80, []
    for _ in range(count):
        kind = delta[at]
        if kind == 0:
            ops.append(struct.unpack_from('>BQQ', delta, at)); at += 17
        elif kind == 1:
            ops.append(struct.unpack_from('>BQ', delta, at)); at += 9
        else:
            raise ValueError('unknown delta operation')
    out = bytearray()
    for op in ops:
        if op[0] == 0:
            if op[1] + op[2] > len(old):
                raise ValueError('copy outside the installed APK')
            out += old[op[1]:op[1] + op[2]]
        else:
            if at + op[1] > len(delta):
                raise ValueError('delta cut short')
            out += delta[at:at + op[1]]; at += op[1]
    if at != len(delta) or len(out) != size or hashlib.sha256(out).digest() != target:
        raise ValueError("rebuilt APK differs from the delta's target")
    return bytes(out)


# ---------- the release file (.thpack) ----------

def write_pack(folder, names, release, sequence, update, out, magic=PACK_MAGIC, min_loader=0):
    """THR1: magic, u32 sequence, u8 kind (0 full, 1 update), u16+UTF-8 release id, u32 count, then per file u16+name,
    u64 size, SHA-256; then the files' bytes in the same order. Big-endian. release.thp comes last.
    An extra file has the same layout with magic THX1 (the loader refuses it): sequence 0, kind 0, its id.
    min_loader > 0: kind 2 (full) or 3 (update), and a u32 after the kind byte: the lowest loader versionCode that can use
    the file. Loaders before 0.0.7 refuse kinds above 1 with "Unknown release file version: update the loader"; newer
    loaders compare the number with their own before they unpack anything. The signed release says it too (minLoader)."""
    names = sorted(n for n in names if n != 'release.thp') + ['release.thp']
    for n in names:
        if not PACK_NAME.fullmatch(n) or '..' in n:
            sys.exit(f'{n}: not a plain .thp file name')
        if not (folder / n).is_file():
            sys.exit(f'{folder / n}: missing')
        if (folder / n).stat().st_size > MAX_FILE_SIZE:
            sys.exit(f'{n}: larger than {MAX_FILE_SIZE} bytes')
    rid = release.encode('utf8')
    if not 0 < len(rid) <= MAX_RELEASE_LEN:
        sys.exit(f'the release id must be 1 to {MAX_RELEASE_LEN} UTF-8 bytes')
    if len(names) > MAX_ENTRIES or len(set(names)) != len(names):
        sys.exit(f'a release file holds 1 to {MAX_ENTRIES} different files')
    kind = (1 if update else 0) + (2 if min_loader else 0)
    head = magic + struct.pack('>IB', sequence, kind) + (struct.pack('>I', min_loader) if min_loader else b'')
    head += struct.pack('>H', len(rid)) + rid + struct.pack('>I', len(names))
    tmp = out.with_name(out.name + '.tmp')
    slots, total = [], 0
    with open(tmp, 'w+b') as o:
        o.write(head)
        for n in names:
            size = (folder / n).stat().st_size
            total += size
            o.write(struct.pack('>H', len(n)) + n.encode('ascii') + struct.pack('>Q', size))
            slots.append(o.tell())
            o.write(bytes(32))
        digests = []
        for n in names:
            h = hashlib.sha256()
            with open(folder / n, 'rb') as f:
                for block in iter(lambda: f.read(1 << 20), b''):
                    h.update(block)
                    o.write(block)
            digests.append(h.digest())
        for slot, d in zip(slots, digests):
            o.seek(slot)
            o.write(d)
    os.replace(tmp, out)
    return names, total


def read_exact(f, n, path):
    data = f.read(n)
    if len(data) != n:
        raise SystemExit(f'{path}: cut short (damaged header)')
    return data


def read_pack(path, check=True):
    """Header of a THR1 (or THX1 extra) file and every file's (offset, size); checks every SHA-256 and the total
    length (check=False: the header only, for a quick look). Refuses what the loader refuses."""
    with open(path, 'rb') as f:
        magic = f.read(4)
        if magic not in (PACK_MAGIC, EXTRA_MAGIC):
            raise SystemExit(f'{path}: not a release file')
        sequence, kind = struct.unpack('>IB', read_exact(f, 5, path))
        if kind > 3:
            raise SystemExit(f'{path}: damaged header')
        min_loader = struct.unpack('>I', read_exact(f, 4, path))[0] if kind >= 2 else 0
        (n,) = struct.unpack('>H', read_exact(f, 2, path))
        if not 0 < n <= MAX_RELEASE_LEN:
            raise SystemExit(f'{path}: damaged header')
        try:
            release = read_exact(f, n, path).decode('utf8')
        except UnicodeDecodeError:
            raise SystemExit(f'{path}: damaged header')
        (count,) = struct.unpack('>I', read_exact(f, 4, path))
        if not 0 < count <= MAX_ENTRIES:
            raise SystemExit(f'{path}: damaged header (file count)')
        rows, seen = [], set()
        for _ in range(count):
            (n,) = struct.unpack('>H', read_exact(f, 2, path))
            if not 0 < n <= 128:
                raise SystemExit(f'{path}: damaged header')
            try:
                name = read_exact(f, n, path).decode('ascii')
            except UnicodeDecodeError:
                raise SystemExit(f'{path}: damaged header')
            if not PACK_NAME.fullmatch(name) or '..' in name or name in seen:
                raise SystemExit(f'{path}: not a plain .thp file name: {name!r}')
            seen.add(name)
            (size,) = struct.unpack('>Q', read_exact(f, 8, path))
            if size > MAX_FILE_SIZE:
                raise SystemExit(f'{path}: {name} is too large')
            rows.append((name, size, read_exact(f, 32, path)))
        entries, offset = {}, f.tell()
        if not check:
            for name, size, digest in rows:
                entries[name] = (offset, size)
                offset += size
            if os.path.getsize(path) != offset:
                raise SystemExit(f'{path}: wrong length (cut short or extended)')
            return {'release': release, 'sequence': sequence, 'update': kind in (1, 3), 'minLoader': min_loader, 'entries': entries,
                    'extra': magic == EXTRA_MAGIC}
        for name, size, digest in rows:
            h, left = hashlib.sha256(), size
            while left:
                block = f.read(min(1 << 20, left))
                if not block:
                    raise SystemExit(f'{path}: cut short in {name}')
                h.update(block)
                left -= len(block)
            if h.digest() != digest:
                raise SystemExit(f'{path}: {name} differs from its SHA-256')
            entries[name] = (offset, size)
            offset += size
        if f.read(1):
            raise SystemExit(f'{path}: extra bytes at the end')
    return {'release': release, 'sequence': sequence, 'update': kind in (1, 3), 'minLoader': min_loader, 'entries': entries,
            'extra': magic == EXTRA_MAGIC}


class Slice:
    """A read-only window of a file, used as a stream."""
    def __init__(self, path, offset, size):
        self.f, self.left = open(path, 'rb'), size
        self.f.seek(offset)

    def read(self, n=-1):
        n = self.left if n is None or n < 0 or n > self.left else n
        data = self.f.read(n)
        self.left -= len(data)
        return data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()


def cmd_pack(a):
    folder, out = Path(a.folder), Path(a.out)
    index = json.loads((folder / 'index.json').read_text(encoding='utf8'))
    names = index['newSincePrevious'] if a.update else index['folder']
    names, total = write_pack(folder, names, index['release'], index['sequence'], a.update, out, min_loader=a.min_loader)
    print(json.dumps({'release': index['release'], 'kind': 'update' if a.update else 'full', 'files': len(names),
                      'bytes': out.stat().st_size, 'payload': total, 'out': str(out)}, indent=1))


def cmd_verify(a):
    keys = load_keys(a.keys)
    publisher = Path(a.publisher).read_bytes()
    if a.pack:
        pack = read_pack(a.pack)
        present = pack['entries']

        def opener(name):
            if name not in present:
                raise SystemExit(f'{name}: not in {a.pack}')
            return Slice(a.pack, *present[name])
    else:
        folder = Path(a.folder)
        present = {p.name for p in folder.glob('*.thp')}

        def opener(name):
            return open(folder / name, 'rb')

    def key_of(name):
        with opener(name) as f:
            head = f.read(HEADER)
        if len(head) != HEADER or head[:4] != MAGIC or head[4:12] not in keys:
            raise SystemExit(f'{name}: not a THP1 file, or made with a key that is not in the key folder')
        return keys[head[4:12]]

    buf = io.BytesIO()
    with opener('release.thp') as f:
        decrypt_stream(key_of('release.thp'), f, buf)
    index = json.loads(buf.getvalue())
    body_bytes = base64.b64decode(index['body'])
    verify_sig(publisher, body_bytes, base64.b64decode(index['signature']))
    body = json.loads(body_bytes)
    if a.pack and pack['extra']:
        verify_extra(a.pack, body, index, present, opener, key_of)
        return
    manifest_bytes = base64.b64decode(body['manifest'])
    verify_sig(publisher, manifest_bytes, base64.b64decode(body['manifestSignature']))
    manifest = json.loads(manifest_bytes)
    expected = {p['id'] + '.thp': (p['size'], p['sha256']) for p in manifest['packs']}
    if manifest.get('serverPayload'):
        s = manifest['serverPayload']
        expected[s['pack'] + '.thp'] = (s['size'], s['sha256'])
    expected[body['game']['file']] = (body['game']['size'], body['game']['sha256'])
    for d in body.get('apkDeltas', []):
        expected[d['file']] = (d['size'], d['sha256'])
    if set(expected) != set(body['files']):
        raise SystemExit('release file list differs from the manifest')
    absent = sorted(n for n in expected if n not in present)
    if absent and not (a.pack and pack['update']):
        raise SystemExit(f'{len(absent)} files missing, first: {absent[0]}')
    for name in sorted(n for n in expected if n in present):
        with opener(name) as f:
            size, digest = decrypt_stream(key_of(name), f, None)
        if (size, digest) != expected[name]:
            raise SystemExit(f'{name}: content differs from the signed manifest')
    extra = sorted(n for n in present if n != 'release.thp' and n not in expected)
    if a.pack and extra:
        raise SystemExit(f'{a.pack}: carries files the release does not list: {extra[:3]}')
    print(json.dumps({'release': body['release'], 'sequence': body['sequence'], 'files': len(expected) + 1,
                      'checked': len(expected) - len(absent) + 1, 'fromEarlierReleaseFiles': len(absent),
                      'dataFiles': len(manifest['files']), 'packs': len(manifest['packs']),
                      'game': body['game']['file'], 'signatures': 'ok', 'decryption': 'ok'}, indent=1))


def verify_extra(path, body, index, present, opener, key_of):
    if index.get('format') != 'twin-horizons-extra':
        raise SystemExit(f'{path}: an extra file without an extra index')
    names = {p['file'] for p in body['packs']}
    if names | {'release.thp'} != set(present):
        raise SystemExit(f'{path}: the files differ from its signed list')
    for p in body['packs']:
        with opener(p['file']) as f:
            size, digest = decrypt_stream(key_of(p['file']), f, None)
        if (size, digest) != (p['size'], p['sha256']):
            raise SystemExit(f'{p["file"]}: content differs from the signed list')
    print(json.dumps({'extra': body['extra'], 'label': body.get('label', ''), 'files': body.get('files'),
                      'packs': len(body['packs']), 'signatures': 'ok', 'decryption': 'ok'}, indent=1))


def signed_index(private, body, fmt):
    body_bytes = json.dumps(body, separators=(',', ':'), ensure_ascii=False).encode('utf8')
    return json.dumps({'format': fmt, 'version': 1, 'body': base64.b64encode(body_bytes).decode('ascii'),
                       'signature': base64.b64encode(sign(private, body_bytes)).decode('ascii')}).encode('utf8')


def cmd_extra(a):
    """An extra file: the files of --input in stored zips (at most 180 MiB each), each encrypted with --key, and a
    signed index release.thp (format twin-horizons-extra) that lists every zip and every file with its SHA-256."""
    src, out = Path(a.input), Path(a.out)
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', a.id):
        sys.exit('--id: a lower-case name (letters, digits, -), at most 32 characters')
    key = load_key(a.key)
    private = load_signer(a.sign, a.password)
    rows = [{'path': p.relative_to(src).as_posix(), 'size': p.stat().st_size, 'sha256': sha_file(p)}
            for p in sorted(src.rglob('*')) if p.is_file()]
    if not rows:
        sys.exit(f'{src}: no files')
    _, groups, _ = plan_packs(rows, None)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix='.extra-') as temp:
        temp, packs = Path(temp), []
        for n, group in enumerate(groups):
            z = temp / f'pack-{n}.zip'
            write_zip(group, src, z)
            plain = sha_file(z)
            name = 'x-' + plain[:16] + '.thp'
            encrypt_file(key, z, temp / name)
            packs.append({'file': name, 'size': z.stat().st_size, 'sha256': plain,
                          'files': {r['path']: r['sha256'] for r in group}})
            z.unlink()
        body = {'extra': a.id, 'label': a.label, 'files': len(rows), 'bytes': sum(r['size'] for r in rows),
                'built': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'), 'packs': packs}
        index = signed_index(private, body, 'twin-horizons-extra')
        with open(temp / 'release.thp', 'wb') as o:
            encrypt_stream(key, io.BytesIO(index), len(index), o)
        write_pack(temp, [p['file'] for p in packs], a.id, 0, False, out, magic=EXTRA_MAGIC)
    print(json.dumps({'extra': a.id, 'files': len(rows), 'packs': len(packs), 'keyId': key_id(key).hex(),
                      'bytes': out.stat().st_size, 'out': str(out)}, indent=1))


LOG_FIELDS = ['date', 'name', 'device', 'keyIds', 'deviceCode', 'pcId']


def device_of(device_code, pc_id):
    """The log's player key: the phone's device hash, or for a PC-only player pc-<hash of the PC key>."""
    if device_code:
        return hashlib.sha256(unb64url(''.join(device_code.split())[5:])).hexdigest()[:16]
    return 'pc-' + hashlib.sha256(parse_pc_id(pc_id)[2]).hexdigest()[:13]


FORMULA_START = ('=', '+', '-', '@', '\t', '\r')


def csv_cell(text):
    """A spreadsheet runs a cell that starts with = + - @ TAB or CR as a formula: a leading quote makes it text."""
    return "'" + text if text[:1] in FORMULA_START else text


def csv_text(cell):
    """The text csv_cell wrote: without the quote it added (a player name never starts with a quote, see activate)."""
    return cell[1:] if cell[:1] == "'" and cell[1:2] in FORMULA_START else cell


def log_activation(log, name, device, keys, device_code, pc_id=''):
    log = Path(log)
    if log.is_file():
        with open(log, newline='', encoding='utf8') as f:
            header = next(csv.reader(f), [])
        if header and header != LOG_FIELDS:
            # An older log (no pcId column): rewrite it once with the new header; the old file stays as .bak.
            shutil.copyfile(log, log.with_name(log.name + '.bak'))
            with open(log, newline='', encoding='utf8') as f:
                rows = list(csv.DictReader(f))
            with open(log, 'w', newline='', encoding='utf8') as f:
                w = csv.DictWriter(f, LOG_FIELDS, extrasaction='ignore')
                w.writeheader()
                w.writerows(rows)
    new = not log.is_file()
    with open(log, 'a', newline='', encoding='utf8') as f:
        w = csv.writer(f)
        if new:
            w.writerow(LOG_FIELDS)
        w.writerow([csv_cell(c) for c in (datetime.date.today().isoformat(), name, device, ' '.join(sorted(k.hex() for k in keys)),
                                         ''.join((device_code or '').split()), ''.join((pc_id or '').split()))])


def player_code(device_code, pc_id, keys, name):
    """THA2 for a phone only (every loader reads it); THA3 when the player has a PC id."""
    if pc_id:
        return activation3(device_code or None, pc_id, keys, name)
    return activation(device_code, keys, name)[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('keygen'); s.add_argument('--keys', required=True)
    s = sub.add_parser('encrypt'); s.add_argument('src'); s.add_argument('dst'); s.add_argument('--key', required=True)
    s = sub.add_parser('decrypt'); s.add_argument('src'); s.add_argument('dst'); s.add_argument('--keys', required=True)
    s = sub.add_parser('activate')
    s.add_argument('--device-code'); s.add_argument('--pc-id'); s.add_argument('--keys', required=True)
    s.add_argument('--name', required=True); s.add_argument('--log')
    s = sub.add_parser('extra')
    for flag in ('--input', '--id', '--label', '--key', '--sign', '--password', '--out'):
        s.add_argument(flag, required=True)
    s = sub.add_parser('activate-all')
    for flag in ('--keys', '--log', '--out'):
        s.add_argument(flag, required=True)
    s = sub.add_parser('release')
    for flag in ('--input', '--keys', '--key', '--sign', '--password', '--out'):
        s.add_argument(flag, required=True)
    s.add_argument('--previous')
    s.add_argument('--no-hash-cache', action='store_true', help='read every data file (default: reuse the SHA-256 of '
                   'files whose size and change time match the last run, kept in <input>/.sha-cache.json)')
    s.add_argument('--min-loader-code', type=int, default=0, help='lowest loader versionCode that can use this release '
                   '(signed; the loader refuses the release with a "get the newest loader" message)')
    s.add_argument('--min-loader-version', help='that loader\'s versionName, for the message')
    s.add_argument('--apk-base', action='append', help='an older game APK players may have installed: adds a delta '
                   'from it to this release\'s APK (repeat for each)')
    s = sub.add_parser('pack')
    s.add_argument('--folder', required=True); s.add_argument('--out', required=True)
    s.add_argument('--update', action='store_true')
    s.add_argument('--min-loader', type=int, default=0, help='lowest loader versionCode (header; kinds 2 and 3)')
    s = sub.add_parser('verify')
    where = s.add_mutually_exclusive_group(required=True)
    where.add_argument('--folder'); where.add_argument('--pack')
    for flag in ('--keys', '--publisher'):
        s.add_argument(flag, required=True)
    a = ap.parse_args()
    if a.cmd == 'keygen':
        keys = Path(a.keys); keys.mkdir(parents=True, exist_ok=True)
        key = secrets.token_bytes(32)
        path = keys / f'content-{key_id(key).hex()}.key'
        path.write_text(key.hex() + '\n', encoding='ascii')
        print(json.dumps({'key': str(path), 'keyId': key_id(key).hex()}))
    elif a.cmd == 'encrypt':
        print(encrypt_file(load_key(a.key), a.src, a.dst))
    elif a.cmd == 'decrypt':
        keys = load_keys(a.keys)
        with open(a.src, 'rb') as i, open(a.dst, 'wb') as o:
            print(decrypt_stream(key_for(keys, a.src), i, o))
    elif a.cmd == 'activate':
        if not (a.device_code or a.pc_id):
            sys.exit('give --device-code (phone), --pc-id (PC), or both')
        if a.name[:1] in FORMULA_START + ("'",):
            sys.exit('--name must not start with = + - @ \' or a tab: the activation log is a spreadsheet file')
        keys = load_keys(a.keys)
        code = player_code(a.device_code, a.pc_id, keys, a.name)
        if a.log:
            log_activation(a.log, a.name, device_of(a.device_code, a.pc_id), keys, a.device_code, a.pc_id)
        print(code)
    elif a.cmd == 'extra':
        cmd_extra(a)
    elif a.cmd == 'activate-all':
        keys = load_keys(a.keys)
        latest = {}
        with open(a.log, newline='', encoding='utf8') as f:
            for row in csv.DictReader(f):
                if row.get('deviceCode') or row.get('pcId'):
                    latest[row['device']] = row
        lines = []
        for row in latest.values():
            dc, pc = row.get('deviceCode') or '', row.get('pcId') or ''
            name = csv_text(row['name'])
            code = player_code(dc, pc, keys, name)
            log_activation(a.log, name, device_of(dc, pc), keys, dc, pc)
            lines.append(f'{name}\t{code}')
        Path(a.out).write_text('\n'.join(lines) + '\n', encoding='utf8')
        print(json.dumps({'phones': len(lines), 'keys': len(keys), 'codes': str(Path(a.out))}))
    elif a.cmd == 'release':
        cmd_release(a)
    elif a.cmd == 'pack':
        cmd_pack(a)
    elif a.cmd == 'verify':
        cmd_verify(a)


if __name__ == '__main__':
    main()
