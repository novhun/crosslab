"""The CrossLab logo in the title bar and the taskbar, instead of the feather of Tk and the snake of Python."""
from __future__ import annotations

import base64
import io
import sys

from .logo import PNG

SIZES = (64, 48, 32, 24, 16)


def pictures() -> list[bytes]:
    """One per size: shrunk by the system, the large one becomes a smudge in the title bar."""
    from PIL import Image
    full, out = Image.open(io.BytesIO(base64.b64decode(PNG))).convert("RGBA"), []
    for n in SIZES:
        b = io.BytesIO()
        full.resize((n, n), Image.LANCZOS).save(b, "PNG")
        out.append(base64.b64encode(b.getvalue()))
    return out


def name_program() -> None:
    """Before the first window. Otherwise Windows groups it in the taskbar under Python, with Python's icon."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CrossLab.Agent")
        except Exception:
            pass


def set_icon(root) -> None:
    """A decoration: a window without it is better than no window."""
    try:
        import tkinter as tk
        root._icons = [tk.PhotoImage(master=root, data=p) for p in pictures()]  # Tk forgets pictures nobody holds on to
        root.iconphoto(True, *root._icons)
    except Exception as e:
        print(f"window icon: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
