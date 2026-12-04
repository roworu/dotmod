from pathlib import Path

MARK = Path.home() / ".cache" / "hooked" / "marker"


def install() -> None:
    MARK.parent.mkdir(parents=True, exist_ok=True)
    MARK.write_text("on\n")


def uninstall() -> None:
    MARK.unlink(missing_ok=True)
    for d in MARK.parents[:2]:
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
