from pathlib import Path

FONT = Path.home() / ".local" / "share" / "fonts" / "Fake.ttf"


def install() -> None:
    FONT.parent.mkdir(parents=True, exist_ok=True)
    FONT.write_bytes(b"\0fake font")


def uninstall() -> None:
    FONT.unlink(missing_ok=True)
    for d in FONT.parents[:3]:
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
