"""init, new and doctor: scaffold a repo or module, check the setup."""

import shutil
import subprocess
from pathlib import Path

from dotmod import hooks, keys, secrets
from dotmod.config import CONFIG_NAME, Config, DotmodError, load
from dotmod.facts import Facts
from dotmod.module import resolve

DOTMOD_TOML = """\
[secrets]
file = "secrets.env.age"
recipients = "recipients.txt"

[profiles.default]
modules = ["example"]
"""

HOOK_TEMPLATE = '''\
"""Hook for the {name} module: uninstall() must undo exactly what install() does."""

from pathlib import Path

MARKER = Path.home() / ".config" / "{name}" / "marker"


def install() -> None:
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    MARKER.write_text("installed\\n")


def uninstall() -> None:
    MARKER.unlink(missing_ok=True)
    for d in (MARKER.parent, MARKER.parent.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''


def init(path: Path) -> None:
    """Scaffold a dotfiles repo with an example module and a post-quantum key."""
    root = path.resolve()
    if (root / CONFIG_NAME).exists():
        raise DotmodError(f"{root} already has a {CONFIG_NAME}")
    example = root / "modules" / "example" / ".config" / "example"
    example.mkdir(parents=True)
    (example / "config").write_text("# managed by dotmod\n", encoding="utf-8")
    (root / CONFIG_NAME).write_text(DOTMOD_TOML, encoding="utf-8")
    (root / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    cfg = load(root, "default")
    if not cfg.identity.exists():
        keys.init(cfg)
    if (root / ".git").exists():
        with (root / ".gitattributes").open("a", encoding="utf-8") as f:
            f.write("*.age diff=age\n")
        subprocess.run(["git", "-C", str(root), "config", "--local", "diff.age.textconv",
                        "dotmod secrets cat"], check=True)
    print(f"initialized {root}")


def new(cfg: Config, name: str, hook: bool) -> None:
    """Scaffold modules/<name> with a module.toml and optionally a hook template."""
    mod = cfg.modules_dir / name
    if mod.exists():
        raise DotmodError(f"module {name!r} already exists")
    mod.mkdir(parents=True)
    (mod / "module.toml").write_text(f'description = "{name}"\n', encoding="utf-8")
    if hook:
        (mod / "_hook.py").write_text(HOOK_TEMPLATE.format(name=name), encoding="utf-8")


def doctor(cfg: Config, facts: Facts) -> None:
    """Report the age binary and missing required tools; exit 1 on errors."""
    try:
        age = secrets.age_bin()
    except SystemExit as exc:
        raise DotmodError(str(exc).removeprefix("!!! ")) from None
    print(f"age: {age} ({subprocess.run([age, '--version'], capture_output=True, text=True).stdout.strip()})")
    if cfg.classic:
        print("warning: repo uses classic (non post-quantum) recipients")
    if not hooks.sandbox_ok():
        print(f"warning: bwrap sandbox unavailable ({hooks.sandbox_problem()}), hooks run with the tracing fallback")
    modules, _ = resolve(cfg, facts)
    bad = False
    for mod in modules:
        for tool in mod.meta.get("requires", []):
            if not shutil.which(tool):
                print(f"warning: module {mod.name} requires {tool}, not found")
        for folder in mod.hooks:
            opts = hooks.options(mod)
            if opts["live"]:
                print(f"warning: hook {folder} is live (unverified: not sandboxed or round-trip checked)")
            elif hooks.sandbox_ok():
                bad |= not hooks.check(cfg, folder, facts.env(), opts)
    if bad:
        raise DotmodError("hook round-trip check failed")
