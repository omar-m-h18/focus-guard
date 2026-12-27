"""Static in-app help content shared by the GTK and Qt GUIs.

Pure data only (no GTK/Qt/network imports) so it can be reused by tests and
future localization.
"""

from dataclasses import dataclass

APP_DISPLAY_NAME = "Focus Guard"
TUTORIAL_VERSION = 1
CHANGELOG_URL = "https://github.com/omar-m-h18/focus-guard/blob/main/CHANGELOG.md"
DOCS_URL = "https://github.com/omar-m-h18/focus-guard#readme"
RELEASES_URL = "https://github.com/omar-m-h18/focus-guard/releases/latest"
ISSUES_URL = "https://github.com/omar-m-h18/focus-guard/issues"
REPO_URL = "https://github.com/omar-m-h18/focus-guard"
LICENSE_URL = "https://github.com/omar-m-h18/focus-guard/blob/main/LICENSE"
DOCS_LABEL = "Documentation"
CHANGELOG_LABEL = "Changelog"
ISSUES_LABEL = "Report an issue"
REPO_LABEL = "GitHub repository"
LICENSE_LABEL = "MIT License"


@dataclass(frozen=True)
class TutorialPage:
    title: str
    body: str
    image: str | None = None


@dataclass(frozen=True)
class FaqItem:
    question: str
    answer: str


@dataclass(frozen=True)
class Shortcut:
    keys: str
    action: str


TUTORIAL_PAGES = (
    TutorialPage(
        "Set your goal",
        "Type what you're working on in the goal box, or pick a Quick start preset. "
        "Focus Guard matches its keywords against the active window and app. "
        "Applying a new goal resets drift detection.",
    ),
    TutorialPage(
        "Read the status card",
        "The hero badge shows READY, ON TASK, GRACE, OFF TASK, PAUSED, or ON BREAK. "
        "The Why: line explains exactly what matched or why a window counts as drift, "
        "with the active window and session totals below it.",
    ),
    TutorialPage(
        "When you drift",
        "After the alert delay (default 30s) off task, Focus Guard notifies you and may show a nudge card. "
        "Use Back to task, Trust this app, or Flag as distraction. "
        "Trust is unavailable when a keyword rule overrides app trust — use Trust keyword (or Manage rules), or change your goal.",
    ),
    TutorialPage(
        "Pause, break, and idle",
        "Pause keeps monitoring paused until you resume. "
        "Break pauses for the chosen duration and resumes automatically. "
        "Idle time or no active window pauses the detector clock instead of resetting it.",
    ),
    TutorialPage(
        "Summary, rules, and log",
        "Daily summary shows Today and Last 7 days. Manage rules lets you remove trusted or flagged apps and keywords. "
        "Recent activity shows the sampled log; Clear activity log clears the displayed entries "
        "without resetting totals or drift detection.",
    ),
    TutorialPage(
        "Tray, quitting, and your data",
        "Closing the window hides Focus Guard in the tray while it keeps monitoring. "
        "Click Quit in the window (or press Ctrl+Q) to stop it completely; turn off "
        "'Close window hides to tray' in Settings if you want the window close button to quit. "
        "Everything is stored locally and nothing is sent over the network. "
        "Find Tutorial, FAQ, Keyboard shortcuts, Documentation, What's new, and About under Help, or press F1 for the tutorial.",
    ),
)

# Keep FAQ answers in sync with actual behavior before editing.
FAQ_ITEMS = (
    FaqItem(
        "Why does Focus Guard say I'm off task?",
        "The active window didn't match your goal keywords and wasn't trusted, or it matched a distraction rule. "
        "Check the Why: line under the status card — it names the exact rule or keyword.",
    ),
    FaqItem(
        "Why is Trust this app disabled?",
        "A built-in distraction keyword or a flagged keyword currently blocks the window. "
        "Keyword rules outrank app trust, so Trust can't override it. Use the Trust keyword button in the main window, remove the rule in Manage rules, or change your goal.",
    ),
    FaqItem(
        "What is the difference between Pause and Break?",
        "Pause keeps monitoring paused until you press Resume. Break pauses for the selected duration and resumes automatically.",
    ),
    FaqItem(
        "Why does closing the window keep Focus Guard running?",
        "Closing hides Focus Guard in the system tray so monitoring continues. Use Quit in the window, the tray menu's Quit, or Ctrl+Q to stop it completely. Turn off 'Close window hides to tray' in Settings to make the window close button quit instead.",
    ),
    FaqItem(
        "Does Focus Guard use the internet?",
        "No. The monitoring core makes no network requests and sends no telemetry. "
        "The Updates button only opens your browser to a download page.",
    ),
    FaqItem(
        "Where is my data stored?",
        "In the Focus Guard state folder on this computer (About shows the exact path). "
        "Clear activity log clears displayed log entries but does not reset totals or drift detection.",
    ),
    FaqItem(
        "Does Focus Guard work on Wayland?",
        "Focus Guard needs an X11/Xorg session for active-window detection. "
        "On Wayland it stops with a message asking you to choose an X11 session.",
    ),
    FaqItem(
        "How do I update Focus Guard?",
        "Click Updates to open the latest download in your browser, or use the Changelog link here. "
        "Installed Windows builds update in place when you run the installer.",
    ),
    FaqItem(
        "How do I change alert timing or turn off sound or the nudge card?",
        "Open Settings. You can change Notifications, Sound, the nudge card, and Alert delay there.",
    ),
    FaqItem(
        "How do I see the tutorial or this FAQ again?",
        "Open the Help menu in the main window, or press F1 for the tutorial. "
        "You can also use Settings → Show tutorial or Help → FAQ.",
    ),
)

SHORTCUTS = (
    Shortcut("Enter", "Apply the entered goal"),
    Shortcut("Esc", "Revert goal edit, dismiss a nudge card, or hide to tray"),
    Shortcut("Ctrl+L", "Focus and select the goal entry"),
    Shortcut("Ctrl+P", "Pause or resume monitoring"),
    Shortcut("Ctrl+B", "Start or end a break"),
    Shortcut("Ctrl+M", "Toggle Compact HUD mode"),
    Shortcut("Ctrl+Shift+N", "Focus the nudge card / Back to task"),
    Shortcut("Ctrl+Z", "Undo the last Trust or Flag rule change"),
    Shortcut("Ctrl+Q", "Quit Focus Guard (asks first if the goal field has unapplied edits)"),
    Shortcut("F1", "Open this tutorial again"),
)

HELP_URLS = {
    "docs": DOCS_URL,
    "changelog": CHANGELOG_URL,
    "releases": RELEASES_URL,
    "issues": ISSUES_URL,
    "repo": REPO_URL,
    "license": LICENSE_URL,
}
