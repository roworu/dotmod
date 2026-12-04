"""Host facts for conditions and hooks: built-ins, profile facts, this machine's facts.toml,
--fact flags and lazily run probes (lowest to highest: probe < profile < machine < flag)."""

import getpass
import json
import platform
import socket
import subprocess
import sys
import tomllib
from pathlib import Path

from dotmod.config import Config, DotmodError

BUILTIN = ("os", "arch", "distro", "hostname", "user", "profile")
PROBE_TIMEOUT = 5
OS_NAMES = {"linux": "linux", "darwin": "macos", "win32": "windows"}


def current_os() -> str:
    """linux | macos | windows."""
    return OS_NAMES.get(sys.platform, sys.platform)


def parse_value(text: str) -> bool | str:
    """`true`/`false` become bools, anything else stays a string."""
    return {"true": True, "false": False}.get(text, text)


def _distro() -> str:
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if line.startswith("ID="):
                return line.partition("=")[2].strip().strip('"')
    except OSError:
        pass
    return ""


def machine_facts_file(cfg: Config) -> Path:
    """This machine's facts, never committed."""
    return cfg.state_dir / "facts.toml"


def _read_toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise DotmodError(f"invalid {path}: {exc}") from None


def set_machine_fact(cfg: Config, name: str, value: str) -> None:
    """Write one fact to this machine's facts.toml."""
    if name in BUILTIN:
        raise DotmodError(f"fact {name!r} is built in and can't be set")
    path = machine_facts_file(cfg)
    current = _read_toml(path) if path.exists() else {}
    current[name] = parse_value(value)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text("".join(f"{json.dumps(k)} = {json.dumps(v)}\n" for k, v in current.items()),
                    encoding="utf-8")


def text(value: object) -> str:
    """How a fact value is compared and passed to hooks."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class Facts:
    """Resolved facts of one run; probes only run when a condition asks for them."""

    def __init__(self, cfg: Config, flags: list[str]) -> None:
        self.probes = cfg.probes
        self.results: dict[str, bool] = {}
        self.values: dict[str, object] = {}
        user: dict[str, object] = dict(cfg.profile_facts)
        path = machine_facts_file(cfg)
        if path.exists():
            user.update(_read_toml(path))
        for flag in flags:
            name, eq, value = flag.partition("=")
            if not eq or not name:
                raise DotmodError(f"bad --fact {flag!r}, expected name=value")
            user[name] = parse_value(value)
        clash = [n for n in user if n in BUILTIN]
        if clash:
            raise DotmodError(f"fact {clash[0]!r} is built in and can't be overridden")
        self.values = {"os": current_os(), "arch": platform.machine(), "distro": _distro(),
                       "hostname": socket.gethostname(), "user": getpass.getuser(),
                       "profile": cfg.profile, **user}

    def known(self, name: str) -> bool:
        """Is this a built-in, user or probed fact?"""
        return name in self.values or name in self.probes

    def get(self, name: str) -> object:
        """A fact's value; runs (once) the probe if that is where it comes from."""
        if name in self.values:
            return self.values[name]
        if name not in self.probes:
            raise DotmodError(f"unknown fact {name!r}")
        try:
            ok = subprocess.run(self.probes[name], shell=True, timeout=PROBE_TIMEOUT,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL).returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        self.values[name] = self.results[name] = ok
        return ok

    def env(self) -> dict[str, str]:
        """DOTMOD_<NAME> variables for hooks; probe results are left out, they only exist if a condition ran them."""
        return {f"DOTMOD_{n.upper().replace('-', '_')}": text(v) for n, v in self.values.items()
                if n not in self.results}

    def print_probes(self) -> None:
        """Print each probe that ran."""
        for name, ok in self.results.items():
            print(f"fact     {name} = {text(ok)} (probe: {self.probes[name]})")
