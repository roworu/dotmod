"""Load dotmod.toml and locate the repo and the state dir."""

import os
import re
import socket
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_NAME = "dotmod.toml"


class DotmodError(Exception):
    """A user-facing failure: printed as `!!! message`, exit 1."""


@dataclass
class Config:
    root: Path
    modules: list[str]
    state_dir: Path
    secrets_file: Path | None = None
    recipients: Path = Path("recipients.txt")
    identity: Path = Path("identity.age")
    classic: bool = False
    profile: str = "default"
    profile_facts: dict = field(default_factory=dict)
    probes: dict[str, str] = field(default_factory=dict)

    @property
    def modules_dir(self) -> Path:
        return self.root / "modules"

    @property
    def state_file(self) -> Path:
        return self.state_dir / "state.json"

    @property
    def hooks_file(self) -> Path:
        return self.state_dir / "managed_hooks"


def find_root(start: Path) -> Path:
    """Walk up from start to the dir holding dotmod.toml."""
    for d in [start, *start.parents]:
        if (d / CONFIG_NAME).is_file():
            return d
    sys.exit(f"!!! no {CONFIG_NAME} found in {start} or its parents")


def state_dir() -> Path:
    """Per-user state dir, outside the repo."""
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "dotmod"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "dotmod"


def data_dir() -> Path:
    """Per-user data dir (the age identity lives here), outside the repo."""
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "dotmod"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "dotmod"


def _chain(profiles: dict, name: str, seen: tuple[str, ...] = ()) -> list[dict]:
    """The profile and its bases, base first."""
    if name in seen or name not in profiles:
        sys.exit(f"!!! bad profile {name!r} (unknown or circular extends)")
    profile = profiles[name]
    base = _chain(profiles, profile["extends"], (*seen, name)) if "extends" in profile else []
    return base + [profile]


def _modules(chain: list[dict]) -> list[str]:
    mods: list[str] = []
    for profile in chain:
        mods += [m for m in profile.get("modules", []) if m not in mods]
    return mods


def edit_profile_modules(cfg: Config, module: str, enable: bool) -> None:
    """Add/remove a module in the current profile's own `modules` list in dotmod.toml."""
    path = cfg.root / CONFIG_NAME
    text = path.read_text(encoding="utf-8")
    header = re.search(rf"^\[profiles\.{re.escape(cfg.profile)}\][ \t]*$", text, re.M)
    if not header:
        raise DotmodError(f"profile {cfg.profile!r} not found in {CONFIG_NAME}")
    end = re.search(r"^\[", text[header.end():], re.M)
    stop = header.end() + end.start() if end else len(text)
    body = text[header.end():stop]
    line = re.search(r"^modules\s*=\s*\[(.*?)\]", body, re.M | re.S)
    current = re.findall(r'"([^"]*)"', line.group(1)) if line else []
    new = [m for m in current if m != module] + ([module] if enable else [])
    rendered = "modules = [" + ", ".join(f'"{m}"' for m in new) + "]"
    body = body.replace(line.group(0), rendered) if line else f"\n{rendered}{body}"
    path.write_text(text[:header.end()] + body + text[stop:], encoding="utf-8")


def load(repo: Path | None = None, profile: str | None = None) -> Config:
    """Read dotmod.toml; profile defaults to the hostname's profile, else "default"."""
    root = repo.resolve() if repo else find_root(Path.cwd())
    try:
        data = tomllib.loads((root / CONFIG_NAME).read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise DotmodError(f"invalid {CONFIG_NAME}: {exc}") from None
    profiles = data.get("profiles", {})
    if profile is None:
        host = socket.gethostname()
        profile = host if host in profiles else "default"
    chain = _chain(profiles, profile)
    cfg = Config(root=root, modules=_modules(chain), state_dir=state_dir(), profile=profile,
                 profile_facts={k: v for p in chain for k, v in p.get("facts", {}).items()},
                 probes={n: f["run"] for n, f in data.get("facts", {}).items() if "run" in f})

    secrets = data.get("secrets", {})
    if "file" in secrets:
        cfg.secrets_file = root / secrets["file"]
    cfg.recipients = root / secrets.get("recipients", "recipients.txt")
    cfg.identity = Path(secrets.get("identity", data_dir() / "identity.age")).expanduser()
    cfg.classic = bool(secrets.get("classic", False))
    return cfg
