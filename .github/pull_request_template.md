<!--
Two readers.
- A person reads everything above the horizontal rule: short, to the point, and it proves what changed.
- The next reviewer (human or AI) reads the agent review record below it: exact, checkable detail.

Delete sections that do not apply. Do not claim a check you did not run — write "not tested".
-->

## What changed

**Before:** …
**After:** …

<!-- One Before/After pair per visible change. Link the issue (Fixes #123) and name a PR this stacks on, if any. -->

## How to see it

1. …
   **Expected:** …

<!-- UI change: add a screenshot or short clip. Tools/data change: exact steps and what to look for. -->

## Proof

- **Played:** …
- **Ran:** …
- **Not checked:** …

---

<details>
<summary><strong>Agent review record</strong> — exact evidence and checks</summary>

<!-- For the next reviewer: verify or refute each claim from its evidence. A claim without evidence is [UNVERIFIED]. Mark what is deduced rather than seen [INFER]. -->

### Claims and evidence

| Claim | Evidence (file:line, symbol, test, command output, recording) |
| --- | --- |
|  |  |

### What changed and why this way

<!-- Key files and symbols; cause of the bug; approach chosen; alternatives rejected. -->

### Verify or refute

```powershell
# exact commands or test names, state/fixture, expected result
```

### Coverage and regressions

<!-- What you checked around the change: both stories (NEXT HORIZON and FIRST HORIZON), Windows and Android, saves, mods, first run and update — whichever apply. -->

### Limits and merge order

<!-- What is not verified; skipped checks; unrelated failures; overlapping PRs or dependencies. -->

</details>

## Author checklist

- [ ] Only our own code and text are included — no game data, game assets, saves or keys.
- [ ] No personal paths, names or other private information.
- [ ] I ran the relevant checks from CONTRIBUTING.md.
- [ ] The documentation is updated if behaviour changed.
- [ ] CHANGELOG.md is updated if players will see the change.
- [ ] Every claim is backed by evidence below, or marked `[INFER]` / `[UNVERIFIED]`.
