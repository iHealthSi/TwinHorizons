"""Twin Horizons save manager: a small web page for the saves of the game on a phone and on this PC.

  python save_gui.py [--port 8765] [--no-open] [--adb adb] [--serial S] [--store ./saves]
                     [--game DIR | --names FILE]

Opens http://127.0.0.1:8765. The server listens on this PC only. It calls the functions of tools/th_save.py, so the
safety rules stay the same: push and wipe stop the game and back the phone's save up first. Push and wipe also need
a typed confirmation word (checked by the server, not only by the page).
It works without a phone too: add a save file, look at it, edit it, download it. Phone actions need adb and USB
debugging.
Tab "Edit a save" (save_edit.py) changes a stored save and stores the result as a new save on this PC; it never
writes to the phone. It needs the names map of the PC pack: <game folder>/extra/pc/names.json (--game or TH_GAME,
or --names FILE).
Bad Hedgehog Studio, MIT licence.
"""
from __future__ import annotations
import argparse, contextlib, io, json, os, sys, threading, time, webbrowser
from argparse import Namespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import th_save as st  # noqa: E402
import save_edit as se  # noqa: E402

LOCK = threading.Lock()  # one adb job at a time
CONFIRM = {'push': 'PUSH', 'wipe': 'WIPE'}
NAMES_HELP = 'Names come with the PC pack: unpack it into your game folder (--game).'
PACKAGE = getattr(st, 'PACKAGE', 'app.twinhorizons.game')
CURRENCY = {2: 'Gold', 95: '\uffe5 (yen)'}
ITEM_KINDS = {  # (genre, detail or None) -> label; [INFER] from the server tables
    (1, None): 'Character cards', (2, None): 'Weapons', (3, None): 'Runes', (19, None): 'Costumes',
    (6, 25): 'Main-screen backgrounds', (6, 22): 'Player-list badges',
}


# ---------------------------------------------------------------- summary of one save
def when(ts):
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(ts)) if isinstance(ts, (int, float)) and ts > 1e9 else ''


def size(v):
    return len(v) if isinstance(v, (dict, list, str)) else v


def summarize(state: dict) -> dict:
    players = state.get('players') or {}
    if not players:
        return {'empty': True, 'updatedAt': state.get('updatedAt', '')}
    account, p = next(iter(players.items()))
    inv = [i for i in p.get('inventory') or [] if isinstance(i, dict)]
    kinds = {}
    for label_key, label in ITEM_KINDS.items():
        g, d = label_key
        rows = [i for i in inv if i.get('genre') == g and (d is None or i.get('detail') == d)]
        kinds[label] = {'entries': len(rows), 'items': sum(int(i.get('count') or 0) for i in rows)}
    levels = [l for l in p.get('levels') or [] if isinstance(l, dict)]
    chapters = {}
    for l in levels:
        i = int(l.get('id', 0))
        c = chapters.setdefault(i >> 16, {'stages': 0, 'difficulties': set(), 'stars': 0})
        c['stages'] += 1
        c['difficulties'].add(i & 255)
        c['stars'] += bin(int(l.get('star', 0)) & 7).count('1')
    cafe = p.get('cafe') or {}
    mail = p.get('mail') or {}
    phone = p.get('phone') or {}
    girls = [g for g in p.get('girls') or [] if isinstance(g, dict)]
    return {
        'account': account, 'name': p.get('name'), 'level': p.get('level'), 'exp': p.get('exp'),
        'fightPower': p.get('fightPower'), 'registered': when(p.get('registerTime')),
        'lastLogin': p.get('lastLoginAt', ''), 'updatedAt': state.get('updatedAt', ''),
        'currencies': [{'id': m.get('id'), 'name': CURRENCY.get(m.get('id'), 'Currency %s' % m.get('id')),
                        'count': m.get('count')} for m in p.get('money') or [] if isinstance(m, dict)],
        'story': {'stagesCleared': len(levels),
                  'chapters': [{'chapter': k, 'stages': v['stages'], 'difficulties': sorted(v['difficulties']),
                                'stars': v['stars']} for k, v in sorted(chapters.items())]},
        'girls': [{'girlId': g.get('girlId'), 'level': g.get('level'), 'mood': g.get('moodValue'),
                   'vigor': g.get('vigor')} for g in girls],
        'items': {'total entries': len(inv), 'kinds': kinds},
        'cafe': {'furniture': size(cafe.get('furniture')), 'pets': size(cafe.get('pets')),
                 'rooms': size(cafe.get('rooms')), 'level': size(cafe.get('level')),
                 'coffees': size(cafe.get('coffees'))},
        'other': {'formations': size(p.get('formations')), 'mail messages': size(mail.get('messages')),
                  'phone letters': size(phone.get('letters')), 'task values': size(p.get('taskValues')),
                  'pending gacha': bool((p.get('gacha') or {}).get('pending')),
                  'eight-day sign-in days': (p.get('eightDaySignUp') or {}).get('cumulativeDays')},
        'keys': {k: size(v) if isinstance(v, (dict, list, str)) else v for k, v in p.items()},
    }


def headline(state):
    s = summarize(state)
    if s.get('empty'):
        return 'empty save'
    gold = next((c['count'] for c in s['currencies'] if c['id'] == 2), None)
    return 'Lv %s, power %s, %d stages cleared, %d girls%s' % (
        s['level'], s['fightPower'], s['story']['stagesCleared'], len(s['girls']),
        ', %s gold' % gold if gold is not None else '')


# ---------------------------------------------------------------- actions (call save_tool)
class Failure(Exception):
    pass


def run_tool(fn, *args):
    """Run a save_tool function; return its printed text. SystemExit(message) becomes Failure(message)."""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            result = fn(*args)
    except SystemExit as e:
        raise Failure(str(e.code) if e.code not in (None, 0) else buf.getvalue().strip() or 'stopped')
    except Exception as e:  # adb timeout, disk error, ...
        raise Failure('%s: %s' % (type(e).__name__, e))
    return buf.getvalue().strip(), result


class BadInput(Failure):
    pass


class App:
    def __init__(self, adb, serial, store, names_path):
        self.store = store
        self.names_path = names_path      # Path or None
        self._names = None
        self._meta = {}                   # folder name -> (stat key, row or None); see backups()
        self.phone = st.Phone(adb, PACKAGE, serial)

    def phone_save(self):
        """The phone's save as bytes, or None when the phone has none."""
        if not run_tool(self.phone.has_save)[1]:
            return None
        return run_tool(self.phone.read, self.phone.save)[1]

    def phone_status(self):
        with LOCK:
            out = {'model': '', 'connected': False}
            try:
                run_tool(self.phone.check)
                out.update(connected=True, model=self.phone.model())
                out['hasSave'] = bool(run_tool(self.phone.has_save)[1])
                if out['hasSave']:
                    body = self.phone_save()
                    known = [r['name'] for r in st.saves(self.store) if r['sha256'] == st.sha(body)]
                    out.update(bytes=len(body), sha256=st.sha(body)[:12], onPc=known[-1] if known else None)
                out['copies'] = len(run_tool(self.phone.copies)[1])
            except Failure as e:
                out['error'] = str(e)
            return out

    def info(self):
        try:
            self.load_names()
            return {'names': True, 'message': ''}
        except Failure as e:
            return {'names': False, 'message': str(e).replace('NAMES: ', '', 1)}

    def phone_summary(self):
        with LOCK:
            run_tool(self.phone.check)
            if not run_tool(self.phone.has_save)[1]:
                return {'empty': True, 'note': 'the phone has no save'}
            body = self.phone_save()
            if body is None:
                return {'empty': True, 'note': 'the phone has no save'}
            if not st.looks_like_a_save(body):
                raise Failure('the save on the phone is not a JSON object')
            s = summarize(json.loads(body.decode('utf8')))
            s['sha256'] = st.sha(body)[:12]
            s['bytes'] = len(body)
            return s

    @staticmethod
    def read_row(folder):
        """(row, info, body) of one backup folder as st.saves() builds the row, or None when info.json is not valid."""
        body = (folder / 'state.json').read_bytes()
        try:
            info = json.loads((folder / 'info.json').read_text(encoding='utf8')) if (folder / 'info.json').is_file() else {}
            if not isinstance(info, dict):
                raise ValueError('not an object')
        except (ValueError, OSError):
            print('warning: skipping %s: info.json is not valid JSON' % folder.name, file=sys.stderr)
            return None
        return {'name': folder.name, 'bytes': len(body), 'sha256': st.sha(body), 'label': info.get('label', ''),
                'path': folder / 'state.json'}, info, body

    def backups(self):
        # A click must not read and hash every backup again: rows are cached by the stat of the two files.
        store = self.store
        folders = sorted(p for p in store.iterdir() if (p / 'state.json').is_file()) if store.is_dir() else []
        rows, seen = [], {}
        for folder in folders:
            try:
                s = (folder / 'state.json').stat()
                i = folder / 'info.json'
                key = (s.st_mtime_ns, s.st_size, i.stat().st_mtime_ns if i.is_file() else None)
                hit = self._meta.get(folder.name)
                if hit and hit[0] == key:
                    row = hit[1]
                else:
                    got = self.read_row(folder)
                    row = None
                    if got:
                        r, info, body = got
                        try:
                            head = headline(json.loads(body.decode('utf8')))
                        except Exception:
                            head = 'unreadable'
                        row = {'name': r['name'], 'bytes': r['bytes'], 'sha256': r['sha256'][:12], 'label': r['label'],
                               'when': info.get('when', ''), 'reason': info.get('reason', ''), 'headline': head,
                               'copies': len(info.get('phoneCopies') or {})}
            except OSError:
                continue                # the folder went away while we looked
            seen[folder.name] = (key, row)
            if row:
                rows.append(row)
        self._meta = seen               # folders that no longer exist drop out
        return rows[::-1]

    def find(self, name):
        # Any folder the list shows (a hand-made copy too), but only a direct child of the store, by its exact name.
        if not isinstance(name, str) or name in ('', '.', '..') or name not in {p.name for p in self.store.iterdir()}:
            raise Failure('no such backup: %r' % name)
        folder = self.store / name
        got = self.read_row(folder) if (folder / 'state.json').is_file() else None
        if not got:
            raise Failure('no such backup: %r' % name)
        return got[0]

    def backup_summary(self, name):
        r = self.find(name)
        s = summarize(json.loads(r['path'].read_bytes().decode('utf8')))
        s['sha256'], s['bytes'] = r['sha256'][:12], r['bytes']
        return s

    def download(self, name):
        return self.find(name)['path'].read_bytes()

    def add_file(self, filename, label, content):
        if not isinstance(content, str):
            raise BadInput('no file content')
        body = content.encode('utf8')
        if not st.looks_like_a_save(body):
            raise BadInput('not a save file: the file is not a JSON object')
        stem = Path(str(filename or '')).stem
        folder, label = st.new_folder(self.store, label or stem or 'added')
        (folder / 'state.json').write_bytes(body)
        info = {'when': time.strftime('%Y-%m-%d %H:%M:%S'), 'label': label, 'reason': 'added from a file',
                'source': str(filename or ''), 'bytes': len(body), 'sha256': st.sha(body)}
        (folder / 'info.json').write_text(json.dumps(info, indent=2, ensure_ascii=False) + '\n', encoding='utf8')
        return {'name': folder.name}

    def do_backup(self, label):
        with LOCK:
            run_tool(self.phone.check)
            text, folder = run_tool(st.backup, self.phone, self.store, label or '')
            return {'message': text}

    def do_push(self, name):
        r = self.find(name)
        with LOCK:
            text, _ = run_tool(st.cmd_push, Namespace(store=self.store, save=str(r['path'])), self.phone)
            return {'message': text}

    def do_wipe(self):
        with LOCK:
            text, _ = run_tool(st.cmd_wipe, Namespace(store=self.store), self.phone)
            return {'message': text}

    # ------------------------------------------------------------ "Edit a save" tab (save_edit.py)
    def load_names(self):
        if self.names_path is None or not self.names_path.is_file():
            raise Failure('NAMES: ' + NAMES_HELP)
        stamp = self.names_path.stat().st_mtime
        if self._names is None or self._names[0] != stamp:
            try:
                names = json.loads(self.names_path.read_text(encoding='utf8'))
            except (ValueError, OSError):
                raise Failure('NAMES: the names file %s cannot be read. %s' % (self.names_path, NAMES_HELP))
            self._names = (stamp, names)
        return self._names[1]

    def edit_load(self, name):
        r = self.find(name)
        state = json.loads(r['path'].read_bytes().decode('utf8'))
        try:
            return {'name': name, 'headline': headline(state), 'model': se.model(state, self.load_names())}
        except se.EditError as e:
            raise Failure(str(e))
        except (KeyError, TypeError, AttributeError):
            raise Failure('NAMES: the names file does not fit this save. ' + NAMES_HELP)

    def edit_save(self, name, changes, label):
        if not isinstance(changes, dict):
            raise Failure('bad changes')
        r = self.find(name)
        try:
            state = json.loads(r['path'].read_bytes().decode('utf8'))
        except ValueError:
            raise Failure('backup %s is not valid JSON' % name)
        try:
            new, log = se.apply(state, changes, self.load_names())
        except se.EditError as e:
            raise Failure(str(e))
        except (KeyError, TypeError, AttributeError):
            raise Failure('NAMES: the names file does not fit this save. ' + NAMES_HELP)
        if not log:
            raise Failure('nothing to save: no value differs from the backup')
        new['updatedAt'] = time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime())
        body = (json.dumps(new, ensure_ascii=False, indent=2) + '\n').encode('utf8')
        folder, label = st.new_folder(self.store, 'edited' + ('-' + label if label else ''))
        (folder / 'state.json').write_bytes(body)
        info = {'when': time.strftime('%Y-%m-%d %H:%M:%S'), 'label': label, 'reason': 'edited from ' + name,
                'editedFrom': name, 'edits': log, 'bytes': len(body), 'sha256': st.sha(body)}
        (folder / 'info.json').write_text(json.dumps(info, indent=2, ensure_ascii=False) + '\n', encoding='utf8')
        return {'name': folder.name, 'log': log}


# ---------------------------------------------------------------- HTTP
def make_handler(app, port):
    allowed_hosts = {'127.0.0.1:%d' % port, 'localhost:%d' % port}

    class H(BaseHTTPRequestHandler):
        server_version = 'TwinHorizonsSaveGui'

        def log_message(self, *a):
            pass

        def send(self, code, body, ctype='application/json; charset=utf-8', filename=None):
            data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode('utf8')
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            if filename:
                self.send_header('Content-Disposition', 'attachment; filename="%s"' % filename)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)

        def guarded(self):
            # DNS-rebinding and cross-site protection: this server can wipe a save.
            if self.headers.get('Host') not in allowed_hosts:
                self.send(403, {'error': 'bad Host header'})
                return False
            if self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
                self.send(403, {'error': 'cross-site request'})
                return False
            origin = self.headers.get('Origin')
            if origin and origin.split('://', 1)[-1] not in allowed_hosts:
                self.send(403, {'error': 'bad Origin'})
                return False
            return True

        def do_GET(self):
            if not self.guarded():
                return
            u = urlparse(self.path)
            q = parse_qs(u.query)
            try:
                if u.path == '/':
                    return self.send(200, PAGE, 'text/html; charset=utf-8')
                if u.path == '/api/phone':
                    return self.send(200, app.phone_status())
                if u.path == '/api/phone/summary':
                    return self.send(200, app.phone_summary())
                if u.path == '/api/info':
                    return self.send(200, app.info())
                if u.path == '/api/download':
                    name = (q.get('name') or [''])[0]
                    return self.send(200, app.download(name), 'application/json', name + '.json')
                if u.path == '/api/backups':
                    return self.send(200, app.backups())
                if u.path == '/api/backup/summary':
                    return self.send(200, app.backup_summary((q.get('name') or [''])[0]))
                if u.path == '/api/edit/load':
                    return self.send(200, app.edit_load((q.get('name') or [''])[0]))
                self.send(404, {'error': 'not found'})
            except Failure as e:
                self.send(500, {'error': str(e)})
            except (ValueError, OSError):
                self.send(500, {'error': 'unreadable backup data (bad JSON or encoding)'})

        def do_POST(self):
            if not self.guarded():
                return
            if self.headers.get('X-TH-GUI') != '1':
                return self.send(403, {'error': 'missing X-TH-GUI header'})
            try:
                n = int(self.headers.get('Content-Length') or 0)
                if n < 0 or n > 20_000_000:
                    return self.send(413 if n > 0 else 400, {'error': 'bad body size'})
                body = json.loads(self.rfile.read(n) or b'{}')
                if not isinstance(body, dict):
                    raise ValueError('not an object')
                path = urlparse(self.path).path
                action = path.rsplit('/', 1)[-1]
                if action in CONFIRM and body.get('confirm') != CONFIRM[action]:
                    return self.send(400, {'error': 'confirmation word missing or wrong: type %s' % CONFIRM[action]})
                if path == '/api/upload':
                    return self.send(200, app.add_file(body.get('filename'), str(body.get('label') or ''),
                                                       body.get('content')))
                if path == '/api/backup':
                    return self.send(200, app.do_backup(str(body.get('label') or '')))
                if path == '/api/push':
                    return self.send(200, app.do_push(str(body.get('name') or '')))
                if path == '/api/wipe':
                    return self.send(200, app.do_wipe())
                if path == '/api/edit/save':
                    return self.send(200, app.edit_save(str(body.get('name') or ''), body.get('changes'),
                                                        str(body.get('label') or '')))
                self.send(404, {'error': 'not found'})
            except BadInput as e:
                self.send(400, {'error': str(e)})
            except Failure as e:
                self.send(500, {'error': str(e)})
            except ValueError:
                self.send(400, {'error': 'bad JSON'})
            except OSError:
                self.send(500, {'error': 'file error'})

    return H


PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Twin Horizons save manager</title>
<style>
:root{--bg:#f6f5f2;--card:#fff;--ink:#1d1d1f;--mute:#6b6b70;--line:#dedcd6;--accent:#2f6fed;--danger:#c62828;--ok:#1b7f3b}
@media (prefers-color-scheme:dark){:root{--bg:#161618;--card:#212124;--ink:#ececee;--mute:#9a9aa2;--line:#35353a;--accent:#6b9bff;--danger:#ff6b6b;--ok:#4cc474}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,Segoe UI,sans-serif}
main{max-width:1100px;margin:0 auto;padding:20px 16px 60px}
h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:0 0 10px}
.sub{color:var(--mute);margin-bottom:18px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:800px){.grid{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:16px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
button{font:inherit;padding:7px 13px;border-radius:7px;border:1px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer}
button:hover:not(:disabled){border-color:var(--accent)}button:disabled{opacity:.45;cursor:not-allowed}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
button.danger{border-color:var(--danger);color:var(--danger)}button.danger.fill{background:var(--danger);color:#fff}
input[type=text]{font:inherit;padding:7px 9px;border-radius:7px;border:1px solid var(--line);background:var(--bg);color:var(--ink)}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mute);font-weight:500;font-size:13px}tr.pick{cursor:pointer}tr.pick:hover{background:var(--bg)}tr.sel{outline:2px solid var(--accent);outline-offset:-2px}
.kv{display:grid;grid-template-columns:max-content 1fr;gap:3px 14px}.kv span:nth-child(odd){color:var(--mute)}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:13px}.mute{color:var(--mute)}.ok{color:var(--ok)}.bad{color:var(--danger)}
.pill{display:inline-block;padding:1px 8px;border-radius:99px;border:1px solid var(--line);font-size:12px;margin:0 4px 4px 0}
#msg{position:sticky;top:0;z-index:5;margin-bottom:12px}.note{padding:10px 14px;border-radius:8px;border:1px solid var(--line);background:var(--card)}
.note.err{border-color:var(--danger);color:var(--danger)}.note.good{border-color:var(--ok)}
dialog{border:1px solid var(--danger);border-radius:12px;background:var(--card);color:var(--ink);max-width:560px;width:calc(100% - 32px);padding:20px}
dialog::backdrop{background:#0008}.warn{border-left:4px solid var(--danger);padding:6px 12px;margin:10px 0;background:var(--bg)}
details{margin-top:10px}summary{cursor:pointer;color:var(--mute)}pre{overflow:auto;max-height:260px;background:var(--bg);padding:8px;border-radius:6px}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}::selection{background:color-mix(in srgb,var(--accent) 28%,transparent)}
table,input[type=number],.num{font-variant-numeric:tabular-nums}
.tabs{display:flex;gap:2px;border-bottom:1px solid var(--line);margin:0 0 18px}
.tabs button{border:0;border-bottom:2px solid transparent;border-radius:0;background:none;padding:9px 14px;margin-bottom:-1px;color:var(--mute)}
.tabs button:hover{color:var(--ink)}.tabs button[aria-selected=true]{color:var(--ink);border-bottom-color:var(--accent);font-weight:600}
.linkish{border:0;background:none;padding:0;color:var(--accent);text-decoration:underline;text-underline-offset:2px}
.ed{display:grid;grid-template-columns:160px minmax(0,1fr);gap:20px;align-items:start}
.ed nav{position:sticky;top:12px;display:flex;flex-direction:column;gap:2px}
.ed nav a{color:var(--mute);text-decoration:none;padding:6px 10px;border-radius:6px;display:flex;justify-content:space-between}
.ed nav a:hover{color:var(--ink);background:var(--card)}.ed nav a b{font-weight:500;color:var(--accent);font-size:13px}
@media(max-width:820px){.ed{grid-template-columns:1fr}.ed nav{position:static;flex-direction:row;flex-wrap:wrap}}
.ed section.card{scroll-margin-top:12px;padding:16px 18px}
.ed h2{display:flex;align-items:center;gap:4px;font-size:16px;margin:0 0 4px}
.lead{color:var(--mute);margin:0 0 14px;max-width:72ch}
input[type=number]{width:9.5em;font:inherit;padding:5px 8px;border-radius:6px;border:1px solid var(--line);background:var(--bg);color:var(--ink);text-align:right}
input.sm{width:5.5em}select{font:inherit;padding:5px 6px;border-radius:6px;border:1px solid var(--line);background:var(--bg);color:var(--ink)}
.chg{border-color:var(--accent)!important;background:color-mix(in srgb,var(--accent) 13%,var(--bg))!important}
.badin{border-color:var(--danger)!important;background:color-mix(in srgb,var(--danger) 10%,var(--bg))!important}
.of{color:var(--mute);font-size:13px;margin-left:5px;white-space:nowrap}
.i{border:0;background:none;padding:3px;border-radius:50%;color:var(--mute);line-height:0;cursor:help}.i:hover,.i[aria-expanded=true]{color:var(--accent)}
#tip{position:fixed;inset:auto;margin:0;max-width:330px;padding:10px 13px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);box-shadow:0 8px 24px #0003;font-size:14px;line-height:1.45}
.fields{display:grid;grid-template-columns:max-content max-content;gap:10px 18px;align-items:center}
.fields>span:nth-child(odd){color:var(--mute);display:flex;align-items:center;gap:2px}
.ed td{vertical-align:middle}.ed td.nm{min-width:12em}
.tools{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:0 0 12px}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}
.seg button{border:0;border-radius:0;border-right:1px solid var(--line)}.seg button:last-child{border-right:0}
.seg button[aria-pressed=true]{background:var(--accent);color:#fff}
.ch{border-top:1px solid var(--line)}.ch>summary{list-style:none;display:flex;gap:12px;align-items:center;padding:9px 2px;color:var(--ink)}
.ch>summary::-webkit-details-marker{display:none}.ch>summary .t{flex:1;min-width:0}.ch>summary .t span{color:var(--mute)}
.ch>summary::before{content:"";width:7px;height:7px;border-right:2px solid var(--mute);border-bottom:2px solid var(--mute);transform:rotate(-45deg);transition:transform .15s ease-out;flex:none}
.ch[open]>summary::before{transform:rotate(45deg)}
.stg{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:4px 18px;padding:2px 0 12px 19px}
.stg label{display:flex;gap:7px;align-items:center}.stg .code{color:var(--mute);min-width:2.6em}
.meter{width:84px;height:6px;border-radius:3px;background:var(--line);overflow:hidden;flex:none}.meter i{display:block;height:100%;background:var(--ok)}
.state{font-size:13px}.state.on{color:var(--ok)}.state.off{color:var(--mute)}
.chips{display:flex;flex-wrap:wrap;gap:6px}.chips button{font-size:14px;padding:5px 10px}
.chips button.own,.chips button.own:disabled{color:var(--mute);border-style:dashed;cursor:default;opacity:1}.chips button.add{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 13%,var(--card))}
.grp{margin:12px 0 6px;font-weight:600}
.bar{position:sticky;bottom:0;z-index:4;margin-top:4px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;box-shadow:0 -6px 20px #0000001a}
.bar ul{margin:8px 0 4px;padding-left:20px;max-height:140px;overflow:auto;font-size:14px}
.empty{padding:28px;text-align:center;color:var(--mute)}
</style></head><body><main>
<h1>Twin Horizons &mdash; save manager</h1>
<div class="sub">Phone save &harr; saves on this PC. Push and wipe back up the phone's save first.</div>
<div class="tabs" role="tablist">
 <button role="tab" id="tPhone" aria-selected="true" aria-controls="pPhone">Phone and backups</button>
 <button role="tab" id="tEdit" aria-selected="false" aria-controls="pEdit">Edit a save</button>
</div>
<div id="msg"></div>
<div id="pPhone" role="tabpanel" aria-labelledby="tPhone">
<div class="grid">
 <section class="card"><h2>Phone</h2><div id="phone" class="mute">Checking the phone&hellip;</div>
  <div class="row" style="margin-top:12px">
   <button id="bPhoneRefresh">Refresh</button>
   <button id="bPhoneShow">Show current phone save</button>
  </div>
  <div class="row" style="margin-top:12px">
   <input id="label" type="text" placeholder="backup label (optional)" size="22">
   <button id="bBackup" class="primary">Back up phone save</button>
  </div>
  <div class="row" style="margin-top:12px"><button id="bWipe" class="danger">Wipe phone save&hellip;</button></div>
 </section>
 <section class="card"><h2>Selected</h2><div id="detail" class="mute">Click &ldquo;Show current phone save&rdquo; or a backup row.</div>
  <div class="row" style="margin-top:12px"><button id="bDownload" disabled>Download selected save</button>
   <button id="bPush" class="danger" disabled>Push selected backup to phone&hellip;</button></div>
 </section>
</div>
<section class="card"><h2>Backups on this PC <span id="count" class="mute"></span></h2>
 <div class="row" style="margin-bottom:10px"><input id="fAdd" type="file" accept=".json,application/json" hidden>
  <button id="bAdd">Add a save file&hellip;</button><span class="mute">A .json save from a backup or another PC. The label above names it.</span></div>
 <div style="overflow:auto"><table><thead><tr><th>Name</th><th>Summary</th><th>Size</th><th>Reason</th></tr></thead><tbody id="rows"></tbody></table></div>
</section>
</div>
<div id="pEdit" role="tabpanel" aria-labelledby="tEdit" hidden>
 <section class="card">
  <div class="row"><label for="eSrc">Backup to edit</label><select id="eSrc" style="max-width:100%"></select><button id="eOpen">Open</button></div>
  <p class="lead" style="margin:10px 0 0">Your changes are saved as a new backup on this PC. The phone keeps its save until you push that backup from <button class="linkish" data-goto="phone">Phone and backups</button>.</p>
 </section>
 <div id="eBody"></div>
</div>
<div id="tip" popover></div>
<dialog id="dlg"><h2 id="dTitle"></h2><div id="dBody"></div>
 <p>Type <b id="dWord" class="mono"></b> to confirm:</p>
 <div class="row"><input id="dInput" type="text" autocomplete="off" spellcheck="false">
 <button id="dGo" class="danger fill" disabled></button><button id="dCancel">Cancel</button></div>
</dialog>
<script>
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let selected=null, phoneInfo=null, busy=false, phoneSummary=null;
function note(text,kind){$('msg').innerHTML=text?`<div class="note ${kind||''}">${esc(text)}</div>`:''}
async function api(path,body){
  const o=body===undefined?{}:{method:'POST',headers:{'X-TH-GUI':'1','Content-Type':'application/json'},body:JSON.stringify(body)};
  const r=await fetch(path,o);const j=await r.json().catch(()=>({error:'bad reply'}));
  if(!r.ok)throw new Error(j.error||r.statusText);return j}
function setBusy(b){busy=b;document.body.style.cursor=b?'progress':'';
  for(const id of['bPhoneRefresh','bPhoneShow','bBackup','bWipe'])$(id).disabled=b;updatePush()}
function updatePush(){$('bPush').disabled=busy||!(selected&&selected.kind==='backup');$('bDownload').disabled=busy||!(selected&&selected.kind==='backup')}
async function guard(fn){if(busy)return;setBusy(true);note('');try{await fn()}catch(e){note(e.message,'err')}finally{setBusy(false)}}

async function loadPhone(){
  const p=await api('/api/phone');phoneInfo=p;
  if(!p.connected){$('phone').innerHTML=`<span class="bad">Not reachable.</span> ${esc(p.error)}`;return}
  $('phone').innerHTML=`<div class="kv"><span>Device</span><span>${esc(p.model)}</span>
   <span>Save</span><span>${p.hasSave?`${p.bytes.toLocaleString()} bytes, sha ${esc(p.sha256)}`:'none (the game makes a new one at next start)'}</span>
   <span>Backed up?</span><span>${!p.hasSave?'&ndash;':p.onPc?`<span class="ok">yes</span>, as <span class="mono">${esc(p.onPc)}</span>`:'<span class="bad">NOT on this PC yet</span>'}</span>
   <span>Save copies</span><span>${p.copies} on the phone</span></div>`}
async function loadBackups(){
  const rows=await api('/api/backups');$('count').textContent=`(${rows.length})`;
  $('rows').innerHTML=rows.map(r=>`<tr class="pick ${selected&&selected.name===r.name?'sel':''}" data-n="${esc(r.name)}">
   <td><span class="mono">${esc(r.name)}</span></td><td>${esc(r.headline)}</td>
   <td class="mono">${(r.bytes/1024).toFixed(0)} KB</td><td class="mute">${esc(r.reason||r.label)}</td></tr>`).join('')||'<tr><td colspan=4 class="mute">No backups yet.</td></tr>';
  document.querySelectorAll('tr.pick').forEach(tr=>tr.onclick=()=>guard(()=>showBackup(tr.dataset.n)))}
function kv(o){return `<div class="kv">${Object.entries(o).map(([k,v])=>`<span>${esc(k)}</span><span>${esc(v)}</span>`).join('')}</div>`}
function render(s,title){
  if(s.empty)return `<b>${esc(title)}</b><p class="mute">${esc(s.note||'Empty save (no player yet).')}</p>`;
  const st=s.story;
  return `<b>${esc(title)}</b>
  <h2 style="margin-top:12px">Player</h2>${kv({Name:s.name,'Manager level':`${s.level} (exp ${s.exp})`,'Fight power':s.fightPower,
    Registered:s.registered,'Last login':s.lastLogin,'Save written':s.updatedAt,Account:s.account})}
  <h2 style="margin-top:14px">Currencies</h2>${kv(Object.fromEntries(s.currencies.map(c=>[c.name,c.count])))}
  <h2 style="margin-top:14px">Story &mdash; ${st.stagesCleared} stages cleared</h2>
  ${st.chapters.length?`<table><tr><th>Chapter</th><th>Stages</th><th>Difficulty</th><th>Stars</th></tr>${st.chapters.map(c=>`<tr><td>${c.chapter}</td><td>${c.stages}</td><td>${c.difficulties.join(', ')}</td><td>${c.stars}</td></tr>`).join('')}</table>`:'<span class="mute">no stage cleared</span>'}
  <h2 style="margin-top:14px">Collection</h2>${kv(Object.fromEntries(Object.entries(s.items.kinds).map(([k,v])=>[k,`${v.entries} kinds, ${v.items} total`]).concat([['All inventory entries',s.items['total entries']]])))}
  <h2 style="margin-top:14px">Girls (${s.girls.length})</h2>
  <div>${s.girls.map(g=>`<span class="pill" title="mood ${g.mood}, vigor ${g.vigor}">#${g.girlId} Lv ${g.level}</span>`).join('')||'<span class="mute">none</span>'}</div>
  <h2 style="margin-top:14px">Cafe</h2>${kv(s.cafe)}
  <h2 style="margin-top:14px">Other</h2>${kv(s.other)}
  <details><summary>All top-level save fields</summary><pre>${esc(JSON.stringify(s.keys,null,1))}</pre></details>
  <div class="mute mono" style="margin-top:8px">sha ${esc(s.sha256)} &middot; ${s.bytes.toLocaleString()} bytes</div>`}
function markSel(){document.querySelectorAll('tr.pick').forEach(tr=>tr.classList.toggle('sel',!!selected&&selected.name===tr.dataset.n))}
async function showPhone(){const s=await api('/api/phone/summary');phoneSummary=s;
  selected={kind:'phone'};$('detail').innerHTML=render(s,'Current phone save');updatePush();markSel()}
async function showBackup(name){const s=await api('/api/backup/summary?name='+encodeURIComponent(name));
  selected={kind:'backup',name,summary:s};$('detail').innerHTML=render(s,'Backup '+name);updatePush();markSel()}

function confirmDialog({title,body,word,go}){return new Promise(res=>{
  const d=$('dlg');$('dTitle').textContent=title;$('dBody').innerHTML=body;$('dWord').textContent=word;
  $('dGo').textContent=go;$('dInput').value='';$('dGo').disabled=true;
  $('dInput').oninput=()=>$('dGo').disabled=$('dInput').value!==word;
  $('dCancel').onclick=()=>{d.close();res(false)};$('dGo').onclick=()=>{d.close();res(true)};d.oncancel=()=>res(false);
  d.showModal();$('dInput').focus()})}
const short=s=>s&&!s.empty?`Lv ${s.level}, power ${s.fightPower}, ${s.story.stagesCleared} stages, ${s.girls.length} girls`:'empty';

$('bPhoneRefresh').onclick=()=>guard(async()=>{await loadPhone();await loadBackups()});
$('bPhoneShow').onclick=()=>guard(showPhone);
$('bAdd').onclick=()=>$('fAdd').click();
$('fAdd').onchange=()=>guard(async()=>{const f=$('fAdd').files[0];if(!f)return;const text=await f.text();$('fAdd').value='';
  const r=await api('/api/upload',{filename:f.name,label:$('label').value,content:text});
  note('Added as '+r.name,'good');await loadBackups()});
$('bDownload').onclick=()=>{if(selected&&selected.kind==='backup')location.href='/api/download?name='+encodeURIComponent(selected.name)};
$('bBackup').onclick=()=>guard(async()=>{const r=await api('/api/backup',{label:$('label').value});
  note(r.message||'Done','good');$('label').value='';await loadPhone();await loadBackups()});
$('bPush').onclick=()=>guard(async()=>{
  if(!selected||selected.kind!=='backup')return;
  let cur='unknown';try{cur=short(await api('/api/phone/summary'))}catch(e){cur='could not read ('+e.message+')'}
  const ok=await confirmDialog({title:'Push backup to phone',word:'PUSH',go:'Push to phone',
   body:`<div class="warn"><b>This replaces the save on the phone.</b> The game is stopped. The current phone save is backed up to this PC first.</div>
   <div class="kv"><span>Phone now</span><span>${esc(cur)}</span><span>Will become</span><span>${esc(short(selected.summary))}</span>
   <span>Backup</span><span class="mono">${esc(selected.name)}</span></div>`});
  if(!ok)return;const r=await api('/api/push',{name:selected.name,confirm:'PUSH'});
  note(r.message||'Pushed','good');await loadPhone();await loadBackups()});
$('bWipe').onclick=()=>guard(async()=>{
  let cur='unknown';try{cur=short(await api('/api/phone/summary'))}catch(e){cur='could not read ('+e.message+')'}
  const ok=await confirmDialog({title:'Wipe phone save',word:'WIPE',go:'Wipe phone save',
   body:`<div class="warn"><b>This deletes the save on the phone.</b> The game is stopped and makes a new empty save at its next start. The current save is backed up to this PC first.</div>
   <div class="kv"><span>Phone now</span><span>${esc(cur)}</span></div>`});
  if(!ok)return;const r=await api('/api/wipe',{confirm:'WIPE'});
  note(r.message||'Wiped','good');selected=null;$('detail').textContent='';await loadPhone();await loadBackups()});

// ------------------------------------------------------------------ tabs
function tab(which){
  const edit=which==='edit';
  $('tPhone').setAttribute('aria-selected',!edit);$('tEdit').setAttribute('aria-selected',edit);
  $('pPhone').hidden=edit;$('pEdit').hidden=!edit;history.replaceState(null,'',edit?'#edit':'#');
  if(edit&&!E.listed)guard(listEditable)}
$('tPhone').onclick=()=>tab('phone');$('tEdit').onclick=()=>tab('edit');
document.addEventListener('click',ev=>{const g=ev.target.closest('[data-goto]');if(g)tab(g.dataset.goto)});

// ------------------------------------------------------------------ "i" hints
const ICON_I='<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.6" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M8 7.2v4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><circle cx="8" cy="4.9" r=".95" fill="currentColor"/></svg>';
const TIPS={
 level:'Your account level. A higher level raises the Power cap and opens some stages and modes. Max 300.',
 exp:'Progress inside the current Manager level. When it reaches the number shown, you go up one level. A new level sets it back to 0.',
 mode:'How paid packs work in this save: Free to play (none), Monthly budget (yen, \u00a51000 every month from the day you pick it) or Whale (Earth Coins). The game asks once; only this editor changes it. A new pick starts a new pay day.',
 prof:'The team strength shown on your profile. The game works it out again from your teams every time you log in and only ever raises it, so a lower number does not stay.',
 resources:'Everything you spend in the game. Each one has its own cap; the Max button fills it to that cap.',
 addres:'Event currencies you have never had. They only matter while their event shop is open.',
 girls:'Every girl you have met. Cards for a girl you do not have yet are under Cards.',
 aff:'How close she is to you. Higher levels open her stories, voice lines and Affection rewards. Max 100; the four guest girls stop at 50.',
 mood:'She gets tired while she works in the cafe and recovers while she rests. Below 10 she shows the tired face. Max 100.',
 cards:'Each card is one outfit of a girl and fights in your teams.',
 brk:'Limit Break. Each step raises the card level cap: 40, 50, 60, then 70.',
 clv:'Card level. It cannot go above the cap of the card’s Limit Break.',
 skills:'Skill levels of the card: Tactical, the two Passives and Resistance. Each goes from Lv. 1 to Lv. 4.',
 addcard:'Puts a new card in your collection at Lv. 1. A girl you did not have yet joins you with it.',
 story:'Clearing a stage here counts as winning it once with all three stars. It does not play the stage’s story scene.',
 storyto:'Clears every Normal stage from Chapter 1 up to the end of the chapter you pick.',
 unlocks:'Most features open when you clear one story stage. Unlock clears that stage and every Normal stage before it.',
 costumes:'Outfits from the dress shop and events. An added outfit is in your wardrobe the next time you open the game.',
};
const hint=k=>`<button type="button" class="i" data-tip="${k}" aria-label="What is this?" aria-expanded="false">${ICON_I}</button>`;
let tipFor=null;
document.addEventListener('click',ev=>{
  const b=ev.target.closest('.i');const t=$('tip');if(!b)return;
  ev.preventDefault();
  if(tipFor===b&&t.matches(':popover-open')){t.hidePopover();return}
  t.textContent=TIPS[b.dataset.tip]||b.dataset.text||'';t.showPopover();tipFor=b;b.setAttribute('aria-expanded','true');
  const r=b.getBoundingClientRect(),w=t.offsetWidth,h=t.offsetHeight;
  let x=Math.min(Math.max(8,r.left+r.width/2-w/2),innerWidth-w-8),y=r.bottom+6;if(y+h>innerHeight-8)y=r.top-h-6;
  t.style.left=x+'px';t.style.top=y+'px'});
$('tip').addEventListener('toggle',e=>{if(e.newState==='closed'&&tipFor){tipFor.setAttribute('aria-expanded','false');tipFor=null}});

// ------------------------------------------------------------------ editor state
const E={listed:false,name:null,m:null,d:null,diff:1,open:new Set(),cardGirl:'all',showLog:false};
const fmt=n=>Number(n).toLocaleString('en-US');
async function listEditable(select){
  const rows=await api('/api/backups');E.listed=true;
  $('eSrc').innerHTML=rows.map(r=>`<option value="${esc(r.name)}">${esc(r.name)} — ${esc(r.headline)}</option>`).join('');
  if(!rows.length){$('eBody').innerHTML='<div class="card empty">No backups on this PC yet. Back up the phone save first.</div>';return}
  const pick=select||rows[0].name;$('eSrc').value=pick;await openSave(pick)}
$('eOpen').onclick=()=>{if(E.d&&changeList().lines.length&&!confirm('Drop your changes to '+E.name+'?'))return;guard(()=>openSave($('eSrc').value))};
async function openSave(name){
  let r;try{r=await api('/api/edit/load?name='+encodeURIComponent(name))}catch(e){
    if(e.message.startsWith('NAMES:')){$('eBody').innerHTML=`<section class="card"><h2>Editing needs the names</h2><p class="lead">${esc(e.message.slice(6).trim())}</p><p class="mute">Saves can still be added, viewed and downloaded without them.</p></section>`;return}
    throw e}
  E.name=name;E.m=r.model;E.d=fresh(r.model);E.showLog=false;draw()}
function fresh(m){return{level:m.player.level,exp:m.player.exp,prof:m.player.proficiency,mode:m.player.progressMode,
  money:Object.fromEntries(m.money.map(x=>[x.id,x.count])),
  girls:Object.fromEntries(m.girls.map(g=>[g.id,{level:g.level,mood:g.mood}])),
  cards:Object.fromEntries(m.cards.map(c=>[c.guid,{level:c.level,brk:c.brk,skills:c.skills.slice()}])),
  addCards:[],clears:{},addCostumes:[]}}
const origClear=id=>{for(const c of E.m.story.chapters)for(const s of c.stages)if(s.id===id)return s.cleared;return false};
const isClear=id=>id in E.d.clears?E.d.clears[id]:origClear(id);
function setClear(id,on){if(on===origClear(id))delete E.d.clears[id];else E.d.clears[id]=on}
const cardByGuid=g=>E.m.cards.find(c=>c.guid==g);
const capOf=c=>c.caps[Math.min(E.d.cards[c.guid].brk,c.caps.length-1)];

// ------------------------------------------------------------------ changes = what differs from the backup
function changeList(){
  const m=E.m,d=E.d,ch={},lines=[];
  const pl={};if(d.level!==m.player.level){pl.level=d.level;lines.push(`Manager Lv. ${m.player.level} → ${d.level}`)}
  if(d.exp!==m.player.exp||pl.level){pl.exp=d.exp;if(d.exp!==m.player.exp)lines.push(`EXP ${fmt(m.player.exp)} → ${fmt(d.exp)}`)}
  if(d.prof!==m.player.proficiency){pl.proficiency=d.prof;lines.push(`Proficiency ${fmt(m.player.proficiency)} → ${fmt(d.prof)}`)}
  if(d.mode!==m.player.progressMode){const lb=id=>(m.player.progressModes.find(x=>x.id===id)||{}).label||id;pl.progressMode=d.mode;lines.push(`Experience ${lb(m.player.progressMode)} → ${lb(d.mode)}`)}
  if(Object.keys(pl).length)ch.player=pl;
  const mo={};for(const x of m.money)if(d.money[x.id]!==x.count){mo[x.id]=d.money[x.id];lines.push(`${x.name} ${fmt(x.count)} → ${fmt(d.money[x.id])}`)}
  for(const id of Object.keys(d.money))if(!m.money.some(x=>x.id==id)){mo[id]=d.money[id];const a=m.moneyAddable.find(x=>x.id==id);lines.push(`${a?a.name:id}: new, ${fmt(d.money[id])}`)}
  if(Object.keys(mo).length)ch.money=mo;
  const gi={};for(const g of m.girls){const v=d.girls[g.id],o={};
    if(v.level!==g.level){o.level=v.level;lines.push(`${g.name}: Affection Lv. ${g.level} → ${v.level}`)}
    if(v.mood!==g.mood){o.mood=v.mood;lines.push(`${g.name}: Mood ${g.mood} → ${v.mood}`)}
    if(Object.keys(o).length)gi[g.id]=o}
  if(Object.keys(gi).length)ch.girls=gi;
  const ca={};let cn=0;for(const c of m.cards){const v=d.cards[c.guid],o={};
    if(v.brk!==c.brk)o.brk=v.brk;if(v.level!==c.level)o.level=v.level;if(v.skills.join()!==c.skills.join())o.skills=v.skills;
    if(Object.keys(o).length){if(o.brk===undefined&&o.level!==undefined)o.brk=v.brk;ca[c.guid]=o;cn++}}
  if(cn){ch.cards=ca;lines.push(`${cn} card${cn>1?'s':''} upgraded`)}
  if(d.addCards.length){ch.addCards=d.addCards.map(x=>x.key);for(const x of d.addCards)lines.push(`New card: ${x.name}`)}
  const cl=Object.entries(d.clears);if(cl.length){ch.clears=Object.fromEntries(cl);
    const on=cl.filter(([,v])=>v).length,off=cl.length-on;
    if(on)lines.push(`Story: ${on} stage${on>1?'s':''} cleared`);if(off)lines.push(`Story: ${off} stage${off>1?'s':''} set back to not cleared`)}
  if(d.addCostumes.length){ch.addCostumes=d.addCostumes.map(x=>x.key);for(const x of d.addCostumes)lines.push(`New outfit: ${x.name}`)}
  return{changes:ch,lines}}

// ------------------------------------------------------------------ drawing
const num=(f,v,min,max,cls='',orig)=>`<input type="number" inputmode="numeric" data-f="${f}" value="${v}" min="${min}" max="${max}" class="${cls}${orig!==undefined&&v!==orig?' chg':''}">`;
const opts=(n0,n1,v)=>{let s='';for(let i=n0;i<=n1;i++)s+=`<option${i===v?' selected':''}>${i}</option>`;return s};
function draw(){
  const m=E.m;
  $('eBody').innerHTML=`<div class="ed"><nav aria-label="Parts of the save">
   ${['Player','Resources','Girls','Cards','Story','Unlocks','Outfits'].map(s=>`<a href="#e-${s.toLowerCase()}" data-sec="${s.toLowerCase()}">${s}<b></b></a>`).join('')}</nav>
   <div>${secPlayer()}${secMoney()}${secGirls()}${secCards()}${secStory()}${secUnlocks()}${secOutfits()}<div class="bar" id="eBar"></div></div></div>`;
  drawBar()}
function redraw(id,html){const el=$(id);if(el)el.outerHTML=html;drawBar()}
function secPlayer(){const p=E.m.player,d=E.d,need=p.expTable[d.level]||0;
  return `<section class="card" id="e-player"><h2>Player</h2><p class="lead">${esc(p.name)}</p>
  <div class="fields"><span>Manager Lv.${hint('level')}</span><span>${num('level',d.level,1,p.maxLevel,'sm',p.level)}<span class="of">of ${p.maxLevel}</span></span>
  <span>EXP${hint('exp')}</span><span>${num('exp',d.exp,0,Math.max(0,need-1),'',p.exp)}<span class="of">${need?`of ${fmt(need)} to the next level`:'max level'}</span></span>
  <span>Proficiency${hint('prof')}</span><span>${num('prof',d.prof,0,99999999,'',p.proficiency)}</span>
  <span>Experience${hint('mode')}</span><span><select data-f="mode" aria-label="Experience" class="${d.mode!==p.progressMode?'chg':''}">${p.progressModes.map(x=>`<option value="${x.id}"${x.id===d.mode?' selected':''}>${esc(x.label)}</option>`).join('')}</select>${p.progressSince?`<span class="of">since ${esc(p.progressSince)}</span>`:''}</span></div></section>`}
function secMoney(){const m=E.m,d=E.d;
  const rows=[...m.money.map(x=>({...x,orig:x.count})),...Object.keys(d.money).filter(id=>!m.money.some(x=>x.id==id)).map(id=>({...m.moneyAddable.find(a=>a.id==id),orig:0}))];
  return `<section class="card" id="e-resources"><h2>Resources${hint('resources')}</h2><p class="lead">Amounts you have now. Event currencies only show when the save has some.</p>
  <table><thead><tr><th>Resource</th><th>Amount</th><th></th></tr></thead><tbody>${rows.map(x=>`<tr><td class="nm">${esc(x.name)}<button type="button" class="i" data-text="${esc(x.use)}" aria-label="What is ${esc(x.name)}?" aria-expanded="false">${ICON_I}</button></td>
   <td>${num('money:'+x.id,d.money[x.id],0,x.max,'',x.orig)}</td><td><button data-act="maxmoney" data-id="${x.id}">Max</button> <span class="of">${fmt(x.max)}</span></td></tr>`).join('')}</tbody></table>
  <div class="tools" style="margin:12px 0 0"><select id="eAddRes" aria-label="Resource to add"><option value="">Add another resource…</option>${m.moneyAddable.filter(a=>!(a.id in d.money)).map(a=>`<option value="${a.id}">${esc(a.name)}</option>`).join('')}</select><button data-act="addmoney">Add</button>${hint('addres')}</div></section>`}
function secGirls(){const m=E.m,d=E.d;
  return `<section class="card" id="e-girls"><h2>Girls${hint('girls')}</h2><p class="lead">${m.girls.length} girls in your cafe.</p>
  <div class="tools"><button data-act="maxaff">Max Affection for every girl</button><button data-act="fullmood">Full Mood for every girl</button></div>
  <table><thead><tr><th>Girl</th><th>Affection Lv. ${hint('aff')}</th><th>Mood ${hint('mood')}</th></tr></thead><tbody>${m.girls.map(g=>`<tr><td class="nm">${esc(g.name)}</td>
   <td>${num('gl:'+g.id,d.girls[g.id].level,1,g.max,'sm',g.level)}<span class="of">of ${g.max}</span></td><td>${num('gm:'+g.id,d.girls[g.id].mood,0,100,'sm',g.mood)}<span class="of">of 100</span></td></tr>`).join('')}</tbody></table></section>`}
function secCards(){const m=E.m,d=E.d,f=E.cardGirl;
  const shown=m.cards.filter(c=>f==='all'||c.girlId==f);
  const girlsWithCards=[...new Map(m.cards.map(c=>[c.girlId,c.girl])).entries()];
  const addGirl=E.addGirl||String((m.allGirls[0]||{}).id),cat=(m.cardCatalog[addGirl]||[]).filter(c=>!d.addCards.some(a=>a.key===c.key));
  const sk=(c,i)=>{const v=d.cards[c.guid].skills[i];return `<select data-f="cs:${c.guid}:${i}" aria-label="${m.skillSlots[i]} skill" class="${v!==c.skills[i]?'chg':''}">${opts(1,m.cardMaxSkill,v)}</select>`};
  return `<section class="card" id="e-cards"><h2>Cards${hint('cards')}</h2><p class="lead">${m.cards.length} cards. Lv. and Limit Break as on the card screen.</p>
  <div class="tools"><select data-f="cardgirl" aria-label="Show cards of"><option value="all">All girls</option>${girlsWithCards.map(([id,n])=>`<option value="${id}"${f==id?' selected':''}>${esc(n)}</option>`).join('')}</select>
   <button data-act="maxcards">Max every card shown (${shown.length})</button></div>
  <div style="overflow:auto"><table><thead><tr><th>Card</th><th>L.Break ${hint('brk')}</th><th>Lv. ${hint('clv')}</th><th colspan="4">Skills: Tactical, Passive 1, Passive 2, Resistance ${hint('skills')}</th></tr></thead><tbody>
  ${shown.map(c=>{const v=d.cards[c.guid],cap=capOf(c);return `<tr><td class="nm">${esc(c.name)}</td>
   <td><select data-f="cb:${c.guid}" aria-label="Limit Break" class="${v.brk!==c.brk?'chg':''}">${opts(0,3,v.brk)}</select></td>
   <td>${num('cl:'+c.guid,v.level,1,cap,'sm',c.level)}<span class="of">of ${cap}</span></td>${[0,1,2,3].map(i=>`<td>${sk(c,i)}</td>`).join('')}</tr>`}).join('')}
  </tbody></table></div>
  <h2 style="margin-top:18px;font-size:15px">Add a card${hint('addcard')}</h2>
  <div class="tools"><select data-f="addgirl" aria-label="Girl">${m.allGirls.map(g=>`<option value="${g.id}"${addGirl==g.id?' selected':''}>${esc(g.name)}</option>`).join('')}</select>
   <select id="eAddCard" aria-label="Card">${cat.length?cat.map(c=>`<option value="${c.key}">${esc(c.name)}</option>`).join(''):'<option value="">She has every card</option>'}</select><button data-act="addcard"${cat.length?'':' disabled'}>Add</button></div>
  ${d.addCards.length?`<div class="chips">${d.addCards.map((a,i)=>`<button class="add" data-act="uncard" data-i="${i}" title="Remove">${esc(a.name)} &times;</button>`).join('')}</div>`:''}</section>`}
function secStory(){const m=E.m,dif=E.diff;
  const list=m.story.chapters.filter(c=>c.difficulty===dif);
  const normal=m.story.chapters.filter(c=>c.difficulty===1);
  return `<section class="card" id="e-story"><h2>Story${hint('story')}</h2><p class="lead">Open a chapter to pick single stages.</p>
  <div class="tools"><div class="seg" role="group" aria-label="Difficulty">${m.story.difficulties.map(x=>`<button data-act="diff" data-d="${x.id}" aria-pressed="${x.id===dif}">${x.label}</button>`).join('')}</div>
   <span style="flex:1"></span><label for="eUpTo">Clear the Normal story up to</label><select id="eUpTo">${normal.map(c=>`<option value="${c.key}">${esc(c.label)}</option>`).join('')}</select><button data-act="upto">Clear</button>${hint('storyto')}</div>
  ${list.map(c=>{const n=c.stages.filter(s=>isClear(s.id)).length,t=c.stages.length,changed=c.stages.some(s=>s.id in E.d.clears);
   return `<details class="ch" data-ch="${c.key}"${E.open.has(c.key)?' open':''}><summary><span class="t"><b>${esc(c.label)}</b> <span>${esc(c.title)}</span></span>
    <span class="meter" aria-hidden="true"><i style="width:${(100*n/t).toFixed(0)}%"></i></span><span class="num${changed?' chg':''}" style="min-width:6.5em;padding:0 4px;border-radius:4px;border:1px solid transparent">${n} of ${t} cleared</span>
    <button data-act="chall" data-ch="${c.key}"${n===t?' disabled':''}>Clear all</button><button data-act="chnone" data-ch="${c.key}"${n===0?' disabled':''}>Reset</button></summary>
    <div class="stg">${c.stages.map(s=>`<label><input type="checkbox" data-f="st:${s.id}"${isClear(s.id)?' checked':''}><span class="code">${s.code}</span>${esc(s.name)}</label>`).join('')}</div></details>`}).join('')}</section>`}
function secUnlocks(){const m=E.m;
  return `<section class="card" id="e-unlocks"><h2>Unlocks${hint('unlocks')}</h2><p class="lead">Features and the story stage that opens each one.</p>
  <table><thead><tr><th>Feature</th><th>Opens after</th><th>Now</th><th></th></tr></thead><tbody>${m.unlocks.map(u=>{const on=isClear(u.stage);return `<tr><td class="nm">${esc(u.name)}</td><td class="mute">${esc(u.where)}</td>
   <td><span class="state ${on?'on':'off'}">${on?'Unlocked':'Locked'}</span></td><td>${on?'':`<button data-act="unlock" data-s="${u.stage}">Unlock</button>`}</td></tr>`}).join('')}</tbody></table></section>`}
function secOutfits(){const m=E.m,d=E.d,by=new Map();
  for(const c of m.costumes){if(!by.has(c.girl))by.set(c.girl,[]);by.get(c.girl).push(c)}
  return `<section class="card" id="e-outfits"><h2>Outfits${hint('costumes')}</h2><p class="lead">${m.costumes.filter(c=>c.owned).length} of ${m.costumes.length} owned. Press an outfit to add it.</p>
  ${[...by.entries()].map(([g,cs])=>`<div class="grp">${esc(g)}</div><div class="chips">${cs.map(c=>{const added=d.addCostumes.some(a=>a.key===c.key);
   return c.owned?`<button class="own" disabled>${esc(c.name)} &middot; owned</button>`:`<button data-act="outfit" data-k="${c.key}" class="${added?'add':''}" aria-pressed="${added}">${esc(c.name)}${added?' &middot; added':''}</button>`}).join('')}</div>`).join('')}</section>`}
function drawBar(){const b=$('eBar');if(!b)return;const {lines}=changeList();const bad=document.querySelectorAll('#eBody .badin').length;
  const counts={player:0,resources:0,girls:0,cards:0,story:0,outfits:0};
  for(const l of lines){const k=/^(Manager|EXP|Proficiency|Experience)/.test(l)?'player':/Affection|Mood/.test(l)?'girls':/card/i.test(l)?'cards':/^Story/.test(l)?'story':/outfit/.test(l)?'outfits':'resources';counts[k]++}
  document.querySelectorAll('.ed nav a').forEach(a=>{const n=counts[a.dataset.sec];a.querySelector('b').textContent=n?n:''});
  b.innerHTML=`<div class="row"><b>${lines.length?`${lines.length} change${lines.length>1?'s':''}`:'No changes yet'}</b>
   ${lines.length?`<button class="linkish" data-act="log">${E.showLog?'Hide':'Show'} list</button>`:''}${bad?`<span class="bad">${bad} value${bad>1?'s are':' is'} out of range</span>`:''}
   <span style="flex:1"></span><input id="eLabel" type="text" placeholder="name for the backup (optional)" size="24" value="${esc(E.label||'')}">
   <button data-act="discard"${lines.length?'':' disabled'}>Discard</button><button class="primary" data-act="save"${lines.length&&!bad?'':' disabled'}>Save as new backup</button></div>
   ${E.showLog&&lines.length?`<ul>${lines.map(l=>`<li>${esc(l)}</li>`).join('')}</ul>`:''}`}

// ------------------------------------------------------------------ edits
function check(el){const v=Number(el.value),ok=el.value!==''&&Number.isInteger(v)&&v>=Number(el.min)&&v<=Number(el.max);el.classList.toggle('badin',!ok);return ok?v:null}
$('eBody').addEventListener('input',ev=>{const el=ev.target,f=el.dataset.f;if(!f||!E.d)return;const d=E.d,m=E.m;
  if(f==='cardgirl'){E.cardGirl=el.value;return redraw('e-cards',secCards())}
  if(f==='mode'){d.mode=el.value;return redraw('e-player',secPlayer())}
  if(f==='addgirl'){E.addGirl=el.value;return redraw('e-cards',secCards())}
  if(f.startsWith('st:')){setClear(Number(f.slice(3)),el.checked);redraw('e-story',secStory());return redraw('e-unlocks',secUnlocks())}
  if(f.startsWith('cs:')){const[,g,i]=f.split(':');d.cards[g].skills[i]=Number(el.value);el.classList.toggle('chg',d.cards[g].skills[i]!==cardByGuid(g).skills[i]);return drawBar()}
  if(f.startsWith('cb:')){const g=f.slice(3),c=cardByGuid(g);d.cards[g].brk=Number(el.value);d.cards[g].level=Math.min(d.cards[g].level,capOf(c));return redraw('e-cards',secCards())}
  const v=check(el);if(v===null)return drawBar();let orig;
  if(f==='level'){d.level=v;const need=m.player.expTable[v]||0,x=document.querySelector('[data-f=exp]');
    d.exp=Math.min(d.exp,Math.max(0,need-1));x.max=Math.max(0,need-1);x.value=d.exp;x.classList.toggle('chg',d.exp!==m.player.exp);x.classList.remove('badin');
    x.nextElementSibling.textContent=need?`of ${fmt(need)} to the next level`:'max level';orig=m.player.level}
  else if(f==='exp'){d.exp=v;orig=m.player.exp}
  else if(f==='prof'){d.prof=v;orig=m.player.proficiency}
  else if(f.startsWith('money:')){const id=f.slice(6);d.money[id]=v;const x=m.money.find(x=>x.id==id);orig=x?x.count:0}
  else if(f.startsWith('gl:')){const id=f.slice(3);d.girls[id].level=v;orig=m.girls.find(g=>g.id==id).level}
  else if(f.startsWith('gm:')){const id=f.slice(3);d.girls[id].mood=v;orig=m.girls.find(g=>g.id==id).mood}
  else if(f.startsWith('cl:')){const g=f.slice(3);d.cards[g].level=v;orig=cardByGuid(g).level}
  el.classList.toggle('chg',v!==orig);drawBar()});
$('eBody').addEventListener('toggle',ev=>{const c=ev.target.dataset&&ev.target.dataset.ch;if(c){ev.target.open?E.open.add(c):E.open.delete(c)}},true);
$('eBody').addEventListener('click',ev=>{const b=ev.target.closest('[data-act]');if(!b||!E.d)return;const d=E.d,m=E.m,a=b.dataset.act;
  if(b.closest('summary'))ev.preventDefault();
  const chapter=k=>m.story.chapters.find(c=>c.key===k);
  if(a==='maxmoney'){const x=m.money.find(x=>x.id==b.dataset.id)||m.moneyAddable.find(x=>x.id==b.dataset.id);d.money[x.id]=x.max;return redraw('e-resources',secMoney())}
  if(a==='addmoney'){const id=$('eAddRes').value;if(id){d.money[id]=0;redraw('e-resources',secMoney())}return}
  if(a==='maxaff'){for(const g of m.girls)d.girls[g.id].level=g.max;return redraw('e-girls',secGirls())}
  if(a==='fullmood'){for(const g of m.girls)d.girls[g.id].mood=100;return redraw('e-girls',secGirls())}
  if(a==='maxcards'){for(const c of m.cards)if(E.cardGirl==='all'||c.girlId==E.cardGirl){const v=d.cards[c.guid];v.brk=3;v.level=c.caps[3]||70;v.skills=v.skills.map(()=>m.cardMaxSkill)}return redraw('e-cards',secCards())}
  if(a==='addcard'){const k=$('eAddCard').value,g=E.addGirl||String((m.allGirls[0]||{}).id),c=(m.cardCatalog[g]||[]).find(x=>x.key===k);if(c)d.addCards.push(c);return redraw('e-cards',secCards())}
  if(a==='uncard'){d.addCards.splice(Number(b.dataset.i),1);return redraw('e-cards',secCards())}
  if(a==='diff'){E.diff=Number(b.dataset.d);return redraw('e-story',secStory())}
  if(a==='chall'||a==='chnone'){for(const s of chapter(b.dataset.ch).stages)setClear(s.id,a==='chall')}
  if(a==='upto'){const last=chapter($('eUpTo').value);if(!last||!last.stages.length)return;const end=Math.max(...last.stages.map(s=>s.id));for(const id of m.story.order)if((id>>16)<(last.stages[0].id>>16)||((id>>16)===(last.stages[0].id>>16)&&id<=end))setClear(id,true)}
  if(a==='unlock'){const s=Number(b.dataset.s);if((s&255)===1){for(const id of m.story.order){setClear(id,true);if(id===s)break}}else{for(const id of m.story.order)if((id>>16)<=(s>>16))setClear(id,true);setClear(s,true)}}
  if(['chall','chnone','upto','unlock'].includes(a)){redraw('e-story',secStory());return redraw('e-unlocks',secUnlocks())}
  if(a==='outfit'){const k=b.dataset.k,i=d.addCostumes.findIndex(x=>x.key===k);if(i>=0)d.addCostumes.splice(i,1);else d.addCostumes.push(m.costumes.find(c=>c.key===k));return redraw('e-outfits',secOutfits())}
  if(a==='log'){E.showLog=!E.showLog;return drawBar()}
  if(a==='discard'){if(confirm('Drop every change and show the backup as it is?')){E.d=fresh(m);draw()}return}
  if(a==='save')guard(async()=>{E.label=$('eLabel').value;const {changes}=changeList();
    const r=await api('/api/edit/save',{name:E.name,changes,label:E.label});E.label='';
    await loadBackups();await listEditable(r.name);
    note(`Saved as backup ${r.name} (${r.log.length} change${r.log.length>1?'s':''}). The phone still has its old save: push this backup from Phone and backups to play it.`,'good');
    $('msg').firstChild.insertAdjacentHTML('beforeend',' <a href="/api/download?name='+encodeURIComponent(r.name)+'">Download it</a>')})});
$('eBody').addEventListener('change',ev=>{if(ev.target.id==='eLabel')E.label=ev.target.value});
$('eBody').addEventListener('focusout',ev=>{const el=ev.target;if(el.matches('input.badin[type=number]')){const lo=Number(el.min),hi=Number(el.max),v=Math.round(Number(el.value));
  el.value=Number.isFinite(v)?Math.min(hi,Math.max(lo,v)):lo;el.dispatchEvent(new Event('input',{bubbles:true}))}});

guard(async()=>{await loadBackups();await loadPhone()});
if(location.hash.startsWith('#e'))tab('edit');
</script></main></body></html>'''


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--adb', default=os.environ.get('TH_ADB') or 'adb', help='path of adb (default: TH_ADB, else adb on PATH)')
    p.add_argument('--serial', help='adb device serial, when more than one device is connected')
    p.add_argument('--store', type=Path, default=Path(os.environ.get('TH_SAVES') or 'saves'),
                   help='folder of the saves on this PC (default: TH_SAVES, else ./saves)')
    p.add_argument('--game', type=Path, default=os.environ.get('TH_GAME') or None,
                   help='game folder; the names map is <game>/extra/pc/names.json (default: env TH_GAME)')
    p.add_argument('--names', type=Path, help='names map file (overrides --game)')
    p.add_argument('--no-open', action='store_true', help='do not open the browser')
    a = p.parse_args(argv)
    names = a.names or (Path(a.game) / 'extra' / 'pc' / 'names.json' if a.game else None)
    server = ThreadingHTTPServer(('127.0.0.1', a.port), make_handler(App(a.adb, a.serial, a.store, names), a.port))
    url = 'http://127.0.0.1:%d' % a.port
    print('Twin Horizons save manager at %s (Ctrl+C to stop)' % url)
    if not a.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
