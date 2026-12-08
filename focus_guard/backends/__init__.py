"""Platform backend selector for Focus Guard."""

import sys

if sys.platform == "win32":
    from . import win32 as backend
else:
    from . import linux_x11 as backend

__all__ = ["backend"]
