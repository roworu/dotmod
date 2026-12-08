"""dotmod command line: plan, apply, remove, keys, secrets edit."""

import argparse
import contextlib
import hashlib
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from importlib.metadata import version
from pathlib import Path

from dotmod import hooks, keys, scaffold, secrets
from dotmod.config import Config, DotmodError, edit_profile_modules, load
from dotmod.facts import Facts, set_machine_fact
from dotmod.module import load_module, resolve
from dotmod.link import (Item, Plan, apply_files, desired_items, drift, log, make_plan, paint, print_plan,
                         pull, step, unlink_modules)


def elevate_if_needed() -> None:
    """On windows without developer mode, rerun dotmod as admin so it can symlink."""
    if sys.platform != "win32":
        return
    import ctypes
    with tempfile.TemporaryDirectory() as tmp:
        try:
            (Path(tmp) / "link").symlink_to(tmp)
            return
        except OSError:
            pass
    if ctypes.windll.shell32.IsUserAnAdmin():
        return  # already admin, let link_modules() report the failure
    log("Symlinks need admin (no Developer Mode), relaunching elevated...")
    # the outer quotes are stripped by cmd /c, pause keeps the admin window readable
    args = " ".join(f'"{a}"' for a in ["-m", "dotmod", *sys.argv[1:]])
    cmd = f'""{sys.executable}" {args} & pause"'
    result = subprocess.run(["powershell", "-NoProfile", "-Command",
                             f"Start-Process cmd -Verb RunAs -Wait -ArgumentList '/c {cmd}'"])
    sys.exit(result.returncode)


@contextlib.contextmanager
def state_lock(cfg: Config) -> Iterator[None]:
    """Hold an exclusive lock for this state dir; another run waits. The OS frees it if dotmod dies."""
    if sys.platform == "win32":  # a named mutex: no lock file to leave behind
        import ctypes
        k32 = ctypes.windll.kernel32
        name = "Local\\dotmod-" + hashlib.sha256(str(cfg.state_dir).lower().encode()).hexdigest()[:16]
        h = k32.CreateMutexW(None, False, name)
        if k32.WaitForSingleObject(h, 0) == 0x102:  # WAIT_TIMEOUT
            log("Waiting for another dotmod run to finish...")
            k32.WaitForSingleObject(h, 0xFFFFFFFF)
        try:
            yield
        finally:
            k32.ReleaseMutex(h)
            k32.CloseHandle(h)
        return
    import fcntl
    # lock the parent dir, not a file: `remove` leaves no trace and the state dir may come and go
    parent = cfg.state_dir.parent
    parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(parent, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("Waiting for another dotmod run to finish...")
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _plan(cfg: Config, facts: Facts, force: bool = False) -> tuple[Plan, dict[str, Item], dict[str, dict]]:
    modules, notes = resolve(cfg, facts)
    items = desired_items(cfg, modules, facts, secrets.decrypt(cfg))
    for note in notes:
        print(note)
    facts.print_probes()
    opts = {h: hooks.options(m) for m in modules for h in m.hooks}
    return make_plan(cfg, items, opts, facts.env(), force), items, opts


def plan(cfg: Config, facts: Facts) -> None:
    """Show what apply would do, changing nothing."""
    p, _, opts = _plan(cfg, facts)
    print_plan(p)
    for folder in p.hooks_install:
        hooks.warn_lint(folder, cfg.modules_dir / folder / "_hook.py")
    hooks.preview(cfg, facts.env(), p.hooks_install, opts)


def apply(cfg: Config, facts: Facts, yes: bool, force: bool = False) -> None:
    """Incremental: undo changed/disabled hooks and files, link what's missing, run new hooks.

    force relinks/rerenders every managed file and reruns every hook.
    """
    elevate_if_needed()
    p, items, opts = _plan(cfg, facts, force)
    print_plan(p)
    if p.conflicts:
        sys.exit("!!! refusing to overwrite files dotmod doesn't manage")
    if p.empty():
        print(">>> Nothing to do")
        return
    if not yes:
        try:
            answer = input("\nApply? [Y/n] ")
        except EOFError:
            answer = "n"  # no tty: never apply unasked
        if answer.strip().lower() not in ("", "y", "yes"):
            sys.exit("aborted")

    failed = hooks.uninstall_hooks(cfg, facts.env(), p.hooks_uninstall)
    apply_files(cfg, p, items)
    if p.actions:
        step("files", f"{len(p.actions)} changed")
    # last, so a failing hook can't skip linking; a hook whose undo failed isn't reinstalled
    bad = hooks.install_hooks(cfg, facts.env(), [h for h in p.hooks_install if h not in failed], opts)
    skipped = [h for h in p.hooks_install if h in failed]
    for h in skipped:
        step("skip", f"{h} install (its undo failed)")
    report(failed, bad, skipped, "dotmod apply")
    print(">>> Done!")


def remove(cfg: Config, facts: Facts) -> None:
    """Remove every file and hook effect dotmod manages in $HOME."""
    log("Removing managed files...")
    failed = hooks.uninstall_hooks(cfg, facts.env())
    unlink_modules(cfg)
    report(failed, {}, [], "dotmod remove")
    log("All modules removed!")


def report(undo: dict[str, list[str]], install: dict[str, str], skipped: list[str], again: str) -> None:
    """Print the subprocess note, then every hook problem last where it's seen, and exit 1 if any."""
    if hooks.UNTRACED:
        print(paint(f"note: {', '.join(sorted(hooks.UNTRACED))} ran subprocesses, whose writes aren't "
                    "traced: check them with `dotmod hook <module> check`", "yellow"))
    lines = [f"{h} undo: {p}" for h, ps in undo.items() for p in ps]
    lines += [f"{h} install: {why}" for h, why in install.items()]
    lines += [f"{h} install: skipped, its undo failed" for h in skipped]
    if lines:
        sys.stdout.flush()
        n = len(lines)
        sys.exit("\n".join([paint(f"\n!!! {n} hook problem{'s' * (n > 1)}:", "red"),
                            *(f"    {line}" for line in lines),
                            f"Fix the hook, then run `{again}` again."]))


def main() -> None:
    parser = argparse.ArgumentParser(prog="dotmod")
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('dotmod')}")
    parser.add_argument("--repo", type=Path, help="dotfiles repo (default: nearest dotmod.toml upwards)")
    parser.add_argument("--profile", help="profile name (default: hostname, else 'default')")
    sub = parser.add_subparsers(dest="command", required=True)
    pl = sub.add_parser("plan", help="show what apply would change")
    ap = sub.add_parser("apply", help="link enabled modules and run their hooks")
    for p in (pl, ap):
        p.add_argument("--fact", action="append", default=[], metavar="NAME=VALUE",
                       help="set a fact for this run")
    ap.add_argument("--yes", "-y", action="store_true", help="don't ask for confirmation")
    ap.add_argument("--force", action="store_true", help="relink/rerender every file and rerun every hook")
    sub.add_parser("init", help="scaffold a dotfiles repo").add_argument("path", type=Path, nargs="?",
                                                                         default=Path.cwd())
    nw = sub.add_parser("new", help="scaffold a module")
    nw.add_argument("module")
    nw.add_argument("--hook", action="store_true", help="add a hook template")
    sub.add_parser("status", help="report drift from what dotmod applied")
    ho = sub.add_parser("hook", help="run or check one module's hook by hand")
    ho.add_argument("module")
    ho.add_argument("action", choices=["install", "uninstall", "check"])
    sub.add_parser("doctor", help="check age and required tools")
    sub.add_parser("remove", help="remove everything dotmod put in $HOME")
    for name in ("enable", "disable"):
        sub.add_parser(name, help=f"{name} a module in the current profile").add_argument("module")
    fa = sub.add_parser("facts", help="manage this machine's facts")
    fa.add_argument("action", choices=["set"])
    fa.add_argument("name")
    fa.add_argument("value")
    k = sub.add_parser("keys", help="manage the age identity and recipients")
    k.add_argument("action", choices=["init", "show", "add-recipient", "rekey"])
    k.add_argument("recipient", nargs="?", help="age public key (add-recipient)")
    sec = sub.add_parser("secrets", help="manage the encrypted secrets file")
    sec.add_argument("action", choices=["edit", "encrypt", "cat", "pull"])
    sec.add_argument("file", type=Path, nargs="?", help="module file (edit: .age file, default the env secrets)")
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")  # hook output and │ on a non-utf8 console
    try:
        run(args, parser)
    except DotmodError as exc:
        sys.exit(f"!!! {exc}")
    except KeyboardInterrupt:
        print("\naborted", file=sys.stderr)
        sys.exit(130)  # the shell convention for ctrl+c, without a traceback


def run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    """Dispatch one parsed command."""
    if args.command == "init":
        return scaffold.init(args.path)
    cfg = load(args.repo, args.profile)
    if args.command in ("enable", "disable"):
        if args.command == "enable" and not (cfg.modules_dir / args.module).is_dir():
            raise DotmodError(f"module {args.module!r} not found under modules/")
        edit_profile_modules(cfg, args.module, args.command == "enable")
        log(f"{args.command}d {args.module} in profile {cfg.profile}")
        if args.command == "disable" and args.module in load(args.repo, args.profile).modules:
            print(f"    !!! {args.module} stays enabled: the profile inherits it via extends")
    elif args.command == "new":
        scaffold.new(cfg, args.module, args.hook)
        log(f"created module {args.module} at {cfg.modules_dir / args.module}")
    elif args.command == "status":
        lines = drift(cfg)
        print("\n".join(lines) or "clean")
        if lines:
            sys.exit(1)
    elif args.command == "hook":
        with state_lock(cfg):
            hook_command(cfg, Facts(cfg, []), args.module, args.action)
    elif args.command == "doctor":
        scaffold.doctor(cfg, Facts(cfg, []))
    elif args.command == "facts":
        set_machine_fact(cfg, args.name, args.value)
        log(f"set fact {args.name}={args.value}")
    elif args.command == "plan":
        plan(cfg, Facts(cfg, args.fact))
    elif args.command == "apply":
        with state_lock(cfg):
            apply(cfg, Facts(cfg, args.fact), args.yes, args.force)
    elif args.command == "remove":
        with state_lock(cfg):
            remove(cfg, Facts(cfg, []))
    elif args.command == "keys":
        if args.action == "add-recipient":
            if not args.recipient:
                parser.error("add-recipient needs a key")
            keys.add_recipient(cfg, args.recipient)
            log("recipient in recipients.txt, run `dotmod keys rekey` to re-encrypt existing files")
        else:
            {"init": keys.init, "show": keys.show, "rekey": keys.rekey}[args.action](cfg)
    elif args.action == "edit" and not args.file:
        secrets.edit(cfg)
    elif not args.file:
        parser.error(f"secrets {args.action} needs a file")
    else:
        {"edit": secrets.edit_file, "encrypt": secrets.encrypt_file, "cat": secrets.cat,
         "pull": pull}[args.action](cfg, args.file)
        if args.action == "encrypt":
            log(f"encrypted {args.file} -> {args.file}.age")


def hook_command(cfg: Config, facts: Facts, name: str, action: str) -> None:
    """Run a module's hook(s) by hand: install, uninstall or the fresh-home round trip check."""
    if not (cfg.modules_dir / name).is_dir():
        raise DotmodError(f"module {name!r} not found under modules/")
    mod = load_module(cfg, name, facts)
    if not mod.hooks:
        raise DotmodError(f"module {name!r} has no hook")
    opts = {h: hooks.options(mod) for h in mod.hooks}
    again = f"dotmod hook {name} {action}"
    if action == "install":
        report({}, hooks.install_hooks(cfg, facts.env(), mod.hooks, opts), [], again)
    elif action == "uninstall":
        report(hooks.uninstall_hooks(cfg, facts.env(), mod.hooks), {}, [], again)
    elif not all([hooks.check(cfg, h, facts.env(), opts[h]) for h in mod.hooks]):
        sys.exit(1)
