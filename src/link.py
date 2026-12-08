"""Plan and apply module files in $HOME: symlinks, plus rendered copies for files whose
{{placeholders}} resolve to secrets.

state.json records every managed path (kind, source, hash of what was written) and every
directory dotmod created, so removal takes away exactly that, whichever modules are enabled
now, and edited copies and foreign files are never overwritten silently.

A module may also ship a _hook.py: a standalone `_hook.py install|uninstall` script for
settings dotfiles can't express. It's never linked into $HOME; managed_hooks records
"<module> <source hash>" per hook that ran, so uninstall can reverse it without the profile
and a hook only re-runs when its code changes. A README.md at the module root is
documentation and is never linked either.
"""

import hashlib
import json
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

from dotmod.config import Config, DotmodError
from dotmod import conditions
from dotmod import secrets as secrets_mod
from dotmod.facts import Facts
from dotmod.module import HOOK, Module
from dotmod.secrets import PLACEHOLDER_RE

AGE_SUFFIX = ".age"
COLORS = {"red": "31", "yellow": "33", "dim": "2"}


def log(msg: str) -> None:
    print(f">>> {msg}")


def tilde(path: Path | str) -> str:
    """Path with $HOME shown as ~."""
    home, path = str(Path.home()), str(path)
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def paint(text: str, color: str) -> str:
    """ANSI color on a tty (not on windows or with NO_COLOR): red, yellow or dim."""
    if sys.platform == "win32" or os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        return text
    return f"\033[{COLORS[color]}m{text}\033[0m"


def step(word: str, what: str) -> None:
    """One progress line of apply/remove: `undo     zsh`."""
    print(f"{word:<8} {what}", flush=True)


@dataclass
class Item:
    dst: Path
    kind: str  # "link" | "render" | "decrypted"
    src: Path
    data: bytes = b""
    mode: int | None = None
    part: str = ""  # module part dir the source came from, shown in plan

    @property
    def hash(self) -> str:
        return _sha(self.data)


@dataclass
class Action:
    op: str  # "+link" | "~render" | "-remove"
    dst: Path
    note: str = ""
    item: Item | None = None
    forced: bool = False  # already up to date, redone only because of --force


@dataclass
class Plan:
    actions: list[Action]
    conflicts: list[Path]
    hooks_uninstall: list[str]
    hooks_install: list[str]

    def empty(self) -> bool:
        return not (self.actions or self.hooks_uninstall or self.hooks_install)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_state(cfg: Config) -> dict:
    """Load state.json: {"files": {path: {kind, src, hash}}, "dirs": [path]}."""
    if not cfg.state_file.exists():
        return {"files": {}, "dirs": []}
    try:
        state = json.loads(cfg.state_file.read_text(encoding="utf-8"))
        state["files"], state["dirs"]
    except (ValueError, TypeError, KeyError):
        raise DotmodError(f"damaged state file {cfg.state_file}: fix or delete it") from None
    return state


def _atomic_write(path: Path, text: str) -> None:
    """Write via a temp file so a crash never leaves a truncated state file."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _write_state(cfg: Config, state: dict) -> None:
    _atomic_write(cfg.state_file, json.dumps(state, indent=1, sort_keys=True))


def _render(raw: bytes, secrets: dict[str, str], facts: Facts, origin: str,
            force: bool = False) -> bytes | None:
    """Text with condition blocks resolved and secrets filled in; None if the file can stay a symlink.

    Binary data is only returned (untouched) when forced.
    """
    try:
        text = raw.decode("utf-8") if b"\0" not in raw else None
    except UnicodeDecodeError:
        text = None
    if text is None:
        return raw if force else None
    blocks = conditions.has_blocks(text)
    if blocks:
        text = conditions.render(text, facts, origin)
    keys = PLACEHOLDER_RE.findall(text)
    known = any(k in secrets for k in keys)
    if not (force or blocks or known):
        return None
    missing = sorted({k for k in keys if k not in secrets})
    if known and missing:
        print(f"    !!! missing secrets in {origin}: {', '.join(missing)}")
    return PLACEHOLDER_RE.sub(lambda m: secrets.get(m.group(1), m.group(0)), text).encode("utf-8")


def desired_items(cfg: Config, modules: list[Module], facts: Facts,
                  secrets: dict[str, str]) -> dict[str, Item]:
    """Every file the enabled modules want in $HOME, rendering templates in memory."""
    if not secrets:
        print("    no secrets available - keeping placeholders")
    items: dict[str, Item] = {}
    for mod in modules:
        for rel, (src, part) in mod.files.items():
            dst = mod.root / rel
            raw = src.read_bytes()
            if src.suffix == AGE_SUFFIX:
                data = secrets_mod.decrypt_bytes(secrets_mod.identity_text(cfg), src)
                dst = dst.with_suffix("")
                data = _render(data, secrets, facts, str(src), force=True)
                item = Item(dst, "decrypted", src, data, 0o600, part)
            else:
                data = _render(raw, secrets, facts, str(src))
                if data is None:
                    item = Item(dst, "link", src.resolve(), part=part)
                else:
                    mode = stat.S_IMODE(src.stat().st_mode)
                    if any(k in secrets for k in PLACEHOLDER_RE.findall(raw.decode("utf-8", "replace"))):
                        mode &= 0o700  # a copy holding a secret is owner-only
                    item = Item(dst, "render", src, data, mode, part)
            if str(dst) in items:
                raise DotmodError(f"{dst} is provided by both {items[str(dst)].src} and {src}")
            items[str(dst)] = item
    for item in items.values():
        for parent in item.dst.parents:
            if (other := items.get(str(parent))) is not None:
                raise DotmodError(f"{other.dst} is a file from {other.src} but {item.src} needs it as a directory")
    return items


def _present(dst: Path) -> bool:
    return dst.is_symlink() or dst.exists()


def _link_ok(dst: Path, src: Path) -> bool:
    return dst.is_symlink() and Path(os.readlink(dst)) == src


def _ours(dst: Path, rec: dict) -> bool:
    """Is dst still exactly what dotmod put there?"""
    if rec["kind"] == "link":
        return _link_ok(dst, Path(rec["src"]))
    return dst.is_file() and not dst.is_symlink() and _sha(dst.read_bytes()) == rec["hash"]


def _hooks_state(cfg: Config) -> dict[str, str]:
    if not cfg.hooks_file.exists():
        return {}
    rows = (line.partition(" ") for line in cfg.hooks_file.read_text(encoding="utf-8").splitlines() if line)
    return {folder: digest for folder, _, digest in rows}


def _write_hooks(cfg: Config, hooks: dict[str, str]) -> None:
    _atomic_write(cfg.hooks_file, "".join(f"{f} {h}\n" for f, h in hooks.items()))


def _hook_digest(cfg: Config, folder: str, env: dict[str, str]) -> str | None:
    """Hash of a hook's source and the facts it sees, so it re-runs when either changes."""
    script = cfg.modules_dir / folder / HOOK
    return _sha(script.read_bytes() + json.dumps(env, sort_keys=True).encode()) if script.is_file() else None


def make_plan(cfg: Config, items: dict[str, Item], hook_opts: dict[str, dict], env: dict[str, str],
              force: bool = False) -> Plan:
    """Diff desired items and hooks against state; touches nothing. force redoes everything we own."""
    files = read_state(cfg)["files"]
    actions: list[Action] = []
    conflicts: list[Path] = []

    for path, rec in files.items():
        if path not in items and _ours(Path(path), rec):
            actions.append(Action("-remove", Path(path)))

    for path, item in items.items():
        dst, rec = item.dst, files.get(path)
        op = "+link" if item.kind == "link" else "~render"
        note = f"(from {item.part})" if item.part else ""
        if any(p.exists() and not p.is_dir() for p in dst.parents):
            conflicts.append(dst)
        elif rec is None:
            if _present(dst) and not (item.kind == "link" and _link_ok(dst, item.src)):
                conflicts.append(dst)
            else:
                actions.append(Action(op, dst, note, item))
        elif not _present(dst):
            actions.append(Action(op, dst, note, item))
        elif item.kind == "link":
            if rec["kind"] == "link" and _link_ok(dst, item.src):
                if force:
                    actions.append(Action(op, dst, note, item, forced=True))
                continue
            if _ours(dst, rec):
                actions.append(Action(op, dst, note, item))
            else:
                conflicts.append(dst)
        else:
            if dst.is_file() and not dst.is_symlink():
                current = _sha(dst.read_bytes())
                if current == item.hash:
                    if force:
                        actions.append(Action(op, dst, note, item, forced=True))
                    continue
                edited = rec["kind"] == "link" or current != rec["hash"]
                actions.append(Action(op, dst, " ".join(filter(None, [
                    note, "(edited, will be overwritten)" if edited else ""])), item))
            elif _ours(dst, rec):
                actions.append(Action(op, dst, note, item))
            else:
                conflicts.append(dst)

    recorded = _hooks_state(cfg)
    enabled = {f: d for f in hook_opts if (d := _hook_digest(cfg, f, env))}
    install = [f for f, d in enabled.items() if force or hook_opts[f].get("always_run") or recorded.get(f) != d]
    uninstall = [f for f in recorded if f not in enabled or f in install]
    return Plan(actions, conflicts, uninstall, install)


def print_plan(plan: Plan) -> None:
    """Print real changes grouped under files/hooks/conflicts; files redone only by --force are just counted."""
    files = [f"{a.op:<8} {tilde(a.dst)} {a.note}".rstrip() for a in plan.actions if not a.forced]
    if forced := sum(a.forced for a in plan.actions):
        files.append(f"=redo    {forced} unchanged file{'s' * (forced > 1)} (--force)")
    hooks = [f"hook     {f} {'rerun' if f in plan.hooks_install else 'uninstall'}" for f in plan.hooks_uninstall]
    hooks += [f"hook     {f} install" for f in plan.hooks_install if f not in plan.hooks_uninstall]
    conflicts = [f"!conflict {tilde(c)} already exists and is not managed by dotmod" for c in plan.conflicts]
    for title, lines, color in (("files", files, ""), ("hooks", hooks, ""), ("conflicts", conflicts, "red")):
        if lines:
            print(f"{title} ({len(plan.actions) if title == 'files' else len(lines)})")
            for line in lines:
                print(f"  {paint(line, color) if color else line}")


def _prune_dirs(state: dict, dst: Path) -> None:
    """Remove now-empty dirs dotmod created, innermost first."""
    for parent in dst.parents:
        if str(parent) not in state["dirs"]:
            break
        try:
            parent.rmdir()
        except OSError:
            break
        state["dirs"].remove(str(parent))


def _remove(cfg: Config, state: dict, path: str) -> None:
    dst, rec = Path(path), state["files"].pop(path)
    if _present(dst) and _ours(dst, rec):
        dst.unlink()
    _prune_dirs(state, dst)
    _write_state(cfg, state)


def apply_files(cfg: Config, plan: Plan, items: dict[str, Item]) -> None:
    """Carry out the file actions; state is rewritten after every file so a crash stays cleanable."""
    state = read_state(cfg)
    for path in [p for p in state["files"] if p not in items]:
        _remove(cfg, state, path)

    for a in plan.actions:
        item = a.item
        if item is None:
            continue
        dst = item.dst
        for parent in reversed([p for p in dst.parents if not p.exists()]):
            parent.mkdir()
            state["dirs"].append(str(parent))
        if _present(dst):
            dst.unlink()
        if item.kind != "link":
            fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, item.mode or 0o666)
            with os.fdopen(fd, "wb") as f:
                f.write(item.data)
        else:
            try:
                dst.symlink_to(item.src)
            except OSError as exc:
                if sys.platform == "win32":
                    raise OSError(f"cannot symlink {dst} - enable Windows Developer Mode "
                                  "(or run as admin)") from exc
                raise
        state["files"][str(dst)] = {"kind": item.kind, "src": str(item.src), "hash": item.hash}
        _write_state(cfg, state)


def unlink_modules(cfg: Config) -> None:
    """Remove every managed file that is still untouched, then forget them all."""
    state = read_state(cfg)
    for path in list(state["files"]):
        _remove(cfg, state, path)
    if cfg.state_file.exists():
        cfg.state_file.unlink()


def drift(cfg: Config) -> list[str]:
    """One line per managed path that no longer matches what dotmod put there."""
    out = []
    for path, rec in read_state(cfg)["files"].items():
        dst = Path(path)
        if not _present(dst):
            out.append(f"missing  {dst}")
        elif rec["kind"] == "link":
            if not dst.is_symlink():
                out.append(f"replaced {dst} (now a regular file)")
            elif not _link_ok(dst, Path(rec["src"])):
                out.append(f"changed  {dst} (points elsewhere)")
            elif not dst.exists():
                out.append(f"broken   {dst} (target is gone)")
        elif not _ours(dst, rec):
            out.append(f"edited   {dst}")
    return out


def pull(cfg: Config, target: Path) -> None:
    """Re-encrypt an edited decrypted copy back into its module's .age file."""
    path = str(target.absolute())
    state = read_state(cfg)
    rec = state["files"].get(path)
    if rec is None or rec["kind"] != "decrypted":
        sys.exit(f"!!! {target} is not a decrypted file managed by dotmod")
    values = secrets_mod.decrypt(cfg)
    source = secrets_mod.decrypt_bytes(secrets_mod.identity_text(cfg), Path(rec["src"]))
    if conditions.has_blocks(source.decode("utf-8", errors="replace")):
        sys.exit(f"!!! {rec['src']} has {{{{if}}}} blocks, pull would flatten them: edit it with `secrets edit`")
    data = target.read_bytes()
    if b"\0" not in data:
        text = data.decode("utf-8", errors="surrogateescape")
        for key, value in sorted(values.items(), key=lambda kv: -len(kv[1])):
            if len(value) >= 8:  # short values would also rewrite unrelated text
                text = text.replace(value, "{{" + key + "}}")
        enc = text.encode("utf-8", errors="surrogateescape")
    else:
        enc = data
    Path(rec["src"]).write_bytes(secrets_mod.encrypt_bytes(cfg, enc))
    rec["hash"] = _sha(data)
    _write_state(cfg, state)
    log(f"pulled {target} -> {rec['src']}")
