"""Modules: module.toml (os overrides), files (common, then _<os>/) and the enabled set."""

lazy import fnmatch
lazy import tomllib
lazy from dataclasses import dataclass, field
lazy from pathlib import Path

lazy from dotmod.config import LOCAL_NAME, Config, DotmodError, current_os

HOOKS = ("_hook.py", "_hook.sh")  # python wins if a folder has both
# tool caches that land in module dirs, never linked
CACHE_DIRS = {"__pycache__", ".ruff_cache", ".mypy_cache", ".pytest_cache"}
# module docs; only the one at the module root, vendored trees may ship their own README.md
README = "README.md"
OS_DIRS = {"linux": "_linux", "macos": "_macos", "windows": "_windows"}


@dataclass
class Module:
    name: str
    path: Path
    meta: dict
    files: dict[str, Path] = field(default_factory=dict)  # rel path -> source
    hook: Path | None = None  # _<os>/_hook.{py,sh}, else _hook.{py,sh}


def _walk(base: Path, files: dict, common: bool, exclude: list[str]) -> None:
    for src in sorted(base.rglob("*")):
        rel = src.relative_to(base)
        if not src.is_file() or CACHE_DIRS.intersection(rel.parts) or src.name in HOOKS:
            continue
        if common and (rel.parts[0].startswith("_") or rel.as_posix() in ("module.toml", README)
                       or any(fnmatch.fnmatch(rel.as_posix(), g) for g in exclude)):
            continue
        files[rel.as_posix()] = src


def load_module(cfg: Config, name: str) -> Module:
    """Read module.toml, apply its [os.<os>] table, collect common then _<os>/ files and the hook."""
    path = cfg.modules_dir / name
    if not path.is_dir():
        raise DotmodError(f"module {name!r} not found under modules/")
    meta: dict = {}
    toml = path / "module.toml"
    if toml.is_file():
        try:
            meta = tomllib.loads(toml.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise DotmodError(f"module {name}: invalid module.toml: {exc}") from None
    meta = {**meta, **meta.get("os", {}).get(current_os(), {})}
    mod = Module(name, path, meta)
    _walk(path, mod.files, True, meta.get("exclude", []))
    os_dir = path / OS_DIRS.get(current_os(), "_none")
    if os_dir.is_dir():
        _walk(os_dir, mod.files, False, [])
    for hook in (d / h for d in (os_dir, path) for h in HOOKS):
        if hook.is_file():
            mod.hook = hook
            break
    return mod


def resolve(cfg: Config) -> tuple[list[Module], list[str]]:
    """The enabled modules for this os, and notes: a local module list, skipped modules."""
    mods, notes = [], [f"modules from {LOCAL_NAME}"] if cfg.local else []
    for name in cfg.modules:
        if cfg.local and not (cfg.modules_dir / name).is_dir():
            raise DotmodError(f"{LOCAL_NAME}: module {name!r} not found under modules/")
        mod = load_module(cfg, name)
        platforms = mod.meta.get("platforms")
        if platforms and current_os() not in platforms:
            notes.append(f"{name} skipped: only for {', '.join(platforms)}")
            continue
        mods.append(mod)
    return mods, notes
