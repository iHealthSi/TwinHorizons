"""Tests of th_pack.plan_packs: files that changed once go into small packs of their own, so the next update is small.
Run: py -3.10 -I tools/test_plan_packs.py (no Java, no keys)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import th_pack  # noqa: E402

MB = 1024 * 1024


def rows_of(n, size, changed=(), tag='v1'):
    return [{'path': f'f{i:04d}', 'size': size, 'sha256': (tag if f'f{i:04d}' in changed else 'base') + f'{i}'}
            for i in range(n)]


def as_index(kept, groups, hot, rel):
    packs = list(kept) + [{'id': f'{rel}-{i}', 'files': {r['path']: r['sha256'] for r in g}} for i, g in enumerate(groups)]
    return {'packs': packs, 'hotFiles': sorted(hot)}


def sent(groups):
    return sum(r['size'] + 1024 for g in groups for r in g)


def main():
    checks = []
    # first release: no previous, big packs, nothing hot
    rows = rows_of(400, 2 * MB)
    kept, groups, hot = th_pack.plan_packs(rows, None)
    checks.append((not kept and not hot and all(sent([g]) <= th_pack.PACK_TARGET for g in groups), 'first release: big packs, no hot files'))
    idx = as_index(kept, groups, hot, 'r1')
    # second: one file changes -> its pack is cut again once, the file goes into a hot pack of its own
    rows = rows_of(400, 2 * MB, changed={'f0007'}, tag='v2')
    kept, groups, hot = th_pack.plan_packs(rows, idx)
    hot_groups = [g for g in groups if any(r['path'] in hot for r in g)]
    checks.append((hot == {'f0007'} and len(hot_groups) == 1 and len(hot_groups[0]) == 1, f'second: f0007 hot and alone in its pack ({hot})'))
    checks.append((all(sent([g]) <= th_pack.RECUT_TARGET for g in groups), 'second: packs cut again are at most RECUT_TARGET'))
    idx = as_index(kept, groups, hot, 'r2')
    # third: the same file changes again -> only its tiny pack is new
    rows = rows_of(400, 2 * MB, changed={'f0007'}, tag='v3')
    kept, groups, hot = th_pack.plan_packs(rows, idx)
    checks.append((len(groups) == 1 and sent(groups) < 3 * MB, f'third: only the hot pack is new ({sent(groups)} bytes)'))
    # every file is in exactly one pack
    idx = as_index(kept, groups, hot, 'r3')
    paths = [p for pk in idx['packs'] for p in pk['files']]
    checks.append((sorted(paths) == sorted(r['path'] for r in rows), 'every file in exactly one pack'))
    # a removed hot file drops out of hotFiles
    rows = [r for r in rows if r['path'] != 'f0007']
    _, _, hot = th_pack.plan_packs(rows, idx)
    checks.append((not hot, 'a removed file is no longer hot'))
    bad = 0
    for ok, name in checks:
        print('PASS' if ok else 'FAIL', name)
        bad += not ok
    print(f'{len(checks) - bad}/{len(checks)} passed')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
