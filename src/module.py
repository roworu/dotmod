"""Modules: module.toml (os and profile overrides), files (common, then _<os>/) and the enabled set."""

lazy import fnmatch
lazy import shutil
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
# the keys of each module.toml table
KEYS = {"module": {"description", "os", "profiles"}, "files": {"exclude"}, "hook": {"every_apply"},
        "deps": {"modules", "tools"}}
SECTIONS = tuple(KEYS)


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


def _merge(base: dict, over: dict) -> dict:
    """Override base section by section: lists add up, other values replace."""
    out = {s: dict(base.get(s, {})) for s in SECTIONS}
    for s in SECTIONS:
        for key, value in over.get(s, {}).items():
            old = out[s].get(key)
            out[s][key] = old + value if isinstance(old, list) and isinstance(value, list) else value
    return out


def _check(tables: dict, where: str) -> None:
    """Refuse unknown tables and keys: a typo or an old key would otherwise be ignored silently."""
    for section, table in tables.items():
        if section not in KEYS:
            raise DotmodError(f"unknown key {where}{section!r}")
        if not isinstance(table, dict):
            raise DotmodError(f"{where}{section!r} must be a table")
        for key in table:
            if key not in KEYS[section]:
                raise DotmodError(f"unknown key {where}{section}.{key!r}")


def _validate(raw: dict) -> None:
    """Check module.toml: the base tables, [os.<os>.*] and [profile.<name>.*]."""
    _check({k: v for k, v in raw.items() if k not in ("os", "profile")}, "")
    for group, names in (("os", OS_DIRS), ("profile", None)):
        tables = raw.get(group, {})
        if not isinstance(tables, dict):
            raise DotmodError(f"{group!r} must be a table")
        for name, over in tables.items():
            if names is not None and name not in names:
                raise DotmodError(f"unknown os {name!r} in [os.{name}], use one of {', '.join(names)}")
            if not isinstance(over, dict):
                raise DotmodError(f"[{group}.{name}] must be a table")
            _check(over, f"{group}.{name}.")


def load_module(cfg: Config, name: str) -> Module:
    """Read module.toml, apply its [os.<os>] then [profile.<name>] tables, collect files and the hook."""
    path = cfg.modules_dir / name
    if not path.is_dir():
        raise DotmodError(f"module {name!r} not found under modules/")
    raw: dict = {}
    toml = path / "module.toml"
    if toml.is_file():
        try:
            raw = tomllib.loads(toml.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise DotmodError(f"module {name}: invalid module.toml: {exc}") from None
        try:
            _validate(raw)
        except DotmodError as exc:
            raise DotmodError(f"module {name}: module.toml: {exc}") from None
    meta = _merge(raw, raw.get("os", {}).get(current_os(), {}))
    meta = _merge(meta, raw.get("profile", {}).get(cfg.profile, {}))
    mod = Module(name, path, meta)
    _walk(path, mod.files, True, meta["files"].get("exclude", []))
    os_dir = path / OS_DIRS.get(current_os(), "_none")
    if os_dir.is_dir():
        _walk(os_dir, mod.files, False, [])
    for hook in (d / h for d in (os_dir, path) for h in HOOKS):
        if hook.is_file():
            mod.hook = hook
            break
    return mod


def missing_tools(mod: Module) -> list[str]:
    """Tools from [deps] tools that aren't on PATH."""
    return [t for t in mod.meta["deps"].get("tools", []) if not shutil.which(t)]


def _order(mods: list[Module]) -> list[Module]:
    """Each module after the modules it needs; errors on a need that isn't enabled or a loop."""
    by_name = {m.name: m for m in mods}
    done: dict[str, Module] = {}

    def visit(mod: Module, seen: tuple[str, ...]) -> None:
        if mod.name in done:
            return
        if mod.name in seen:
            raise DotmodError(f"modules need each other: {' -> '.join((*seen, mod.name))}")
        for need in mod.meta["deps"].get("modules", []):
            if need not in by_name:
                raise DotmodError(f"module {mod.name} needs {need!r}, which isn't enabled here")
            visit(by_name[need], (*seen, mod.name))
        done[mod.name] = mod

    for mod in mods:
        visit(mod, ())
    return list(done.values())


def resolve(cfg: Config) -> tuple[list[Module], list[str]]:
    """The enabled modules for this os and profile, needs first, and notes: a local list, skipped modules."""
    mods, notes = [], [f"modules from {LOCAL_NAME}"] if cfg.local else []
    for name in cfg.modules:
        if cfg.local and not (cfg.modules_dir / name).is_dir():
            raise DotmodError(f"{LOCAL_NAME}: module {name!r} not found under modules/")
        mod = load_module(cfg, name)
        oses, profiles = mod.meta["module"].get("os"), mod.meta["module"].get("profiles")
        if oses and current_os() not in oses:
            notes.append(f"{name} skipped: only for {', '.join(oses)}")
        elif profiles and cfg.profile not in profiles:
            notes.append(f"{name} skipped: only for profile {', '.join(profiles)}")
        else:
            mods.append(mod)
    return _order(mods), notes
