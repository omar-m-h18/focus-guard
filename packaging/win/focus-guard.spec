# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Focus Guard (Windows --onedir multi-EXE bundle).

Builds both ``focus-guard-gui.exe`` (windowed) and ``focus-guard.exe`` (console)
into ``dist/focus-guard/`` sharing a single ``_internal/`` directory.
"""

import os
from PyInstaller.utils.hooks import collect_all

REPO_ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
ASSETS_DIR = os.path.join(REPO_ROOT, "assets")
SVG_ICON = os.path.join(ASSETS_DIR, "focus-guard.svg")
ICONS_DIR = os.path.join(ASSETS_DIR, "icons")
ICO_ICON = os.path.join(ASSETS_DIR, "focus-guard.ico")
ICON_PATH = ICO_ICON if os.path.isfile(ICO_ICON) else None

os.makedirs(workpath, exist_ok=True)
GUI_ENTRY = os.path.join(workpath, "_entry_gui.py")
CLI_ENTRY = os.path.join(workpath, "_entry_cli.py")

with open(GUI_ENTRY, "w", encoding="utf-8") as fh:
    fh.write(
        "import sys\n"
        "from focus_guard.gui_win import main\n\n"
        'if __name__ == "__main__":\n'
        "    sys.exit(main())\n"
    )

with open(CLI_ENTRY, "w", encoding="utf-8") as fh:
    fh.write(
        "import sys\n"
        "from focus_guard.cli import main\n\n"
        'if __name__ == "__main__":\n'
        "    sys.exit(main())\n"
    )

win_datas = [(SVG_ICON, "assets")]
if os.path.isdir(ICONS_DIR):
    win_datas.append((ICONS_DIR, os.path.join("assets", "icons")))
if os.path.isfile(ICO_ICON):
    win_datas.append((ICO_ICON, "assets"))
win_binaries = []
win_hiddenimports = ["windows_toasts", "PySide6.QtSvg"]

for _pkg in ("windows_toasts", "winrt"):
    try:
        _d, _b, _h = collect_all(_pkg)
        win_datas += _d
        win_binaries += _b
        win_hiddenimports += _h
    except Exception:
        pass

gui_a = Analysis(
    [GUI_ENTRY],
    pathex=[REPO_ROOT],
    binaries=win_binaries,
    datas=win_datas,
    hiddenimports=win_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["gi", "focus_guard.gui"],
    noarchive=False,
)

cli_a = Analysis(
    [CLI_ENTRY],
    pathex=[REPO_ROOT],
    binaries=win_binaries,
    datas=[],
    hiddenimports=["windows_toasts"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["gi", "focus_guard.gui", "PySide6"],
    noarchive=False,
)

gui_pyz = PYZ(gui_a.pure)
gui_exe = EXE(
    gui_pyz,
    gui_a.scripts,
    [],
    exclude_binaries=True,
    name="focus-guard-gui",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON_PATH,
)

cli_pyz = PYZ(cli_a.pure)
cli_exe = EXE(
    cli_pyz,
    cli_a.scripts,
    [],
    exclude_binaries=True,
    name="focus-guard",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON_PATH,
)

coll = COLLECT(
    gui_exe,
    gui_a.binaries,
    gui_a.datas,
    cli_exe,
    cli_a.binaries,
    cli_a.datas,
    strip=False,
    upx=False,
    name="focus-guard",
)
