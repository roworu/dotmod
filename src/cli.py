"""dotmod command line: plan, apply, remove, keys, secrets edit."""

lazy import argparse
lazy import contextlib
lazy import hashlib
lazy import os
lazy import subprocess
lazy import sys
lazy import tempfile
lazy from collections.abc import Iterator
lazy from importlib.metadata import version
lazy from pathlib import Path

lazy from dotmod import hooks, keys, scaffold, secrets, ui
lazy from dotmod.config import LOCAL_NAME, Config, DotmodError, edit_local_modules, edit_profile_modules, load
lazy from dotmod.link import (Item, Plan, apply_files, desired_items, drift, make_plan, print_plan, pull,
                              read_state, unlink_all)
lazy from dotmod.module import Module, load_module, resolve


class ShowVersion(argparse.Action):
    """--version, looking the version up only when asked: importlib.metadata is slow to import."""

    def __call__(self, parser: argparse.ArgumentParser, *_: object) -> None:
        """Print the version and exit."""
        parser.exit(message=f"{parser.prog} {version('dotmod')}\n")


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
    ui.info("symlinks need admin (no Developer Mode), relaunching elevated...")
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
            ui.info("waiting for another dotmod run to finish...")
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
            ui.info("waiting for another dotmod run to finish...")
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _plan(cfg: Config, force: bool = False, adopt: bool = False) -> tuple[Plan, dict[str, Item], dict[str, Module]]:
    modules, notes = resolve(cfg)
    ui.head(f"dotmod · {cfg.profile}", f"{len(modules)} module{'s' * (len(modules) != 1)} · {ui.tilde(cfg.root)}")
    for note in notes:
        ui.row("·", note, "dim")
    items = desired_items(cfg, modules, secrets.decrypt(cfg))
    with_hook = {m.name: m for m in modules if m.hook}
    p = make_plan(cfg, items, {n: hooks.digest(m) for n, m in with_hook.items()}, force, adopt)
    print()
    return p, items, with_hook


def plan(cfg: Config) -> None:
    """Show what apply would do, changing nothing."""
    p = _plan(cfg)[0]
    if p.empty() and not p.conflicts:
        ui.ok("nothing to do")
    print_plan(p)


def apply(cfg: Config, yes: bool, force: bool = False, adopt: bool = False) -> None:
    """Link what's missing, remove what's no longer wanted, run new or changed hooks.

    force relinks/rerenders every file and reruns every hook; adopt takes over foreign files.
    """
    elevate_if_needed()
    p, items, with_hook = _plan(cfg, force, adopt)
    if p.conflicts:
        print_plan(p)
        raise DotmodError("refusing to overwrite files dotmod doesn't manage (see Conflicts)")
    if p.empty():
        apply_files(cfg, p, items)  # only records files already in place
        ui.ok("nothing to do")
        return
    print_plan(p)
    if not yes:
        try:
            answer = input(f"\n{ui.paint('Apply?', 'bold')} [Y/n] ")
        except EOFError:
            answer = "n"  # no tty: never apply unasked
        if answer.strip().lower() not in ("", "y", "yes"):
            sys.exit("aborted")
    print()
    failed = {f"{k} uninstall": v for k, v in hooks.uninstall(cfg, p.hooks_uninstall).items()}
    apply_files(cfg, p, items)
    if p.actions:
        counts: dict[str, int] = {}
        for a in p.actions:
            counts[a.op] = counts.get(a.op, 0) + 1
        words = {"link": "linked", "render": "rendered", "remove": "removed", "adopt": "adopted",
                 "backup": "backed up"}
        ui.ok("files " + ", ".join(f"{n} {words[op]}" for op, n in counts.items()))
    # last, so a failing hook can't skip linking
    failed |= {f"{k} install": v for k, v in
               hooks.install(cfg, [with_hook[n] for n in p.hooks_install]).items()}
    report(failed, "dotmod apply")
    print()
    ui.ok(ui.paint("done", "bold"))


def remove(cfg: Config) -> None:
    """Remove every file and undo every hook dotmod recorded."""
    failed = {f"{k} uninstall": v for k, v in hooks.uninstall(cfg, list(read_state(cfg)["hooks"])).items()}
    n = unlink_all(cfg)
    ui.ok(f"files {n} removed")
    report(failed, "dotmod remove")


def report(failed: dict[str, str], again: str) -> None:
    """List hook notes, then hook failures last, where they're seen, and exit 1 if any."""
    if hooks.NOTES:
        print()
        ui.head("Notes")
        for name, line in hooks.NOTES:
            ui.row("!", f"{name}: {line}", "yellow")
    if failed:
        n = len(failed)
        print()
        ui.fail(ui.paint(f"{n} hook{'s' * (n > 1)} failed", "bold"))
        for what, why in failed.items():
            ui.row(" ", f"{what}: {why}", "red")
        print(f"  fix the hook, then run `{again}` again")
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(prog="dotmod")
    parser.add_argument("--version", action=ShowVersion, nargs=0, help="show the version and exit")
    parser.add_argument("--repo", type=Path, help="dotfiles repo (default: nearest dotmod.toml upwards)")
    parser.add_argument("--profile", help="profile name (default: hostname, else 'default')")
    parser.add_argument("--verbose", "-v", action="store_true", help="show hook output while hooks run")
    sub = parser.add_subparsers(dest="command", required=True)
    pl = sub.add_parser("plan", help="show what apply would change")
    ap = sub.add_parser("apply", help="link enabled modules and run their hooks")
    ap.add_argument("--yes", "-y", action="store_true", help="don't ask for confirmation")
    ap.add_argument("--force", action="store_true", help="relink/rerender every file and rerun every hook")
    ap.add_argument("--adopt", action="store_true",
                    help="take over existing files: move them into the module (copies: keep a .bak)")
    sub.add_parser("init", help="scaffold a dotfiles repo").add_argument("path", type=Path, nargs="?",
                                                                         default=Path.cwd())
    nw = sub.add_parser("new", help="scaffold a module")
    nw.add_argument("module")
    nw.add_argument("--hook", action="store_true", help="add a hook template")
    sub.add_parser("status", help="report drift from what dotmod applied")
    ho = sub.add_parser("hook", help="run one module's hook by hand")
    ho.add_argument("module")
    ho.add_argument("action", choices=["install", "uninstall"])
    sub.add_parser("doctor", help="check age, python and required tools")
    sub.add_parser("remove", help="remove everything dotmod put in $HOME")
    for name in ("enable", "disable"):
        en = sub.add_parser(name, help=f"{name} a module in the current profile")
        en.add_argument("module")
        en.add_argument("--local", action="store_true", help=f"only on this machine, in {LOCAL_NAME}")
    k = sub.add_parser("keys", help="manage the age identity and recipients")
    k.add_argument("action", choices=["init", "show", "add-recipient", "rekey"])
    k.add_argument("recipient", nargs="?", help="age public key (add-recipient)")
    sec = sub.add_parser("secrets", help="manage the encrypted secrets file")
    sec.add_argument("action", choices=["edit", "encrypt", "cat", "pull"])
    sec.add_argument("file", type=Path, nargs="?", help="module file (edit: .age file, default the env secrets)")
    args = parser.parse_args()
    hooks.VERBOSE = args.verbose
    sys.stdout.reconfigure(errors="replace")  # hook output and marks on a non-utf8 console
    try:
        run(args, parser)
    except DotmodError as exc:
        sys.stdout.flush()
        sys.exit(ui.paint(f"error: {exc}", "red"))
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
        if args.local:
            if args.profile:
                raise DotmodError(f"--local doesn't work with --profile, which ignores {LOCAL_NAME}")
            edit_local_modules(cfg, args.module, args.command == "enable")
            ui.ok(f"{args.command}d {args.module} in {LOCAL_NAME}")
            return
        edit_profile_modules(cfg, args.module, args.command == "enable")
        ui.ok(f"{args.command}d {args.module} in profile {cfg.profile}")
        if cfg.local:
            ui.warn(f"no effect on this machine: {LOCAL_NAME} replaces the profile's modules")
        elif args.command == "disable" and args.module in load(args.repo, args.profile).modules:
            ui.warn(f"{args.module} stays enabled: the profile inherits it via extends")
    elif args.command == "new":
        scaffold.new(cfg, args.module, args.hook)
        ui.ok(f"created module {args.module} at {ui.tilde(cfg.modules_dir / args.module)}")
    elif args.command == "status":
        lines = drift(cfg)
        for what, path in lines:
            ui.row("!", ui.tilde(path), "yellow", what, indent=0)
        if lines:
            sys.exit(1)
        ui.ok("clean")
    elif args.command == "hook":
        with state_lock(cfg):
            hook_command(cfg, args.module, args.action)
    elif args.command == "doctor":
        scaffold.doctor(cfg)
    elif args.command == "plan":
        plan(cfg)
    elif args.command == "apply":
        with state_lock(cfg):
            apply(cfg, args.yes, args.force, args.adopt)
    elif args.command == "remove":
        with state_lock(cfg):
            remove(cfg)
    elif args.command == "keys":
        if args.action == "add-recipient":
            if not args.recipient:
                parser.error("add-recipient needs a key")
            keys.add_recipient(cfg, args.recipient)
            ui.ok("recipient added to recipients.txt, run `dotmod keys rekey` to re-encrypt existing files")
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
            ui.ok(f"encrypted {args.file} -> {args.file}.age")


def hook_command(cfg: Config, name: str, action: str) -> None:
    """Run a module's hook by hand, recording it like apply/remove do."""
    mod = load_module(cfg, name)
    if not mod.hook:
        raise DotmodError(f"module {name!r} has no hook")
    if action == "install":
        failed = {f"{name} install": why for why in hooks.install(cfg, [mod]).values()}
    else:
        failed = {f"{name} uninstall": why for why in hooks.uninstall(cfg, [name]).values()}
    report(failed, f"dotmod hook {name} {action}")
