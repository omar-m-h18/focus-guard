# Focus Guard — Development, Documentation & Release Workflow

Last updated: **2026-12-28** · Current release: **v0.5.2**

This is the single playbook for how Focus Guard changes are planned, built,
verified, documented, released, and resumed in a fresh chat/session. It
complements:

- `AGENTS.md` — hard constraints, commands, module map, testing gotchas
  (authoritative for implementation details)
- `README.md` — user-facing install, features, CLI, shortcuts (also the target
  of the in-app **Help → Documentation** link)
- `CHANGELOG.md` — release history (source for the in-app Changelog dialog)
- `docs/decisions.md` — why decisions were made (append-only ADR log)

---

## 1. Start here in a fresh chat

**Repo:** `/home/omar/programming/focus-guard` (branch `main`, remote
`github.com/omar-m-h18/focus-guard`). `gh` is authenticated.

**Read, in order:**

1. `AGENTS.md` — especially **External Actions & Legal Agreements** (hard
   rule), **Stack & Constraints**, and **Module Map**.
2. This file (`docs/workflow.md`).
3. Tail of `docs/decisions.md` (most recent decisions).
4. Top of `CHANGELOG.md` (what is currently `[Unreleased]`, if anything).
5. Planning files outside the repo (persisted for this project):
   - `/home/omar/.opencode/plan/focus-guard-master-plan.md` —
     dashboard/help/tutorial/update-UX master plan and locked decisions
   - `/home/omar/.opencode/plan/focus-guard-dashboard-implementation-plan.md` —
     module-first D0–D4 implementation plan (shipped in v0.5.0; D5 + Quit
     shipped in v0.5.1)
   - `/home/omar/.opencode/plan/focus-guard-u0-updates-byok-plan.md` — update UX
     U0–U4 + BYOK sidecar plan (U0 shipped in v0.4.0; U1–U4/BYOK need explicit
     approval)
   - `/home/omar/.opencode/plan/focus-guard-design-plan.md`,
     `focus-guard-backend-plan.md`, `focus-guard-v0.4.1-implementation-plan.md`
     — earlier work records

**Check the live state:**

```bash
cd /home/omar/programming/focus-guard
git status --short --branch
git log --oneline -8
gh run list --limit 5
```

**Current state (2026-12-28):** `v0.5.2` is the latest release (8 assets,
stable download aliases work, CI green on Linux + Windows). `main` is clean
apart from the post-tag Arch checksum commit (`chore: update Arch package
checksum for vX.Y.Z tarball`). Next planned feature: **B7 + D7 — EN/AR
localization + RTL** (not started; needs its own detailed plan first).

---

## 2. Standard change workflow (one item at a time)

**Priority rule (from the master plan):** keep `main` green → finish in-flight
work → small high-value quick wins → enablers (e.g. i18n before more UI text) →
big bets (update sidecar, BYOK) → deferred/blocked (signing, WinGet/AUR,
Wayland spike). One thing in flight; do not stack new work on failing tests.

### Step 1 — Scope & decide
- Pick **one** plan item. Lock decisions with the user; record design decisions
  as a new entry at the end of `docs/decisions.md` (do not rewrite older
  entries; use status `accepted`, `deferred`, `superseded`, `rejected`).
- External actions need **explicit per-action approval** (see §5).
- If the user asks for implementation while the session is in Plan mode,
  produce/update the plan file first; edit the repo only after Plan mode is
  lifted.

### Step 2 — Implement
- **Pure logic/data modules** (no GTK/Qt/network imports):
  `session.py`, `help_content.py`, `changelog.py`, `diagnostics.py`,
  `settings.py`, `summary.py`, `matcher.py`, `detector.py`, `state.py`.
- **Thin GUI wiring** in both `gui.py` (GTK3) and `gui_win.py` (PySide6/Qt):
  keep parity for labels, tooltips, accessible names/descriptions, tab order,
  mnemonics, and keyboard shortcuts.
- **Hard constraints** (also enforced by `scripts/check_constraints.sh`): no
  `socket` / `urllib` / `http` / `requests` imports anywhere in `focus_guard/`;
  no new runtime dependencies; the core never makes network calls. Links open
  the browser only through `Gtk.show_uri_on_window` / `QDesktopServices.openUrl`
  (or `subprocess` list-form). No shell string interpolation, no sudo/pkexec.
- **Compatibility:** additive `settings.json` keys default to existing
  behavior; never break reading old `settings.json` / `rules.json` /
  `state.json` / `log.jsonl`. Version is always taken from
  `focus_guard.__version__` (never hardcoded in UI text).
- **Strings:** shared labels/messages go in `session.py` or
  `help_content.py` so GTK and Qt cannot drift.

### Step 3 — Update documentation in the SAME commit

| Change | Must update |
|---|---|
| User-visible feature / fix / label | `README.md` (features, labels), `CHANGELOG.md` under `## [Unreleased]`, tests, and `AGENTS.md` gotcha/module map if internals or conventions changed |
| Behavior explained in-app | `focus_guard/help_content.py` (Tutorial pages / FAQ / shortcuts / URLs) and `tests/test_help_content.py` |
| New/renamed setting | `focus_guard/settings.py` (`DEFAULTS`, `_BOOL_KEYS`/`_validate_value`), GUI toggle + feedback, `tests/test_settings.py`, README, AGENTS, CHANGELOG |
| New UI string/control | Shared constant or label in the GUI; both `gui.py` and `gui_win.py`; accessible name/description; mnemonic uniqueness tests; README/CHANGELOG |
| Engineering decision / priority change | Append entry to `docs/decisions.md` |
| Workflow, release process, current state | This file (`docs/workflow.md`) + `AGENTS.md` + plan files in `/home/omar/.opencode/plan/` |
| Architecture/module map | `AGENTS.md` **Module Map** section |

**In-app documentation lives in:**

- `focus_guard/help_content.py` — 6-page Tutorial (`TUTORIAL_PAGES`,
  `TUTORIAL_VERSION`), 10 FAQ Q&As (`FAQ_ITEMS`), shortcuts list
  (`SHORTCUTS`), `HELP_URLS`. Opens from **Help** (+ `F1` for Tutorial) in
  both GUIs. Update it whenever navigation, behavior, or terminology changes.
- `focus_guard/changelog.py` — `CHANGELOG_ENTRIES` rendered by **Help →
  Changelog…** and **About**. **Release-time convention:** during development
  add bullets to repo `CHANGELOG.md` under `[Unreleased]`; in the release
  commit add a condensed `ReleaseNotes("X.Y.Z", "YYYY-MM-DD", (...))` as the
  **first** entry (newest-first order is enforced by `tests/test_help_content.py`).
  Released entries are historical and should not be rewritten.
- `focus_guard/diagnostics.py` — version/platform/UI/data-folder diagnostics
  (redacted; never titles, rules, logs) and autostart helpers.
- `README.md` — the target of **Help → Documentation** (`help_content.DOCS_URL`);
  keep it accurate for end users because it is visible from inside the app.
- Gui About dialog reads `focus_guard.__version__`; no separate copy to edit.

### Step 4 — Verify

```bash
cd /home/omar/programming/focus-guard
python3 -m py_compile focus_guard/*.py focus_guard/backends/*.py tests/*.py
./scripts/check_constraints.sh
DISPLAY="" python3 -m unittest discover -s tests
PYTHONPATH=/tmp/opencode/pyside-target QT_QPA_PLATFORM=offscreen \
  python3 -m unittest tests.test_gui_win
git diff --check
```

- PySide6 is **not** installed in the base environment. Stage it once when
  needed: `mkdir -p /tmp/opencode/pyside-target && pip install --quiet --target
  /tmp/opencode/pyside-target PySide6-Essentials` (the Qt suite then runs with
  the `PYTHONPATH` above; otherwise it skips cleanly).
- Do not wait on Windows CI locally; GitHub Actions runs `test-windows` on
  push.
- Fixtures must isolate state under `tempfile.TemporaryDirectory()` (pass
  `rules_path`, `state_file`, `log_file`, `settings_path`).
- Qt tests: patch `QtWidgets.QDialog.exec` with `new=fake_exec` (plain function
  receiving `self`), not `autospec=True, side_effect=...`.
- Manual desktop checks still matter for focus/mnemonic/toast/tray/autostart
  behavior; note them in the handoff if not run.

### Step 5 — Commit, push, confirm CI green

- Small logical commits; conventional subjects: `feat:`, `fix:`, `docs:`,
  `test:`, `chore:`, `release:`.
- `git push origin main`, then `gh run list --limit 3` and
  `gh run watch <id> --exit-status --interval 5` until both `test` (Linux) and
  `test-windows` are green. Fix and re-run if red.

### Step 6 — Update the user's local install (when asked / after release)

```bash
cd /home/omar/programming/focus-guard
./install.sh                 # copies to ~/.local/share/focus-guard + CLI/GUI launchers
~/.local/bin/focus-guard --version
```

If the old GUI is running, quit/restart it (tray **Quit**, window **Quit**, or
`Ctrl+Q`). A second launch while running only presents the existing window
(`show.request` handoff). The user's desktop session here is X11 display
`:0.0` (XFCE).

---

## 3. Release workflow

Semantic versioning while 0.x: **patch** = fixes/small additions (e.g. 0.5.1),
**minor** = new feature family (e.g. 0.6.0 localization), **major** reserved.
A release is normal repo work after approval of the item; **never move or
re-push a pushed tag** (if a release fails, supersede it with the next patch).

### Pre-flight
- `main` clean and CI green; feature/docs/decision entries already committed.
- Decide version and date.

### Bump these exact spots
1. `focus_guard/__init__.py` — `__version__ = "X.Y.Z"`
2. `pyproject.toml` — `version = "X.Y.Z"`
3. `packaging/win/installer.iss` — `#define MyAppVersion "X.Y.Z"`
4. `site/index.html` — JSON-LD `"softwareVersion": "X.Y.Z"`
5. `packaging/arch/PKGBUILD` — `pkgver=X.Y.Z`; `packaging/arch/.SRCINFO` —
   `pkgver = X.Y.Z` and `source` filename/URL tag `vX.Y.Z`
6. `CHANGELOG.md` — rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD`; merge
   any duplicate subsection headings
7. `focus_guard/changelog.py` — add a condensed `ReleaseNotes("X.Y.Z", "date",
   (...))` as the first entry
8. `README.md` — any "running version (`vX.Y.Z`)" mention
9. `AGENTS.md` — in-app changelog entry list in the Module Map
10. `docs/decisions.md` — update status if a decision is released
11. Tests that assert the current version (`focus-guard X — …`,
    `Focus Guard X — …`, `"vX.Y.Z"`, `"Version X.Y.Z"`, `"Focus Guard X.Y.Z"`)
    and `tests/test_help_content.py` newest-version order

### Verify, commit, tag, publish

```bash
# run the §2 Step 4 verification commands, then:
git add -A && git commit -m "release: vX.Y.Z"
git tag -a vX.Y.Z -m "Focus Guard vX.Y.Z"
git push origin main && git push origin vX.Y.Z

gh run list --limit 3                 # find the Release run id
gh run watch <id> --exit-status --interval 10
gh release view vX.Y.Z --json assets --jq '.assets[].name'
```

The Release workflow (`ci` → `release-linux` / `release-windows` → `publish`)
must publish these **8 assets**:

```
FocusGuard-Setup.exe                 (stable alias of FocusGuard-Setup-X.Y.Z.exe)
FocusGuard-Setup-X.Y.Z.exe
FocusGuard-portable-win64.zip
focus-guard_amd64.deb                (stable alias of focus-guard_X.Y.Z_all.deb)
focus-guard_X.Y.Z_all.deb
focus_guard-X.Y.Z-py3-none-any.whl
focus_guard-X.Y.Z.tar.gz
SHA256SUMS.txt
```

Stable URLs under
`https://github.com/omar-m-h18/focus-guard/releases/latest/download/<name>`
always serve the newest release.

### Post-tag Arch checksum (tags are immutable)

GitHub's post-tag source tarball hash is only known after the tag exists, so
tags keep their original tree and `main` gets the refreshed checksum:

```bash
curl -fsSL https://github.com/omar-m-h18/focus-guard/archive/refs/tags/vX.Y.Z.tar.gz -o /tmp/opencode/fg-vX.Y.Z.tar.gz
sha256sum /tmp/opencode/fg-vX.Y.Z.tar.gz
# update sha256sums in packaging/arch/PKGBUILD and packaging/arch/.SRCINFO
git commit -am "chore: update Arch package checksum for vX.Y.Z tarball"
git push origin main
gh run watch <new CI id> --exit-status --interval 5
```

Documented in README: Arch users should use a `main` clone (or re-copy the
`PKGBUILD` from `main`) with `FOCUS_GUARD_LOCAL=1`, or wait for this commit.

---

## 4. Known constraints, environment & testing

- **Offline core:** `focus_guard/` must stay free of network imports
  (`socket`, `urllib`, `http`, `requests`) — AST scan in
  `scripts/check_constraints.sh`. Future update/AI features go in a separate
  sidecar with explicit approval; docs must stay honest ("offline core;
  optional sidecar is the only place network is used, when the user asks").
- **No new dependencies** in core; Linux GUI relies on system `python3-gi`
  (GTK3, Notify 0.7), Windows GUI on PySide6 + `windows-toasts`.
- **Resource target:** ~60 MB typical memory while monitoring.
- **CI scope:** `.github/workflows/ci.yml` runs `test` (ubuntu-24.04) and
  `test-windows` (windows-latest, `QT_QPA_PLATFORM=offscreen`). Release tags run
  `.github/workflows/release.yml` (base `contents: read`; only `publish` gets
  `contents: write`).
- **Wayland:** unsupported; startup prints X11/Xorg guidance
  (`focus_guard/wayland.py`, `docs/wayland.md`).
- **State dir:** `~/.local/state/focus-guard/` (Linux, `0700`) /
  `%LOCALAPPDATA%\focus-guard\` (Windows): `state.json`, `settings.json`,
  `rules.json`, `log.jsonl` (+ rotated `.1`, `.N.gz`), `focus-guard.lock`,
  `show.request`, `instance.kind`. Logs rotate at 1 MiB, archives gzip, prune
  at 7 days / 20 MB.
- **Detailed test gotchas:** see `AGENTS.md` → `Testing & Gotchas` (fake GTK
  widgets, Qt offscreen dialog patching, settings isolation, mnemonics, nudge
  card focus/`Esc` precedence, persistence quarantine, etc.).

---

## 5. External actions & safety (hard rules — see AGENTS.md)

- **Ask first, per action.** Never create forks, open/comment on/close pull
  requests or issues on other repositories, push to repos other than this
  repo's `origin`, publish to registries (WinGet, AUR, PyPI…), post public
  messages, or change account settings without the user's explicit
  confirmation for that exact action and target.
- **Phase approval is limited.** Approval to do a local task or cut a release
  does not authorize the next phase's external submissions (e.g. B5
  WinGet/AUR). Stop and ask.
- **Never accept legal terms** (CLA, EULA, terms of service) on the user's
  behalf — only the user may reply (`@microsoft-github-policy-service agree`
  etc.).
- **If an unapproved external action happens:** disclose immediately, stop,
  close/revert external artifacts as far as possible, fix local fallout, and
  record it in `docs/incidents/` (see `docs/incidents/2026-12-20-winget-pr.md`).
- **Current external status:** WinGet PR `#512536` is closed and the fork was
  deleted (containment, no CLA signed); AUR was never pushed. `packaging/winget/*`
  and `packaging/arch/*` stay in-repo but are **not** submitted/published;
  WinGet/AUR publication is paused pending explicit user approval + the user's
  own AUR account/SSH key + CLA reply.
- **Code signing (B4):** deferred — no certificate purchased, no signing
  program application. Revisit when licensing/region is decided or seamless
  Windows updates become a priority. README states binaries are unsigned.
- **Privacy:** no telemetry; diagnostics copy redacts titles/rules/logs; never
  commit credentials/keys; tests use temp dirs and never touch the real state
  dir.

---

## 6. Documentation map

| File | Audience | Update when |
|---|---|---|
| `AGENTS.md` | agents/developers | constraints, module map, testing gotchas, workflow pointer, current state |
| `docs/workflow.md` | agents/developers | workflow, release steps, current roadmap, environment notes (this file) |
| `docs/decisions.md` | agents/developers | every new engineering/product decision (append-only) |
| `README.md` | users (and in-app Documentation link) | features, install/update steps, labels, shortcuts, Arch caveat, version mention |
| `CHANGELOG.md` | users/developers | every user-visible change under `[Unreleased]`; release section at bump |
| `focus_guard/help_content.py` | in-app Tutorial/FAQ/shortcuts | behavior/navigation/terminology changes |
| `focus_guard/changelog.py` | in-app Changelog dialog | at each release (first entry = newest) |
| `focus_guard/diagnostics.py` | About → Copy diagnostics / autostart status | platform/autostart/diagnostics behavior changes |
| `site/index.html` | landing page (JSON-LD + FAQ parity tests) | feature/FAQ/install links/pricing decisions |
| `docs/wayland.md` | research record | Wayland spike/decision changes |
| `docs/incidents/` | incident record | any unapproved/damaging external action |

Repo docs outside the repo: `/home/omar/.opencode/plan/focus-guard-*.md` carry
the long plans; keep their status lines current when phases ship.

---

## 7. Remaining roadmap (priority order, as of 2026-12-26)

| Priority | Item | Size | Notes / gate |
|---|---|---|---|
| Next | **B7 + D7 — EN/AR localization + RTL** | L | Not started; write a detailed plan first (i18n catalog, locale detection/persist, wrap GTK/Qt strings incl. help/tutorial/FAQ/changelog, RTL direction, Arabic copy, tests). `locale` setting already exists in `settings.json` (default `"en"`). Target `0.6.0`. |
| Then | **D6 / U1–U4 — update UX** | M total | Gated on explicit go because it adds an opt-in sidecar with network code: U1 manual "Check for updates" (M), U3 Linux install-source guidance (M), U2 Windows one-click verified update (M/L, revisit B4 signing), U4 `focus-guard update` CLI (S). Plan: `focus-guard-u0-updates-byok-plan.md`. |
| Then | **BYOK-1 / BYOK-2 — experimental AI sidecar** | L | Explicit approval; sidecar outside `focus_guard/`; OS keyring (validated secure backend, no plaintext fallback); consent preview; first booster "Reflect on my focus" in Focus summary (aggregates only). Experiments can rotate; deterministic engine stays source of truth; never auto-install silently. |
| Small | **B6 — Wayland decision** | S | `docs/wayland.md` documents the no-go recommendation; confirm no-go (default) or pick one compositor for a bounded spike. |
| Deferred | **B5 — WinGet / AUR publish** | S–M | Paused; needs explicit user approval, fresh WinGet PR + user's own CLA reply, AUR account/SSH key; see §5. |
| Deferred | **B4 — code signing** | decision | Wait for licensing/region decision; becomes useful before seamless Windows auto-update. |
| Backlog | Optional polish | S–M | CLI ergonomics (`--no-sound`/`--no-notify`, exit codes), notification reference cleanup, small-screen minimum-size parity, Qt tray init guard, manual real-desktop checks (X11 focus/shortcuts/toasts/tray/autostart; Windows installer/autostart/toasts; nudge card focus via `Ctrl+Shift+N`). |

Releases so far: `0.1.0` (initial Linux/X11), `0.2.0` (Windows/PySide6),
`0.3.1` (nudge card, icons, accessibility, landing page), `0.4.0` (sparse log +
bounded retention, settings/minimized/autostart, single-instance show, truthful
Trust, persistence resilience, goal/grace parity, keyboard/nudge access,
Wayland guidance, stable download aliases), `0.4.1` (review fixes),
`0.5.0` (dashboard version/Help/About, 6-page Tutorial, offline FAQ, shortcuts,
in-app Changelog, summary dialog, feedback severity, decision log),
`0.5.1` (Settings grouping/autostart status, elapsed timer, log empty state,
visible **Quit** button, `close_to_tray` setting, clearer minimize message),
`0.5.2` (Trust keyword quick action, Undo for Trust/Flag/Trust keyword with
`Ctrl+Z`, unsaved-goal quit guard, workflow playbook documented).
