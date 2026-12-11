"""Modules: module.toml (os overrides), file layout (_<os>/ and conditional parts) and resolution
of the enabled set (platforms, depends, conflicts)."""

import fnmatch
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dotmod.config import Config, DotmodError
from dotmod.facts import Facts, current_os, text

HOOK = "_hook.py"
# tool caches that land in module dirs, never linked
CACHE_DIRS = {"__pycache__", ".ruff_cache", ".mypy_cache", ".pytest_cache"}
# module docs; only the one at the module root, vendored trees may ship their own README.md
README = "README.md"
OS_PARTS = {"linux": "_linux", "macos": "_macos", "windows": "_windows"}


@dataclass
class Module:
    name: str
    path: Path
    meta: dict
    files: dict[str, tuple[Path, str]] = field(default_factory=dict)  # rel path -> (source, part)
    hooks: list[str] = field(default_factory=list)  # at most one: "<module>" or "<module>/<part dir>" (the last matching hook wins)

    @property
    def root(self) -> Path:
        """Where the module's files go."""
        raw = re.sub(r"%(\w+)%", lambda m: os.environ.get(m.group(1), m.group(0)),
                     self.meta.get("root", "~"))
        return Path(raw).expanduser()


def _walk(base: Path, part: str, files: dict, common: bool, exclude: list[str]) -> None:
    for src in sorted(base.rglob("*")):
        rel = src.relative_to(base)
        if not src.is_file() or CACHE_DIRS.intersection(rel.parts) or src.name == HOOK:
            continue
        if common and (rel.parts[0].startswith("_") or rel.as_posix() in ("module.toml", README)
                       or any(fnmatch.fnmatch(rel.as_posix(), g) for g in exclude)):
            continue
        files[rel.as_posix()] = (src, part)


def load_module(cfg: Config, name: str, facts: Facts) -> Module:
    """Read module.toml, apply the os table, and collect files and hooks from the matching parts."""
    path = cfg.modules_dir / name
    meta: dict = {}
    toml = path / "module.toml"
    if toml.is_file():
        try:
            meta = tomllib.loads(toml.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise DotmodError(f"module {name}: invalid module.toml: {exc}") from None
    meta = {**meta, **meta.get("os", {}).get(current_os(), {})}
    mod = Module(name, path, meta)
    if (path / HOOK).is_file():
        mod.hooks = [name]
    parts = [OS_PARTS.get(current_os(), "")]
    for part in meta.get("part", []):
        when = part.get("when", {})
        if all(text(facts.get(k)) == text(v) for k, v in when.items()):
            parts.append(part["dir"])
    # part folders hold files for their part only, `_` or not
    skip = meta.get("exclude", []) + [f"{part['dir']}/*" for part in meta.get("part", [])]
    _walk(path, "", mod.files, True, skip)
    for part in parts:
        if part and (path / part).is_dir():
            _walk(path / part, part, mod.files, False, [])
            if (path / part / HOOK).is_file():
                mod.hooks = [f"{name}/{part}"]  # like files, a later hook replaces the earlier one
    return mod


def resolve(cfg: Config, facts: Facts) -> tuple[list[Module], list[str]]:
    """The enabled modules plus their dependencies (dependencies first), and notes for skipped ones."""
    mods: dict[str, Module] = {}
    notes: list[str] = []
    seen: set[str] = set()

    def visit(name: str, needed_by: str | None) -> None:
        if name in seen:
            return
        seen.add(name)
        if not (cfg.modules_dir / name).is_dir():
            raise DotmodError(f"module {name!r} not found under modules/"
                              + (f" (needed by {needed_by})" if needed_by else ""))
        mod = load_module(cfg, name, facts)
        platforms = mod.meta.get("platforms")
        if platforms and current_os() not in platforms:
            notes.append(f"skip     {name}: platforms {platforms} don't include {current_os()}")
            return
        for dep in mod.meta.get("depends", []):
            visit(dep, name)
        mods[name] = mod

    for name in cfg.modules:
        visit(name, None)
    for mod in mods.values():
        for other in mod.meta.get("conflicts", []):
            if other in mods:
                raise DotmodError(f"modules {mod.name} and {other} conflict, enable only one")
    return list(mods.values()), notes
