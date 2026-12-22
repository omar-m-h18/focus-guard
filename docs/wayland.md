# Wayland support spike (2026-12-22)

Status: **research/spike document — no Wayland backend was added.** Startup
detection and guidance shipped with B6; adding a Wayland focus source is a
separate go/no-go decision for the maintainer.

## What shipped now

- `focus_guard/wayland.py` detects Wayland on Linux:
  - `XDG_SESSION_TYPE=wayland` → Wayland;
  - explicit `XDG_SESSION_TYPE=x11` wins even if a stray `WAYLAND_DISPLAY` is
    present;
  - otherwise any non-empty `WAYLAND_DISPLAY` counts as Wayland (including an
    XWayland/XWayland-inside-Wayland session, because native Wayland windows do
    not appear in the X11 window list).
- `focus-guard start` and `focus-guard-gui` fail fast with exit code 1 and:
  > Focus Guard needs an X11/Xorg session. Log out and pick 'Xorg' on the login screen.
- `signals.py` and the X11 backend are unchanged.

## Why Wayland needs different plumbing

The current backend reads the active window id from the X11 root property
`_NET_ACTIVE_WINDOW`, then asks `xprop` for `WM_CLASS`, `WM_NAME`,
`_NET_WM_NAME`, and `_NET_WM_PID`; process metadata comes from `/proc`, idle
time from `libXss`, and URLs from title text. Under Wayland the compositor owns
window state and deliberately does not expose other clients' surfaces or focus
through a portable client API. A Wayland source must be compositor-specific
or require an installed helper (Shell extension / KWin script).

Sources checked on 2026-12-22 (desk research; not live-tested on a Wayland
session):

- Wayland protocol reference for `wlr-foreign-toplevel-management-unstable-v1`
  and its compositor-support table:
  <https://wayland.app/protocols/wlr-foreign-toplevel-management-unstable-v1>
- Protocol XML (toplevel `title`, `app_id`, `state` including `activated`; no
  PID and no `WM_CLASS`):
  <https://github.com/swaywm/wlroots/blob/master/protocol/wlr-foreign-toplevel-management-unstable-v1.xml>
- KDE `plasma-window-management` protocol XML:
  <https://github.com/KDE/plasma-wayland-protocols/blob/master/src/protocols/plasma-window-management.xml>
- GNOME Shell "Focused Window D-Bus" extension:
  <https://extensions.gnome.org/extension/5592/focused-window-dbus/>
- Community KWin/KDE and GNOME Wayland focus spikes (secondary sources, used
  to cross-check primary-protocol claims):
  <https://github.com/jonocodes/deckd/blob/main/docs/spike-kde-wayland-focus.md>,
  <https://discuss.kde.org/t/get-window-state-from-kwin-over-ipc/50702>

## Candidate paths evaluated

| Path | What it exposes | Requirements / constraints | Main risks |
|---|---|---|---|
| **wlroots `zwlr_foreign_toplevel_manager_v1`** (Sway, Hyprland, Wayfire, River, Labwc, niri, etc.) | List of toplevel handles with `app_id`, `title`, and a `state` bitfield where `activated` marks the focused window. No PID, no `WM_CLASS`, no `cwd`. | A Wayland client must connect to the user's `$WAYLAND_DISPLAY`, bind the global manager, and marshal protocol events. Python stdlib has no Wayland client; adding `libwayland-client` bindings (generated protocol code or ctypes) and an event loop is required. `wayland.app`'s support table lists many wlroots-family compositors, but entries for non-wlroots compositors are disputed by source review — verify per compositor (`wayland-info`) before promising support. | No PID/WM_CLASS/`cwd` means rule matching (`RuleStore` trusted/flagged apps) and `self_window` filtering need a new identity model; idle time needs another protocol/client (`ext-idle-notify-v1` or equivalent); CodeQL-level maintenance and testing across compositors; cannot cover GNOME/KDE. |
| **KDE Plasma / KWin** | `org_kde_plasma_window_management` has window list + `pid`, `app_id`, `active` state events, but its own XML says *"desktop environment implementation detail. Regular clients must not use this protocol"* and *"Only one client can bind this interface at a time"* (plasmashell's task manager already holds it). KWin does not reliably implement `wlr-foreign-toplevel` for third-party clients. | Practical route is a user-installed **KWin script** listening to `workspace.windowActivated` and pushing active-window fields to a D-Bus service owned by Focus Guard. KWin D-Bus `org.kde.KWin` `queryWindowInfo()` is interactive (asks the user to click a window), so it is not usable for polling. Script installation/loading differs across Plasma versions and needs explicit user permission. | Separate KDE-only maintenance path; script can break on Plasma upgrades; needs D-Bus service + script packaging; violates the "simple offline no-setup" experience if made mandatory; still only local D-Bus (no network). |
| **GNOME / Mutter** | No public focused-window D-Bus API in GNOME Shell. The common path is the third-party **Focused Window D-Bus** Shell extension, which exposes focused title/class over the session bus (`org.gnome.Shell.Extensions.FocusedWindow.Get`). | User must install and enable a Shell extension matched to their GNOME Shell version (extensions.gnome.org), then Focus Guard polls or subscribes over session D-Bus. Does not exist by default; version matrix and extension review are outside Focus Guard's control. | Hard dependency on a third-party extension; install friction and breakage on GNOME upgrades; duplicate/incompatible focus extensions exist; no guarantee of future availability. |

Other compositor-specific interfaces (COSMIC/Treeland, etc.) are even more
niche and were not evaluated beyond noting they are not a portable solution.

## Engineering impact on Focus Guard

- **Architecture:** `signals.py` currently returns X11-shaped fields
  (`win_id`, `title`, `cls`, `pid`, `proc`, `cwd`, `url`, `idle_ms`) and the
  matcher, self-window skip, rules UI, and URL extraction assume them. A
  Wayland source would need a separate normalized sample shape or an adapter
  that loses fields (e.g. no `pid`/`cwd`/`cls` on wlroots).
- **Dependencies/offline:** all three paths are local (D-Bus/Wayland socket,
  no network), so the privacy promise is unaffected. However all add
  non-stdlib/non-GTK client code or user-installed scripts/extensions, against
  the current minimal Linux runtime (`python3-gi` + `xprop`/`libXss`).
- **Testing:** no Wayland compositor is available in the current Linux test
  harness; real end-to-end verification would need at least a nested/headless
  compositor for one path, with separate coverage for the others.

## Recommendation

**No-go for a Wayland focus backend in the current offline/X11-first scope.**
Keep the new startup detection and plain-language Xorg guidance; it is the
high-value, low-risk result of this spike.

Revisit only if user demand from a specific compositor is concrete. If that
happens, the only plausible first experiment is a **timeboxed, opt-in wlroots
read-only prototype** (Sway/Hyprland) behind an interface matching the
existing `signals.collect()` contract, with an explicit accepted limitation:
no PID/WM_CLASS/cwd on Wayland. KDE and GNOME should remain separate opt-in
add-ons (KWin script / Shell extension) rather than core requirements.

**Decision needed from maintainer:** confirm no-go, or choose one compositor
for a bounded live prototype before any Wayland dependency is added.
