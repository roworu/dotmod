"""init, new and doctor: scaffold a repo or module, check the setup."""

lazy import shutil
lazy import subprocess
lazy from pathlib import Path

lazy from dotmod import hooks, keys, secrets, ui
lazy from dotmod.config import CONFIG_NAME, LOCAL_NAME, Config, DotmodError, load
lazy from dotmod.module import resolve

DOTMOD_TOML = """\
[secrets]
file = "secrets.env.age"
recipients = "recipients.txt"

[profiles.default]
modules = ["example"]
"""

HOOK_TEMPLATE = '''\
"""Hook for the {name} module: dotmod reruns install() when this file changes, so keep both
functions safe to run again. uninstall() is optional."""

from pathlib import Path

MARKER = Path.home() / ".config" / "{name}" / "marker"


def install() -> None:
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    MARKER.write_text("installed\\n")


def uninstall() -> None:
    MARKER.unlink(missing_ok=True)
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
    (root / ".gitignore").write_text(f"__pycache__/\n{LOCAL_NAME}\n", encoding="utf-8")
    cfg = load(root, "default")
    if not cfg.identity.exists():
        keys.init(cfg)
    if (root / ".git").exists():
        with (root / ".gitattributes").open("a", encoding="utf-8") as f:
            f.write("*.age diff=age\n")
        subprocess.run(["git", "-C", str(root), "config", "--local", "diff.age.textconv",
                        "dotmod secrets cat"], check=True)
    ui.ok(f"initialized {root}")


def new(cfg: Config, name: str, hook: bool) -> None:
    """Scaffold modules/<name> with a module.toml and optionally a hook template."""
    mod = cfg.modules_dir / name
    if mod.exists():
        raise DotmodError(f"module {name!r} already exists")
    mod.mkdir(parents=True)
    (mod / "module.toml").write_text(f'description = "{name}"\n', encoding="utf-8")
    if hook:
        (mod / "_hook.py").write_text(HOOK_TEMPLATE.format(name=name), encoding="utf-8")


def doctor(cfg: Config) -> None:
    """Report the age binary, python for hooks and missing required tools; exit 1 on errors."""
    age = secrets.age_bin()
    ver = subprocess.run([age, "--version"], capture_output=True, text=True).stdout.strip()
    ui.ok(f"age {ver}  {ui.paint(age, 'dim')}")
    if cfg.classic:
        ui.warn("repo uses classic (non post-quantum) recipients")
    modules, notes = resolve(cfg)
    ui.ok(f"profile {cfg.profile}: {len(modules)} module{'s' * (len(modules) != 1)}")
    for note in notes:
        ui.row("·", note, "dim", indent=0)
    if any(m.hook for m in modules):
        ui.ok(f"python for hooks  {ui.paint(hooks.python(), 'dim')}")
    for mod in modules:
        for tool in mod.meta.get("requires", []):
            if not shutil.which(tool):
                ui.warn(f"{mod.name} requires {tool}, not found")
