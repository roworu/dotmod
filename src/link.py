"""Plan and apply module files in $HOME: symlinks, plus copies for files that hold secrets.

Ownership comes from the filesystem: a symlink that points into the repo's modules/ (or at the
source state.json recorded, so a moved repo still works) is dotmod's. A copy (rendered or decrypted) is dotmod's while it still has the hash dotmod wrote. state.json
is only an index of the paths dotmod wrote, so a later run knows where to look for stale ones.
"""

lazy import hashlib
lazy import json
lazy import os
lazy import shutil
lazy import stat
lazy import sys
lazy from dataclasses import dataclass, field
lazy from pathlib import Path

lazy from dotmod import secrets as secrets_mod
lazy from dotmod import ui
lazy from dotmod.config import Config, DotmodError
lazy from dotmod.module import Module
lazy from dotmod.secrets import PLACEHOLDER_RE

AGE_SUFFIX = ".age"


@dataclass
class Item:
    dst: Path
    kind: str  # "link" | "render" | "decrypted"
    src: Path
    module: str
    data: bytes = b""
    mode: int | None = None

    @property
    def hash(self) -> str:
        return _sha(self.data)


@dataclass
class Action:
    op: str  # "link" | "render" | "remove" | "adopt" | "backup"
    dst: Path
    item: Item | None = None
    note: str = ""
    forced: bool = False  # already up to date, redone only because of --force


@dataclass
class Plan:
    actions: list[Action] = field(default_factory=list)
    conflicts: list[Item] = field(default_factory=list)
    hooks_install: list[str] = field(default_factory=list)
    hooks_uninstall: list[str] = field(default_factory=list)
    hooks_every_apply: set[str] = field(default_factory=set)  # [hook] every_apply = true

    def empty(self) -> bool:
        return not (self.actions or self.hooks_uninstall or self.hooks_install)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---- state ---------------------------------------------------------------------------------

def read_state(cfg: Config) -> dict:
    """state.json: {"files": {path: {kind, src, hash}}, "hooks": {module: source hash}}."""
    state: dict = {"files": {}, "hooks": {}}
    if cfg.state_file.exists():
        try:
            data = json.loads(cfg.state_file.read_text(encoding="utf-8"))
            state["files"] = dict(data["files"])
            state["hooks"] = dict(data.get("hooks", {}))
        except (ValueError, TypeError, KeyError):
            raise DotmodError(f"damaged state file {cfg.state_file}: fix or delete it") from None
    old = cfg.state_dir / "managed_hooks"  # before 0.2.0: "<module>[/<part>] <hash>" lines
    if old.is_file():
        for line in old.read_text(encoding="utf-8").splitlines():
            if line.strip():
                state["hooks"].setdefault(line.split()[0].split("/")[0], "")
    return state


def write_state(cfg: Config, state: dict) -> None:
    """Write state.json atomically; an empty state removes it."""
    if state["files"] or state["hooks"]:
        cfg.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = cfg.state_file.with_name("state.json.tmp")
        tmp.write_text(json.dumps({"files": state["files"], "hooks": state["hooks"]}, indent=1,
                                  sort_keys=True), encoding="utf-8")
        tmp.replace(cfg.state_file)
    elif cfg.state_file.exists():
        cfg.state_file.unlink()
    # leftovers of the hook tracking before 0.2.0
    (cfg.state_dir / "managed_hooks").unlink(missing_ok=True)
    shutil.rmtree(cfg.state_dir / "hooks", ignore_errors=True)


# ---- ownership -----------------------------------------------------------------------------

def _present(dst: Path) -> bool:
    return dst.is_symlink() or dst.exists()


def _target(dst: Path) -> Path:
    """Where a symlink points, made absolute."""
    return Path(os.path.normpath(dst.parent / os.readlink(dst)))


def _in_repo(cfg: Config, dst: Path) -> bool:
    """Is dst a symlink into the repo's modules/? Then it's dotmod's, whatever state says."""
    if not dst.is_symlink():
        return False
    target, modules = _target(dst), cfg.modules_dir.resolve()
    return target.is_relative_to(modules) or target.is_relative_to(cfg.modules_dir)


def _copy_ok(dst: Path, rec: dict | None) -> bool:
    """Is dst the copy dotmod wrote (same hash)?"""
    return (rec is not None and rec["kind"] != "link" and dst.is_file() and not dst.is_symlink()
            and _sha(dst.read_bytes()) == rec["hash"])


def _ours(cfg: Config, dst: Path, rec: dict | None) -> bool:
    """A link into the repo, the link dotmod recorded (the repo may have moved since) or its copy."""
    return _in_repo(cfg, dst) or _copy_ok(dst, rec) or (
        rec is not None and rec["kind"] == "link" and dst.is_symlink() and _target(dst) == Path(rec["src"]))


# ---- desired files -------------------------------------------------------------------------

def _render(raw: bytes, secrets: dict[str, str], origin: str, force: bool = False) -> bytes | None:
    """Text with known {{KEY}} placeholders filled in; None if the file can stay a symlink."""
    try:
        text = raw.decode("utf-8") if b"\0" not in raw else None
    except UnicodeDecodeError:
        text = None
    if text is None:
        return raw if force else None
    keys = PLACEHOLDER_RE.findall(text)
    known = any(k in secrets for k in keys)
    if not (force or known):
        return None
    missing = sorted({k for k in keys if k not in secrets})
    if known and missing:
        ui.warn(f"missing secrets in {origin}: {', '.join(missing)}")
    return PLACEHOLDER_RE.sub(lambda m: secrets.get(m.group(1), m.group(0)), text).encode("utf-8")


def desired_items(cfg: Config, modules: list[Module], secrets: dict[str, str]) -> dict[str, Item]:
    """Every file the enabled modules want in $HOME, rendering copies in memory."""
    items: dict[str, Item] = {}
    home = Path.home()
    for mod in modules:
        for rel, src in mod.files.items():
            dst = home / rel
            if src.suffix == AGE_SUFFIX:
                data = secrets_mod.decrypt_bytes(secrets_mod.identity_text(cfg), src)
                data = _render(data, secrets, str(src), force=True)
                item = Item(dst.with_suffix(""), "decrypted", src, mod.name, data, 0o600)
            else:
                raw = src.read_bytes()
                data = _render(raw, secrets, str(src))
                if data is None:
                    item = Item(dst, "link", src.resolve(), mod.name)
                else:
                    # a copy holding a secret is owner-only
                    item = Item(dst, "render", src, mod.name, data, stat.S_IMODE(src.stat().st_mode) & 0o700)
            if str(item.dst) in items:
                raise DotmodError(f"{item.dst} is provided by both {items[str(item.dst)].src} and {src}")
            items[str(item.dst)] = item
    for item in items.values():
        for parent in item.dst.parents:
            if (other := items.get(str(parent))) is not None:
                raise DotmodError(f"{other.dst} is a file from {other.src} but {item.src} needs it as a directory")
    return items


# ---- plan ----------------------------------------------------------------------------------

def make_plan(cfg: Config, items: dict[str, Item], hooks: dict[str, str], force: bool = False,
              adopt: bool = False, every_apply: set[str] = frozenset()) -> Plan:
    """Diff desired files and hooks against $HOME and state; touches nothing.

    hooks maps each enabled module with a hook to its source hash; every_apply names the hooks
    that run on every apply.
    """
    state = read_state(cfg)
    files = state["files"]
    plan = Plan()

    for path, rec in files.items():
        if path not in items and _present(Path(path)) and _ours(cfg, Path(path), rec):
            plan.actions.append(Action("remove", Path(path)))

    for path, item in items.items():
        dst, rec = item.dst, files.get(path)
        op = "link" if item.kind == "link" else "render"
        if any(p.exists() and not p.is_dir() for p in dst.parents):
            plan.conflicts.append(item)
        elif not _present(dst):
            plan.actions.append(Action(op, dst, item))
        elif (item.kind == "link" and dst.is_symlink() and _target(dst) == item.src) or \
                (item.kind != "link" and _copy_ok(dst, rec) and rec["hash"] == item.hash):
            if force:
                plan.actions.append(Action(op, dst, item, forced=True))
        elif _ours(cfg, dst, rec):
            plan.actions.append(Action(op, dst, item))
        elif item.kind != "link" and rec and rec["kind"] != "link" and dst.is_file() and not dst.is_symlink():
            # a copy dotmod wrote earlier: rewrite it if its content differs
            if _sha(dst.read_bytes()) != item.hash:
                plan.actions.append(Action(op, dst, item, "edited copy, will be overwritten"))
            elif force:
                plan.actions.append(Action(op, dst, item, forced=True))
        elif adopt and (dst.is_file() if item.kind == "link" else not dst.is_dir()):
            if item.kind == "link":
                plan.actions.append(Action("adopt", dst, item, "moved into the repo"))
            else:
                plan.actions.append(Action("backup", dst, item, f"kept as {_backup_name(dst).name}"))
        else:
            plan.conflicts.append(item)

    recorded = state["hooks"]
    plan.hooks_install = [m for m, h in hooks.items() if force or m in every_apply or recorded.get(m) != h]
    plan.hooks_every_apply = set(every_apply)
    plan.hooks_uninstall = [m for m in recorded if m not in hooks]
    return plan


MARKS = {"link": ("+", "green"), "render": ("~", "yellow"), "remove": ("-", "red"),
         "adopt": ("+", "cyan"), "backup": ("~", "cyan")}


def print_plan(plan: Plan) -> None:
    """Print file changes grouped by module, then hooks, then conflicts."""
    shown = [a for a in plan.actions if not a.forced]
    forced = len(plan.actions) - len(shown)
    if shown or forced:
        ui.head("Files", f"{len(plan.actions)} to change")
        groups: dict[str, list[Action]] = {}
        for a in shown:
            groups.setdefault(a.item.module if a.item else "no longer wanted", []).append(a)
        for name, actions in groups.items():
            print(f"  {ui.paint(name, 'blue')}")
            for a in actions:
                mark, color = MARKS[a.op]
                kind = a.item.kind if a.item and a.item.kind != "link" else ""
                ui.row(mark, ui.tilde(a.dst), color, ", ".join(filter(None, [kind, a.note])), indent=4)
        if forced:
            ui.row("=", f"{forced} unchanged file{'s' * (forced > 1)} redone (--force)", "dim")
    if plan.hooks_install or plan.hooks_uninstall:
        ui.head("Hooks")
        for m in plan.hooks_uninstall:
            ui.row("-", m, "red", "uninstall")
        for m in plan.hooks_install:
            ui.row("▸", m, "cyan", "install, every apply" if m in plan.hooks_every_apply else "install")
    if plan.conflicts:
        ui.head("Conflicts", "exist and aren't dotmod's: `apply --adopt` takes them over")
        for item in plan.conflicts:
            ui.row("!", ui.tilde(item.dst), "red", item.module)


# ---- apply ---------------------------------------------------------------------------------

def _backup_name(dst: Path) -> Path:
    """dst.bak, or dst.bak1, dst.bak2... if taken."""
    n = 0
    while _present(bak := dst.with_name(f"{dst.name}.bak{n or ''}")):
        n += 1
    return bak


def _prune(dst: Path) -> None:
    """Remove dirs left empty above dst, up to $HOME."""
    home = Path.home()
    for parent in dst.parents:
        if parent == home or home not in parent.parents:
            break
        try:
            parent.rmdir()
        except OSError:
            break


def _write(item: Item) -> None:
    dst = item.dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    if _present(dst):
        dst.unlink()
    if item.kind != "link":
        fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, item.mode or 0o666)
        with os.fdopen(fd, "wb") as f:
            f.write(item.data)
        return
    try:
        dst.symlink_to(item.src)
    except OSError as exc:
        if sys.platform == "win32":
            raise OSError(f"cannot symlink {dst} - enable Windows Developer Mode (or run as admin)") from exc
        raise


def apply_files(cfg: Config, plan: Plan, items: dict[str, Item]) -> None:
    """Carry out the file actions; state is written after each so a crash stays cleanable."""
    state = read_state(cfg)
    for a in plan.actions:
        if a.op == "remove":
            a.dst.unlink()
            _prune(a.dst)
            state["files"].pop(str(a.dst), None)
        else:
            item = a.item
            if a.op == "adopt":
                shutil.copyfile(a.dst, item.src)  # follows a foreign link to its content
                a.dst.unlink()
            elif a.op == "backup":
                a.dst.rename(_backup_name(a.dst))
            _write(item)
            state["files"][str(a.dst)] = {"kind": item.kind, "src": str(item.src), "hash": item.hash}
        write_state(cfg, state)
    # forget paths no longer wanted that aren't ours anymore (replaced or gone), and record files
    # already in place (e.g. after the state was lost)
    before = dict(state["files"])
    for p in [p for p in state["files"] if p not in items]:
        state["files"].pop(p)
    for p, item in items.items():
        if p not in state["files"] and ((item.kind == "link" and item.dst.is_symlink()
                                         and _target(item.dst) == item.src)
                                        or (item.kind != "link" and item.dst.is_file() and not item.dst.is_symlink()
                                            and _sha(item.dst.read_bytes()) == item.hash)):
            state["files"][p] = {"kind": item.kind, "src": str(item.src), "hash": item.hash}
    if state["files"] != before:
        write_state(cfg, state)


def unlink_all(cfg: Config) -> int:
    """Remove every file dotmod wrote that is still its own, and forget them all; returns how many."""
    state = read_state(cfg)
    n = 0
    for path, rec in list(state["files"].items()):
        dst = Path(path)
        if _present(dst) and _ours(cfg, dst, rec):
            dst.unlink()
            _prune(dst)
            n += 1
        elif _present(dst):
            ui.warn(f"kept {ui.tilde(dst)}: changed since dotmod wrote it")
        state["files"].pop(path)
        write_state(cfg, state)
    return n


def drift(cfg: Config) -> list[tuple[str, Path]]:
    """(problem, path) for every written path that no longer matches what dotmod put there."""
    out = []
    for path, rec in read_state(cfg)["files"].items():
        dst = Path(path)
        if not _present(dst):
            out.append(("missing", dst))
        elif rec["kind"] == "link":
            if not dst.is_symlink():
                out.append(("replaced", dst))
            elif _target(dst) != Path(rec["src"]):
                out.append(("points elsewhere", dst))
            elif not dst.exists():
                out.append(("broken", dst))
        elif not _copy_ok(dst, rec):
            out.append(("edited", dst))
    return out


def pull(cfg: Config, target: Path) -> None:
    """Re-encrypt an edited decrypted copy back into its module's .age file."""
    path = str(target.absolute())
    state = read_state(cfg)
    rec = state["files"].get(path)
    if rec is None or rec["kind"] != "decrypted":
        raise DotmodError(f"{target} is not a decrypted file managed by dotmod")
    values = secrets_mod.decrypt(cfg)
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
    write_state(cfg, state)
    ui.ok(f"pulled {ui.tilde(target)} into {rec['src']}")
