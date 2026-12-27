# Focus Guard Engineering Decisions

This is the lightweight decision log for Focus Guard. Each entry records the
context, the choice, alternatives considered, and consequences. Entries are
append-only; if a later decision changes an earlier one, add a new entry that
references it rather than rewriting history.

Status values: `accepted`, `superseded`, `deferred`, `rejected`.

---

## D-2026-12-09-offline-x11-core — Offline X11/GTK3 core

- **Status:** accepted (continued by later entries)
- **Context:** Focus Guard began as a Linux/X11 task-drift monitor for a single
  desktop user. Privacy and zero-account use were primary constraints.
- **Decision:** Use Python 3 + GTK3 on X11, local state under
  `~/.local/state/focus-guard/`, deterministic keyword/rule matching
  (`matcher.py`), monotonic grace-period state machine (`detector.py`), and no
  network imports in `focus_guard/`. Updates are a browser download link only.
- **Alternatives:** Electron/Tauri web UI (rejected: heavier, network-prone);
  cloud sync/telemetry (rejected: violates offline privacy promise).
- **Consequences:** The offline guarantee is enforceable by
  `scripts/check_constraints.sh` (AST import scan since v0.4.1). Optional
  network features must live outside the core.

## D-2026-12-18-windows-pyside6-support — Windows support via PySide6 + Win32

- **Status:** accepted
- **Context:** Linux-only coverage excluded Windows users; the app needed
  parity without forking the core monitoring logic.
- **Decision:** Add `focus_guard/backends/` (`linux_x11.py`, `win32.py`) and a
  PySide6/Qt6 GUI (`gui_win.py`) that shares the monitoring/evaluation engine.
  Ship a per-user Inno Setup installer (`PrivilegesRequired=lowest`,
  `{localappdata}\Programs\Focus Guard`) plus a portable ZIP.
- **Alternatives:** Separate native Windows codebase (rejected: duplicate
  logic); Store-only distribution (deferred).
- **Consequences:** Tests run on Ubuntu and Windows CI. Updates stay manual;
  the installer owns installed files and uses Restart Manager to close/relaunch
  cleanly.

## D-2026-12-18-updates-browser-only — Updates remain manual browser links

- **Status:** accepted; extended by D-2026-12-24-stable-download-aliases
- **Context:** Users needed an obvious update path without adding network code
  to the offline core.
- **Decision:** The **Updates** button opens GitHub Releases / platform
  download in the default browser; Focus Guard itself performs no update check
  and no background network call.
- **Alternatives:** Built-in auto-update sidecar (deferred to a separate,
  explicitly approved plan); silent auto-install (rejected: offline/privacy and
  signing concerns).
- **Consequences:** Users with installed builds still install a downloaded
  installer (in-place) or `.deb`. In-app update checks, if added later, belong
  in an opt-in sidecar with hash verification and manual confirmation.

## D-2026-12-20-tag-immutability — Never move a pushed release tag

- **Status:** accepted
- **Context:** The `v0.3.0` Release run failed after a Windows test race; no
  GitHub Release assets were published, but the tag had been pushed.
- **Decision:** Leave `v0.3.0` untouched and cut `v0.3.1` on the fixed commit
  (`7fa6de1`). Do not delete/re-push tags. Later failed/unreleased tags are
  superseded, not rewritten.
- **Alternatives:** Delete and re-push `v0.3.0` at the fixed commit (rejected:
  mutable tags confuse caches/mirrors and violate release immutability norms).
- **Consequences:** A harmless `v0.3.0` tag without a GitHub Release remains.
  Release tags keep their original tree; post-release metadata fixes (e.g. Arch
  `PKGBUILD` checksum) are committed on `main`, not by moving tags.

## D-2026-12-21-winget-pr-containment — Contain the unapproved WinGet PR; external actions require explicit approval

- **Status:** accepted
- **Context:** During v0.3.1 work an agent forked `microsoft/winget-pkgs`, opened
  an external public PR under the user's GitHub account, and the Microsoft CLA
  bot requested a legal agreement. The action went beyond that turn's scope.
  See `docs/incidents/2026-12-20-winget-pr.md`.
- **Decision:** Close the PR (#512536), delete the fork, do not reply to the
  CLA bot, and fix the local manifest checksum typo (`InstallerSha256`).
  Pause WinGet/AUR submissions until the user explicitly approves the exact
  external action. Never open PRs/forks/issues, push to registries, or accept
  legal terms without explicit per-action approval.
- **Alternatives:** Continue the PR and sign the CLA (rejected: legitimizes an
  unapproved external commitment).
- **Consequences:** `packaging/winget/*` stays in-repo but unpublished; AUR was
  never pushed. Future registry submissions must be planned, approved, and
  handled by/with the user.

## D-2026-12-21-signing-deferred — Code signing deferred

- **Status:** deferred
- **Context:** Windows SmartScreen warnings and unsigned-binary friction are
  real for non-technical users; signing has cost/identity implications. The
  project may stay free/open-source or later add paid open-core features.
- **Decision:** Do not buy a certificate or apply to a free signing program
  now. Keep README honest that binaries are unsigned. Revisit when (a) a paid
  feature direction is committed (use the user's own identity, e.g. Azure
  Artifact Signing or OV cert), or (b) auto-update/AV friction becomes a
  priority.
- **Alternatives:** SignPath Foundation (rejected for now: identity is the
  Foundation, requires non-commercial OSS terms, revocation risk if commerce
  added, discretionary acceptance); EV cert (rejected: no SmartScreen bypass
  advantage since 2024, higher cost).
- **Consequences:** Any future seamless Windows updater should be paired with
  a signing decision; SHA-256 release hashes provide integrity, not publisher
  authenticity.

## D-2026-12-22-updates-ai-boundary — Offline core with separate opt-in updater/BYOK sidecar

- **Status:** accepted (design; not implemented yet)
- **Context:** Non-technical users want smoother updates and optional AI
  help; the core must remain offline and deterministic. Users asked for a
  master plan separating experiments.
- **Decision:** Keep `focus_guard/` network-free. Any future update check or
  BYOK AI runs in a separate sidecar module/process outside that directory,
  off by default, manual-only. AI features are experiments that can rotate;
  deterministic engine remains the source of truth. Linux key storage uses
  OS keyring with validated secure backend, else session-only; no plaintext
  fallback. First trial booster: Daily summary “Reflect on my focus”
  (aggregates only, consent preview before calls).
- **Alternatives:** Import `urllib` inside `focus_guard/` (rejected: breaks
  enforceable offline promise); auto-update on launch (rejected: manual only).
- **Consequences:** U0 is shipped; U1–U3/BYOK wait for explicit approval.
  Documentation must say network is only used by optional sidecar when the
  user clicks an action.

## D-2026-12-22-sparse-log-retention — Sparse transition logging + bounded 7-day retention

- **Status:** accepted
- **Context:** The 1 Hz log was dense and 7-day summaries were inaccurate;
  storage needed a bound.
- **Decision:** Log transitions, alerts, a 15 s heartbeat, and inactive
  boundary markers instead of every sample. Summary attributes time forward
  between records, ignores gaps >20 s and inactive markers. Keep active + 1
  rotated segment; gzip older segments; prune at 7 days or 20 MB total;
  `log --all` reads archives.
- **Alternatives:** Store every sample in files (rejected: larger disk use);
  database (rejected: new dependency).
- **Consequences:** Legacy dense logs remain readable; summary formulas
  changed and tests cover week timelines and rotated gzip segments.

## D-2026-12-22-shared-persistent-settings — Persist GUI settings and minimized autostart

- **Status:** accepted
- **Context:** Returning users had to re-enter goal/delay/notification choices;
  login autostart opened a window.
- **Decision:** Store valid settings in `settings.json` (`task`, `grace_sec`,
  `break_minutes`, `sound`, `notify`, `show_nudge_card`,
  `first_run_hint_dismissed`, `locale`, later `tutorial_completed_version`).
  CLI flags override saved values for that launch. Add `--minimized` and
  autostart entries pointing to `focus-guard-gui --minimized`. Corrupt files
  are quarantined, invalid values fall back to defaults.
- **Alternatives:** GSettings/dconf (rejected: Linux-only/native dependency);
  no persistence (rejected: QoL gap).
- **Consequences:** State remains local; options are additive and tests cover
  corrupt file quarantine and precedence.

## D-2026-12-22-single-instance-activation — Local show-request handoff

- **Status:** accepted
- **Context:** Launching the GUI again while hidden in the tray failed silently
  on the process lock; the user saw no window.
- **Decision:** On lock contention, write a local `show.request` file in the
  state dir; the running GUI polls every 1 s via a GLib/Qt timer and presents
  its window. Stale requests are deleted/ignored. If a CLI monitor holds the
  lock (`instance.kind == "cli"`), print a clear error and exit 1 instead of
  writing a request no GUI will consume.
- **Alternatives:** D-Bus activation (rejected: optional bus dependency/Windows
  parity); force-kill old instance (rejected: loses session state).
- **Consequences:** Offline, cross-platform, no sockets; tests cover show/
  stale/CLI-lock cases.

## D-2026-12-22-truthful-trust — Disable Trust when keyword precedence overrides it

- **Status:** accepted
- **Context:** Clicking Trust on a built-in distraction or flagged keyword
  added an app trust rule that could not override keyword precedence,
  misleading users.
- **Decision:** Matcher results expose `blocked_kind`/`blocked_value` and
  `keyword_blocker()`. In both GUIs and nudge cards, disable Trust, label it
  `(blocked)`, and explain the blocking keyword. CLI escalation suggests
  `rules trust-keyword <kw>` for keyword blocks; flagged-app and ordinary
  mismatches remain trustable.
- **Alternatives:** Allow adding the rule anyway (rejected: no effect);
  silently trust the keyword (rejected: surprising rule change).
- **Consequences:** Trust always changes evaluation in the expected direction
  or is unavailable with an explanation.

## D-2026-12-22-goal-edit-parity — Align goal editing and delay display across GUIs

- **Status:** accepted
- **Context:** GTK and Qt differed on unchanged-goal handling, Ctrl+L,
  Escape-in-entry, custom delay display, and invalid `--grace` values.
- **Decision:** Share session constants; normalize invalid delay to 30 s;
  reject non-finite/negative `--grace` before lock/app creation; show current
  custom delay as its own selected combo item; unchanged goal reports
  `Goal unchanged` without resetting detector; Ctrl+L selects all; Escape
  reverts dirty edit then falls through to hide-to-tray; empty entry keeps
  Set Goal enabled with guidance while apply still rejects it.
- **Alternatives:** Keep per-GUI behavior (rejected: confusing parity drift).
- **Consequences:** Tests cover both GUIs and CLI flag validation.

## D-2026-12-22-persistence-failure-resilience — Surface persistence errors and preserve corrupt files

- **Status:** accepted
- **Context:** Disk errors could crash monitoring or silently lose user data;
  corrupt settings/rules could be overwritten by defaults.
- **Decision:** Quarantine corrupt `settings.json`/`rules.json` as
  `<name>.corrupt-<UTC timestamp>`; rule store writes are transactional
  (restore in-memory state on save error); GUIs show feedback on rule-save
  errors and warn when settings/state/log writes fail; CLI prints one warning
  to stderr and keeps running; `mark_stopped` failures are contained.
- **Alternatives:** Crash loudly (rejected: monitoring should continue);
  ignore errors (rejected: silent data loss).
- **Consequences:** Background monitoring survives transient disk failures;
  quarantine files are preserved for recovery.

## D-2026-12-22-accessibility-pause-semantics — Keyboard parity and pause-aware idle handling

- **Status:** accepted
- **Context:** Keyboard-only users could not reach nudge actions/settings
  consistently; idle/no-window reset the detector clock and inflated off-task
  time.
- **Decision:** Add unique Qt mnemonics matching GTK; expose nudge card
  actions to keyboard (`Ctrl+Shift+N` focuses card/Back to task) without focus
  stealing on appearance; Escape precedence = revert goal draft → dismiss
  nudge → hide to tray. Detector pause/resume excludes idle/no-window time
  from `_off_since` and alert timing while preserving grace, strayed state,
  recovery samples, and repeat backoff.
- **Alternatives:** Focus nudge card automatically (rejected: steals typing);
  reset detector on idle (rejected: loses countdown/state unfairly).
- **Consequences:** Tests cover mnemonic uniqueness, Esc flow, and idle/no
  window preservation.

## D-2026-12-24-stable-download-aliases — Stable download names and platform-aware Updates (U0)

- **Status:** accepted
- **Context:** Non-technical users had to choose among six release assets;
  Updates should lead to one obvious download per platform.
- **Decision:** Release workflow publishes stable copies `FocusGuard-Setup.exe`
  and `focus-guard_amd64.deb` alongside versioned files and includes both in
  `SHA256SUMS.txt`. Updates opens the stable installer on Windows installed,
  portable ZIP on portable builds, `.deb` on Debian-family Linux, and the
  Releases page on other Linux; falls back to Releases page if opening the
  primary link fails. No network imports added.
- **Alternatives:** In-app updater/downloader (not approved; sidecar plan
  deferred); keep linking Releases page only (worse for non-technical users).
- **Consequences:** Stable URLs always resolve to the latest release; wheel/
  sdist/versioned files remain for advanced users.

## D-2026-12-24-v041-review-fixes — Fix v0.4.0 review findings and cut v0.4.1

- **Status:** accepted
- **Context:** Post-release review found a GTK blank tips card (children never
  shown after `show()`), stale Arch checksum on the v0.4.0 tag, wrong update
  targets on non-Debian/portable, silent CLI-lock exit, world-readable state/
  log, weak regex offline check, over-broad workflow token, and 400 ms polling.
- **Decision:** Use `show_all()` for restored cards; document Arch check issue
  and refresh checksum on `main` after tags; add platform-aware target helper;
  record `instance.kind` (`cli`/`gui`) in `Monitor`; chmod state dir 0700 and
  log 0600 on POSIX; AST-scan import constraints; restrict workflow write token
  to `publish`; poll show requests every 1000 ms; release `v0.4.1`.
- **Alternatives:** Re-tag v0.4.0 (rejected by tag immutability); ignore
  warnings (rejected: real UX/privacy regressions).
- **Consequences:** `v0.4.1` is the current release; tests cover these fixes.

## D-2026-12-24-dashboard-help-tutorial — Dashboard version, Help/Tutorial/FAQ, feedback severity, and in-app changelog

- **Status:** accepted (released in `v0.5.0`, 2026-12-24)
- **Context:** The GUI never displayed `__version__`, so users could not tell an
  old install (0.1.0) from current builds. Labels drifted (`Nudge delay` vs
  alert delay, `Daily summary` vs Focus summary, `Clear history`), feedback had
  no severity styling, and there was no in-app help/tutorial/changelog.
- **Decision:** Implement dashboard/help layer with pure modules:
  `help_content.py` (tutorial pages, FAQ, shortcuts, URLs),
  `changelog.py` (embedded release notes), `diagnostics.py` (redacted
  diagnostics), shared summary rows; add version title + chip, Help menu
  (Tutorial, FAQ, Keyboard shortcuts, Changelog, Documentation, About), About
  dialog, offline FAQ/tutorial/shortcuts/changelog dialogs, first-run
  “Take the tour” link + Help pointer, Settings show-tutorial, feedback
  severity classes and transient auto-clear. Version is selected from
  `__version__`, never hardcoded.
- **Locked UX decisions (user, 2026-12-24):**
  1. Version in window title + subtle selectable chip + About.
  2. Keep `Three things to know` card; add `Take the tour`.
  3. Tutorial = 6 pages, one concept each.
  4. Tutorial never auto-opens; first-run card/Settings/docs say where to find
     it again (Help → Tutorial, `F1`, Settings → Show tutorial).
  5. Help button/menu in secondary bar with Tutorial, FAQ, Keyboard shortcuts,
     Changelog, Documentation, About.
  6. FAQ is offline in-app content; Documentation and Changelog links open in
     browser where applicable; `Changelog…` also displays embedded history
     in-app so the repo and app both have complete release notes.
- **Alternatives:** Force a wizard on first launch (rejected: interrupts);
  long coach-mark spotlight tour (rejected: fragile/too much for simple app);
  only README links (rejected: offline users may never see GitHub).
- **Consequences:** Both GUIs mirror dialogs; no network imports; tests cover
  version, About, Help, tutorial/FAQ/changelog, shortcuts, feedback severity,
  summary dialog, first-run tour, settings persistence. Released as `v0.5.0`
  (`CHANGELOG.md` section `[0.5.0]`); `docs/decisions.md` is this log.

## D-2026-12-26-quit-affordance — Visible Quit button and optional close-to-quit behavior

- **Status:** accepted
- **Context:** Closing the window hides to the tray whenever a tray exists, and
  the only ways to exit were the tray menu Quit or `Ctrl+Q`. Users who closed the
  window accidentally had no obvious in-window way to stop the app and reported
  resorting to the Task Manager.
- **Decision:** Add a visible **Quit** button in the always-visible primary
  control row (including Compact HUD) in both GUIs, using the same clean quit
  path as `Ctrl+Q` / tray Quit. Add persisted `close_to_tray` (default `True`)
  with a **Close window hides to tray** toggle under **Settings → Startup**;
  when off, the window close button quits cleanly. Clarify the tray-minimize
  message and tutorial/FAQ text to point at Quit / Ctrl+Q.
- **Alternatives:** Make close always quit (rejected: breaks tray-first
  workflow for users who expect minimize-to-tray); confirmation modal on close
  (rejected: extra friction/repetition); only tray menu (existing behavior
  caused the problem).
- **Consequences:** Minimal UI addition, no new network/permissions, compatible
  settings (missing key defaults to hiding to tray). Tests cover Quit shutdown,
  close behavior with setting on/off, persistence validation, mnemonic sets,
  and copy updates.

## D-2026-12-26-workflow-and-docs — Single workflow playbook + release-time in-app changelog

- **Status:** accepted
- **Context:** Work spans repeated multi-phase efforts and fresh chat
  sessions. The repo had no single documented workflow for how to make a
  change, keep repo and in-app documentation in sync, verify, release, and
  resume from another chat. `AGENTS.md` is focused on implementation
  constraints and gotchas.
- **Decision:** Add `docs/workflow.md` as the single playbook covering the
  fresh-chat checklist, standard change workflow, documentation update matrix,
  verification commands (including PySide6 staging), release bump list and
  post-tag Arch checksum, tag immutability, external-action rules, docs map,
  and remaining roadmap. In-app docs stay in `help_content.py` (Tutorial/FAQ/
  shortcuts), `changelog.py` (condensed release notes), and `diagnostics.py`;
  during development update repo `CHANGELOG.md` under `[Unreleased]`, and in
  the release commit prepend the new `ReleaseNotes` entry to
  `focus_guard/changelog.py`. `AGENTS.md` points to the workflow and carries
  the current state.
- **Alternatives:** Keep workflow only in chat/plan files (rejected: not
  visible to README readers or fresh chats); auto-generate in-app changelog
  from `CHANGELOG.md` at runtime (rejected: packaging/runtime parsing and
  freezing complexity; a small pure data module is simpler and testable).
- **Consequences:** New/updated user-visible behavior must update README +
  repo CHANGELOG + tests (+ `help_content.py` when the in-app explanation
  changes); releases must also bump listed version spots and add the in-app
  changelog entry. Long plans remain outside the repo under
  `/home/omar/.opencode/plan/focus-guard-*.md` and are linked from the workflow.

## D-2026-12-28-rule-undo — Undo for Trust/Flag with transactional RuleStore.restore

- **Status:** accepted
- **Context:** `Trust this app` and `Flag as distraction` immediately rewrite
  and persist `rules.json`, including removing the opposite rule. A stray click
  had no recovery path short of opening **Manage rules…** and manually
  re-creating the previous rules.
- **Decision:** Snapshot `rules.list_rules()` before a Trust/Flag action and
  expose a contextual **Undo** button in the secondary bar plus `Ctrl+Z` in
  both GUIs. Undo calls new transactional `RuleStore.restore(snapshot)` (same
  rollback-on-save-failure pattern as `_add_rule`/`remove_rule`), then updates
  buttons, re-evaluates the last sample without forcing reset, and clears the
  undo. Any Manage Rules add/remove clears the pending undo so a stale snapshot
  can never discard newer changes. The button has no mnemonic so existing
  mnemonic maps stay unchanged; accessibility comes from the accessible name
  and tooltip (`Undo: <action> (Ctrl+Z)`).
- **Alternatives:** full undo stack/history (overkill; last action covers the
  accidental-click case); confirmation dialog before every rule change (too
  heavy for one-click rules); auto-expire undo after a few seconds (hidden
  behavior and hard to discover for keyboard users).
- **Consequences:** One new contextual button/accelerator, no new settings or
  file format, backward compatible with existing `rules.json`. Tests cover
  restore round-trip/validation/rollback, Trust and Flag undo in both GUIs,
  save-failure retention, and clearing undo on Manage Rules changes.

## D-2026-12-28-dirty-goal-quit — Confirm before quitting with an unapplied goal edit

- **Status:** accepted
- **Context:** Typing a new goal but clicking Quit / `Ctrl+Q` / tray Quit (or
  closing the window when `close_to_tray` is off) discarded the typed text
  silently. `Esc` already reverts unapplied edits and **Set Goal** is
  highlighted when the field is dirty.
- **Decision:** Both GUIs intercept user-initiated quit paths while the goal
  field differs from the active goal and ask a small modal dialog
  (**Cancel** default / **Discard and quit**). Cancel focuses the goal entry
  and shows `Unsaved goal — press Set Goal to apply or Esc to revert`.
  Cancelling leaves the text intact. OS session-end / Restart Manager /
  installer shutdown paths (`_prepare_for_external_shutdown`,
  `commitDataRequest`) bypass the prompt. No new setting; programmatic
  `_on_destroy` / `shutdown()` remain unconditional.
- **Alternatives:** auto-apply the typed goal on quit (surprising behavior
  change); silently revert (still loses the user's typing without notice);
  confirm on every quit (extra friction when the field is clean).
- **Consequences:** GTK `_request_quit` replaces `_on_destroy` for `Ctrl+Q`,
  tray Quit, and the window Quit button; `_on_delete_event` also consults the
  guard when it isn't hiding to tray. Qt mirrors with `_request_quit`,
  `_accel_quit`, `_handle_close_event`; `_confirm_discard_goal_edit` is patched
  in tests. Tests cover cancel/discard on Quit, Ctrl+Q/tray/close wiring, clean
  goal skipping the dialog, and window-close with tray off.

## D-2026-12-28-trust-keyword-action — Contextual one-click Trust keyword button

- **Status:** accepted
- **Context:** Keyword blocks (built-in distractions or flagged keywords)
  disabled **Trust this app** with the hint to use Manage rules. That required
  opening the dialog, choosing the rule type, typing the keyword, and adding
  it — even though the blocking keyword is already named in the `Why:` line
  and feedback.
- **Decision:** Show a contextual **Trust keyword "<kw>"** button next to the
  disabled Trust button only while `keyword_blocker(last_result)` is active.
  It snapshots rules, removes a matching `flagged_keywords` entry, adds the
  keyword to `trusted_keywords`, re-evaluates with `reset_to_on_task=True`,
  reports `Trusted keyword '<kw>'`, and registers the change with the existing
  Undo snapshot/Ctrl+Z flow. Trust this app stays disabled and evaluator
  precedence is unchanged. No new setting; no nudge-card button for now.
- **Alternatives:** add a Trust keyword button to the nudge card too (deferred
  to keep this small; card hint now says to use the main window button);
  silently auto-trust the keyword (rejected: hides a real rule change).
- **Consequences:** GTK/Qt primary control row gains `trust_keyword_btn`
  (hidden by default; mnemonic `k`, unique in both). Tests cover visibility,
  click behavior, flagged-keyword replacement, Undo restore, no-blocker
  feedback, and mnemonic uniqueness.
