"""Terminal output: colors, ~ paths, headings and marked lines."""

lazy import os
lazy import sys
lazy from pathlib import Path

CODES = {"red": "31", "green": "32", "yellow": "33", "blue": "34", "cyan": "36", "dim": "2", "bold": "1"}


def paint(text: str, color: str) -> str:
    """ANSI color on a tty (not with NO_COLOR or on a dumb terminal)."""
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb" or not sys.stdout.isatty():
        return text
    return f"\033[{CODES[color]}m{text}\033[0m"


def tilde(path: Path | str) -> str:
    """Path with $HOME shown as ~."""
    home, path = str(Path.home()), str(path)
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def head(title: str, extra: str = "") -> None:
    """A section title: `Files  3 changes`."""
    print(paint(title, "bold") + (f"  {paint(extra, 'dim')}" if extra else ""), flush=True)


def row(mark: str, text: str, color: str, note: str = "", indent: int = 2) -> None:
    """One marked line, the mark colored, an optional dim note after the text."""
    print(" " * indent + paint(mark, color) + " " + text + (f"  {paint(note, 'dim')}" if note else ""),
          flush=True)


def ok(msg: str) -> None:
    row("✓", msg, "green", indent=0)


def warn(msg: str) -> None:
    row("!", msg, "yellow", indent=0)


def fail(msg: str) -> None:
    row("✗", msg, "red", indent=0)


def info(msg: str) -> None:
    row("›", msg, "cyan", indent=0)
