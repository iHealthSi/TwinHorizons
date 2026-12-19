"""Save editing for the Twin Horizons save manager (save_gui.py, tab "Edit a save").

model(state, names)          -> what the editor page shows: the values of one save, with display names
apply(state, changes, names) -> a changed copy of the save and a list of the changes in plain words

The editor never writes to the phone. save_gui.py stores the result as a new save on this PC; the player puts it on
the phone with the push command, which backs the phone's save up first.

names = the name map from the PC pack (<game folder>/extra/pc/names.json, or --names). It comes with the pack and is
not part of this repository.
Save fields the editor changes (all inside the one player entry of the save):
  levels[].id   = (chapter << 16) | (stage << 8) | difficulty
  levels[].star = (clear count << 3) | objective bits; 15 = won once with all three stars
  inventory genre 1 = character card (detail = girl, particular = card), 19 = costume
  girls[].level = affection level, girls[].vigor = mood (0-100)
  money[] = amounts per currency id; level, exp, proficiency; the progress mode task value
When the game loads a save it only adds and repairs; fightPower is raised to the best team total.
Bad Hedgehog Studio, MIT licence.
"""
from __future__ import annotations
import copy, re, time

DIFFICULTY = {1: 'Normal', 2: 'Hard', 3: 'Challenge'}  # lang mission texts: "on Normal / Hard / Challenge Difficulty"
SKILL_SLOTS = ['Tactical', 'Passive 1', 'Passive 2', 'Resistance']  # slot order of a card
MAIN_MONEY = [1, 2, 3, 7, 95, 10, 16, 11, 5, 6, 61]  # the resources the player sees on the main screens, in that order
HIDDEN_MONEY = {4, 8, 9, 13, 17, 18, 22, 78}  # paid copies, cafe stats and ids with no own name: not edited here
CLEAR = 15  # won once, all three stars
# Progress modes (game server): the save's player picks one once in the game; only this editor
# changes it. '' = not picked (the game shows the picker at the next start).
PROGRESS_MODES = {'': 'Not picked', 'f2p': 'Free to play', 'monthly': 'Monthly budget', 'whale': 'Whale'}
PROGRESS_TASK_KEY = str((42 << 16) | 900)  # task 42/900: the mode code the client reads
PROGRESS_CODES = {'': 0, 'f2p': 1, 'monthly': 2, 'whale': 3}


def game_day(now):
    """The server's game day: it starts at 04:00 UTC+8."""
    return time.strftime('%Y-%m-%d', time.gmtime(now + 4 * 3600))


class EditError(Exception):
    pass


def player_of(state):
    players = state.get('players') or {}
    if not players:
        raise EditError('this save has no player yet: start the game once, then back the save up')
    return next(iter(players.values()))


def card_key(i):
    return '%d-%d-%d-%d' % (i.get('genre', 0), i.get('detail', 0), i.get('particular', 0), i.get('templateLevel', 0))


def chapter_title(name):
    # "Chapter 4 Part II - Fortress Attack [difficulty 3: Challenge]" -> "Fortress Attack"; part -> "4A"/"4B" like the
    # game's mission texts ("Clear Chapter 11B on Hard Difficulty").
    name = re.sub(r'\s*\[[^\]]*\]', '', name or '').strip()
    return name.split(' - ', 1)[1].strip() if ' - ' in name else name


def chapter_label(c):
    if c['chapter'] == 100:
        return 'Fantasy Oath'
    return 'Chapter %d%s' % (c['chapter'], {1: 'A', 2: 'B'}.get(c.get('part'), ''))


def stage_title(info):
    name = (info or {}).get('name') or ''
    return re.sub(r'^\d+-\d+\s+', '', name)


def level_cap(template, brk):
    caps = (template or {}).get('maxLevelByBreak') or [40, 50, 60, 70]
    return caps[max(0, min(brk, len(caps) - 1))]


def suit_task_id(girl_id, model_id):
    """taskValues key that marks an outfit as owned (outfit mark in the task values;
    see the model offset). The game turns an outfit item into this mark on load."""
    if model_id < 2000:
        offset = model_id
    elif 8001 <= model_id <= 8003:
        offset = model_id - 6200
    elif model_id >= 3000 and model_id % 100 <= 29:
        offset = model_id % 100 + model_id // 1000 * 30 + 1500
    else:
        raise EditError('outfit model %s has no wardrobe slot' % model_id)
    group, girl = 4, girl_id
    if 201 <= girl_id <= 204:
        group, girl = 91, girl_id - 200
    return (group << 16) | ((girl - 1) * 2000 + offset)


def outfit_owned(p, c):
    try:
        return (p.get('taskValues') or {}).get(str(suit_task_id(c['girlId'], c['modelId'])), 0) > 0
    except EditError:
        return False


def story_order(names):
    """Normal-difficulty stage ids in play order (chapter, stage)."""
    info = names['stages']['stageInfo']
    ids = [int(k) for k, v in info.items() if v['difficulty'] == 1 and v['chapter'] < 100 and v['index'] > 0]
    return sorted(ids, key=lambda i: (i >> 16, (i >> 8) & 255))


# ---------------------------------------------------------------- read
def model(state, names):
    p = player_of(state)
    lv = names['playerLevel']
    gnames = names['girls']['names']
    girl_name = lambda g: (gnames.get(str(g)) or {}).get('name') or 'Girl %s' % g
    level = int(p.get('level') or 1)

    money_rows = {int(m['id']): int(m.get('count') or 0) for m in p.get('money') or [] if isinstance(m, dict)}
    money = []
    for mid, info in names['money'].items():
        mid = int(mid)
        if mid in HIDDEN_MONEY or info['name'].startswith('[no English'):
            continue
        if mid not in money_rows and mid not in MAIN_MONEY:
            continue  # event currencies the save never had: offered under "Add"
        money.append({'id': mid, 'name': info['name'], 'use': info['use'], 'count': money_rows.get(mid, 0),
                      'max': info['max'], 'main': mid in MAIN_MONEY})
    order = {m: n for n, m in enumerate(MAIN_MONEY)}
    money.sort(key=lambda m: (not m['main'], order.get(m['id'], 0), m['name']))
    shown = {m['id'] for m in money}
    addable = sorted(({'id': int(k), 'name': v['name'], 'use': v['use'], 'max': v['max']}
                      for k, v in names['money'].items()
                      if int(k) not in shown and int(k) not in HIDDEN_MONEY and v['name'] != 'Event Token'
                      and not v['name'].startswith('[no English')), key=lambda m: m['name'])

    link = set(names['girls']['linkGirlIds'])
    girls = [{'id': g['girlId'], 'name': girl_name(g['girlId']), 'level': g.get('level', 1),
              'max': names['girls']['linkGirlMaxLevel'] if g['girlId'] in link else names['girls']['maxLevel'],
              'mood': g.get('vigor', 100), 'guest': g['girlId'] in link}
             for g in p.get('girls') or [] if isinstance(g, dict)]
    girls.sort(key=lambda g: (g['guest'], g['id']))

    templates = names['cards']['templates']
    cards = []
    for i in p.get('inventory') or []:
        if not isinstance(i, dict) or i.get('genre') != 1:
            continue
        t = templates.get(card_key(i))
        brk = int(i.get('breakLevel') or 0)
        skills = list(i.get('cardSkillLevels') or [1, 1, 1, 1])
        cards.append({'guid': i['guid'], 'girlId': i.get('detail'), 'girl': girl_name(i.get('detail')),
                      'name': t['name'] if t else 'Unknown card',
                      'rarity': (t or {}).get('rarity', 0), 'level': int(i.get('enhanceLevel') or 1), 'brk': brk,
                      'caps': (t or {}).get('maxLevelByBreak') or [40, 50, 60, 70], 'skills': skills})
    cards.sort(key=lambda c: (c['girlId'], -c['rarity'], c['name']))
    owned_keys = {card_key(i) for i in p.get('inventory') or [] if isinstance(i, dict)}
    catalog = {}
    for k, t in templates.items():
        if k in owned_keys or t['girlId'] not in {int(g) for g in gnames}:
            continue
        catalog.setdefault(str(t['girlId']), []).append({'key': k, 'name': t['name'], 'rarity': t['rarity']})
    for v in catalog.values():
        v.sort(key=lambda c: (-c['rarity'], c['name']))

    cleared = {int(l['id']): int(l.get('star') or 0) for l in p.get('levels') or [] if isinstance(l, dict)}
    info = names['stages']['stageInfo']
    chapters = []
    for c in names['stages']['chapters']:
        if c['difficulty'] not in DIFFICULTY:
            continue
        stages = [{'id': s, 'name': stage_title(info.get(str(s))),
                   'code': '%d-%d' % (s >> 16, (s >> 8) & 255),
                   'cleared': (cleared.get(s, 0) >> 3) > 0, 'stars': bin(cleared.get(s, 0) & 7).count('1')}
                  for s in c['stages'] if (s >> 8) & 255 > 0]
        if stages:
            chapters.append({'key': c['id'], 'label': chapter_label(c), 'title': chapter_title(c['name']),
                             'difficulty': c['difficulty'], 'stages': stages})

    unlocks = []
    seen = set()
    for u in names['unlocks']:
        if not u.get('name') or u['name'] in seen or str(u['levelId']) not in info:
            continue
        seen.add(u['name'])
        unlocks.append({'name': re.sub(r'\s*\([^)]*\)', '', u['name']).strip(), 'stage': u['levelId'],
                        'where': '%s %d-%d' % (DIFFICULTY.get(u['difficulty'], ''), u['clearChapter'], u['clearStage'])})

    in_bag = {card_key(i) for i in p.get('inventory') or [] if isinstance(i, dict) and i.get('genre') == 19}
    # "Harvest Moon·Aniya", "Nurse - Aniya" -> "Harvest Moon", "Nurse": the page groups outfits by girl.
    short = lambda n, girl: re.sub(r'\s*(·|-)\s*%s\s*$' % re.escape(girl), '', n).strip() or n
    costumes = sorted(({'key': k, 'name': short(v['name'], v['girl']), 'girl': v['girl'],
                        'owned': k in in_bag or outfit_owned(p, v)}
                       for k, v in names['costumes'].items()), key=lambda c: (c['girl'], c['name']))

    return {
        'player': {'name': p.get('name'), 'level': level, 'maxLevel': lv['maxLevel'], 'exp': int(p.get('exp') or 0),
                   'expTable': lv['expToNext'], 'proficiency': int(p.get('fightPower') or 0),
                   'progressMode': (p.get('progress') or {}).get('mode') or '',
                   'progressSince': (p.get('progress') or {}).get('since') or '',
                   'progressModes': [{'id': k, 'label': v} for k, v in PROGRESS_MODES.items()]},
        'money': money, 'moneyAddable': addable,
        'girls': girls, 'allGirls': [{'id': int(k), 'name': v['name']} for k, v in gnames.items()],
        'cards': cards, 'cardCatalog': catalog, 'skillSlots': SKILL_SLOTS, 'cardMaxSkill': names['cards']['cardSkillMaxLevel'],
        'story': {'difficulties': [{'id': k, 'label': v} for k, v in DIFFICULTY.items()], 'chapters': chapters,
                  'order': story_order(names)},
        'unlocks': unlocks, 'costumes': costumes,
    }


# ---------------------------------------------------------------- write
def as_int(v, lo, hi, what):
    if isinstance(v, bool):
        raise EditError('%s: %r is not a whole number' % (what, v))
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise EditError('%s: %r is not a whole number' % (what, v))
    if not lo <= n <= hi:
        raise EditError('%s: %s is outside %s to %s' % (what, n, lo, hi))
    return n


def apply(state, changes, names):
    """Return (new state, list of plain-word change lines). Raises EditError on a value the game cannot take."""
    state = copy.deepcopy(state)
    p = player_of(state)
    log = []
    gnames = names['girls']['names']
    girl_name = lambda g: (gnames.get(str(g)) or {}).get('name') or 'Girl %s' % g
    now = int(time.time())

    pl = changes.get('player') or {}
    lvn = names['playerLevel']
    if 'level' in pl:
        n = as_int(pl['level'], 1, lvn['maxLevel'], 'Manager Lv.')
        if n != p.get('level'):
            log.append('Manager Lv. %s -> %s' % (p.get('level'), n))
            p['level'] = n
    if 'exp' in pl or 'level' in pl:
        need = int(lvn['expToNext'].get(str(p['level']), 0) or 0)
        n = as_int(pl.get('exp', p.get('exp', 0)), 0, 10 ** 9, 'EXP')
        n = 0 if need <= 0 else min(n, need - 1)
        if n != p.get('exp'):
            log.append('EXP %s -> %s' % (p.get('exp'), n))
            p['exp'] = n
    if 'proficiency' in pl:
        n = as_int(pl['proficiency'], 0, 10 ** 8, 'Proficiency')
        if n != p.get('fightPower'):
            log.append('Proficiency %s -> %s' % (p.get('fightPower'), n))
            p['fightPower'] = n

    if 'progressMode' in pl:
        mode = pl['progressMode'] or ''
        if mode not in PROGRESS_MODES:
            raise EditError('Experience: %r is not a mode' % mode)
        old = (p.get('progress') or {}).get('mode') or ''
        if mode != old:
            log.append('Experience %s -> %s' % (PROGRESS_MODES.get(old, old), PROGRESS_MODES[mode]))
            if mode:
                # A new pick day: in Monthly budget the first \u00a51000 comes at the next login, then every month.
                p['progress'] = {'mode': mode, 'since': game_day(now)}
            else:
                p.pop('progress', None)
            p.setdefault('taskValues', {})[PROGRESS_TASK_KEY] = PROGRESS_CODES[mode]

    rows = {int(m['id']): m for m in p.setdefault('money', []) if isinstance(m, dict)}
    for mid, count in (changes.get('money') or {}).items():
        mid = int(mid)
        info = names['money'].get(str(mid))
        if not info or mid in HIDDEN_MONEY:
            raise EditError('unknown resource %s' % mid)
        n = as_int(count, 0, info['max'], info['name'])
        old = int(rows[mid]['count']) if mid in rows else 0
        if n == old:
            continue
        if mid in rows:
            rows[mid]['count'] = n
        else:
            p['money'].append({'id': mid, 'count': n})
        log.append('%s %s -> %s' % (info['name'], format(old, ','), format(n, ',')))

    link = set(names['girls']['linkGirlIds'])
    girls = {g['girlId']: g for g in p.setdefault('girls', []) if isinstance(g, dict)}
    for gid, v in (changes.get('girls') or {}).items():
        g = girls.get(int(gid))
        if not g:
            raise EditError('the save has no girl %s' % gid)
        top = names['girls']['linkGirlMaxLevel'] if g['girlId'] in link else names['girls']['maxLevel']
        if 'level' in v:
            n = as_int(v['level'], 1, top, girl_name(g['girlId']) + ' Affection Lv.')
            if n != g.get('level'):
                log.append('%s: Affection Lv. %s -> %s' % (girl_name(g['girlId']), g.get('level'), n))
                g['level'], g['exp'] = n, 0
        if 'mood' in v:
            n = as_int(v['mood'], 0, names['girls']['maxMood'], girl_name(g['girlId']) + ' Mood')
            if n != g.get('vigor'):
                log.append('%s: Mood %s -> %s' % (girl_name(g['girlId']), g.get('vigor'), n))
                g['vigor'] = n

    templates = names['cards']['templates']
    inv = p.setdefault('inventory', [])
    by_guid = {i.get('guid'): i for i in inv if isinstance(i, dict)}
    top_skill = names['cards']['cardSkillMaxLevel']
    for guid, v in (changes.get('cards') or {}).items():
        i = by_guid.get(int(guid))
        if not i or i.get('genre') != 1:
            raise EditError('the save has no card %s' % guid)
        t = templates.get(card_key(i))
        label = '%s (%s)' % ((t or {}).get('name', 'card'), girl_name(i.get('detail')))
        brk = as_int(v.get('brk', i.get('breakLevel', 0)), 0, names['cards']['maxBreakLevel'], label + ' L.Break')
        lvl = as_int(v.get('level', i.get('enhanceLevel', 1)), 1, level_cap(t, brk), label + ' Lv.')
        if brk != i.get('breakLevel'):
            log.append('%s: L.Break %s -> %s' % (label, i.get('breakLevel'), brk))
            i['breakLevel'] = brk
        if lvl != i.get('enhanceLevel'):
            log.append('%s: Lv. %s -> %s' % (label, i.get('enhanceLevel'), lvl))
            i['enhanceLevel'], i['enhanceExp'] = lvl, 0
        if 'skills' in v:
            old = list(i.get('cardSkillLevels') or [1, 1, 1, 1])
            if not isinstance(v['skills'], list) or len(v['skills']) != len(SKILL_SLOTS):
                raise EditError('%s: skills need exactly %d values' % (label, len(SKILL_SLOTS)))
            new = [as_int(s, 1, top_skill, label + ' skill Lv.') for s in v['skills']]
            if new != old:
                log.append('%s: skills %s -> %s' % (label, '/'.join(map(str, old)), '/'.join(map(str, new))))
                i['cardSkillLevels'] = new

    used = [i.get('guid') for i in inv if isinstance(i, dict) and isinstance(i.get('guid'), int)]
    next_guid = max(int(p.get('nextItemGuid') or 1), max(used, default=0) + 1)
    owned = {card_key(i) for i in inv if isinstance(i, dict) and i.get('genre') == 1}

    def new_row(key, **extra):
        nonlocal next_guid
        g, d, pa, tl = (int(x) for x in key.split('-'))
        row = {'guid': next_guid, 'genre': g, 'detail': d, 'particular': pa, 'templateLevel': tl,
               'count': 1, 'createTime': now, 'enhanceLevel': 0, 'enhanceExp': 0, 'breakLevel': 0, 'lockOn': 0}
        row.update(extra)
        next_guid = row['guid'] + 1
        p['nextItemGuid'] = next_guid
        inv.append(row)
        return row

    for key in changes.get('addCards') or []:
        t = templates.get(key)
        if not t:
            raise EditError('unknown card %s' % key)
        if key in owned:
            raise EditError('card %s is already in the save or listed twice' % key)
        owned.add(key)
        new_row(key, enhanceLevel=1, cardSkillLevels=[1, 1, 1, 1])
        log.append('New card: %s (%s)' % (t['name'], t['girl']))
        if t['girlId'] not in girls:
            # The server adds a girl only when a card arrives by mail or reward;
            # a card put in by hand needs her row too. Same values as the server's new girl.
            g = {'girlId': t['girlId'], 'level': 1, 'exp': 0, 'modelId': int(key.split('-')[2]), 'moodValue': 100,
                 'vigor': 100, 'flag': 1}
            p['girls'].append(g)
            girls[t['girlId']] = g
            log.append('New girl: %s' % t['girl'])

    for key in changes.get('addCostumes') or []:
        c = names['costumes'].get(key)
        if not c:
            raise EditError('unknown costume %s' % key)
        if outfit_owned(p, c):
            continue
        # Same mark the server sets when an outfit item arrives: 1 = owned, shown as new.
        p.setdefault('taskValues', {})[str(suit_task_id(c['girlId'], c['modelId']))] = 1
        log.append('New outfit: %s' % c['name'])

    info = names['stages']['stageInfo']
    levels = p.setdefault('levels', [])
    rows = {int(l['id']): l for l in levels if isinstance(l, dict)}
    won = lost = 0
    for sid, on in (changes.get('clears') or {}).items():
        sid = int(sid)
        if str(sid) not in info:
            raise EditError('unknown stage %s' % sid)
        row = rows.get(sid)
        if on:
            if row and int(row.get('star') or 0) >> 3 > 0 and int(row['star']) & 7 == 7:
                continue
            count = max(1, int((row or {}).get('star') or 0) >> 3)
            if row:
                row['star'] = (count << 3) | 7
            else:
                row = {'id': sid, 'star': CLEAR}
                levels.append(row)
                rows[sid] = row
            won += 1
        elif row:
            levels.remove(row)
            del rows[sid]
            lost += 1
    if won:
        log.append('Story: %d stage%s cleared with 3 stars' % (won, '' if won == 1 else 's'))
    if lost:
        log.append('Story: %d stage%s set back to not cleared' % (lost, '' if lost == 1 else 's'))
    return state, log
