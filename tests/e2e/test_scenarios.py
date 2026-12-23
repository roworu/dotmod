"""Whole-repo scenarios, shaped like a real dotfiles repo: whole-file secrets, placeholders, per-os files and
hooks, _data/, notes, every_apply, profiles, needs, a local module list, and the full lifecycle around them."""

import shutil
import stat
import sys

import pytest

HERE = "macos" if sys.platform == "darwin" else "linux"
OTHER = "linux" if HERE == "macos" else "macos"
SECRETS = {"EMAIL": "me@example.org", "TOKEN": "tok-42"}

FIREFOX_HOOK = """\
import os
from pathlib import Path

DATA = Path(os.environ["DOTMOD_MODULE_DIR"]) / "_data"
PROFILE = Path.home() / ".mozilla" / "firefox" / "p"


def install():
    PROFILE.mkdir(parents=True, exist_ok=True)
    (PROFILE / "user.js").write_text((DATA / "user.js").read_text())


def uninstall():
    (PROFILE / "user.js").unlink(missing_ok=True)
    for d in (PROFILE, PROFILE.parent, PROFILE.parent.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
"""

ZSH_HOOK = """\
install() {
    mkdir -p ~/.zsh
    echo run >> ~/.zsh/runs
    echo zsh >> ~/.order
    echo "zsh is not your login shell: run chsh" >> "$DOTMOD_NOTES"
}

uninstall() {
    rm -rf ~/.zsh
    rm -f ~/.order
}
"""

AI_HOOK = """\
install() {
    mkdir -p ~/.local/share/ai
    echo "$DOTMOD_PROFILE" > ~/.local/share/ai/built-for
    echo ai >> ~/.order
}

uninstall() {
    rm -rf ~/.local/share/ai
}
"""


@pytest.fixture
def dotfiles(env):
    """A repo like a real one; `box` is the machine that also gets local_ai."""
    shutil.rmtree(env.repo / "modules")  # not the fixture's modules: only these
    (env.repo / "dotmod.toml").write_text("""\
[secrets]
file = "secrets.env.age"
recipients = "recipients.txt"

[profiles.default]
modules = ["git", "ssh", "zsh", "scripts", "firefox", "colima", "local_ai"]

[profiles.box]
extends = "default"
""")
    env.module(
        "git",
        {
            ".gitconfig.age": b"",
            f"_{HERE}/.gitconfig.age": b"",
            ".gitconfig-work.age": b"",
            ".gitignore-global": "*.swp\n",
        },
        toml=f'[module]\ndescription = "git"\n[deps]\ntools = ["git"]\n'
        f'[os.{HERE}.files]\nexclude = [".gitconfig-work.age"]\n',
    )
    env.module("ssh", {".ssh/config.age": b"", ".ssh/keys/home_key.age": b""})
    env.module(
        "zsh",
        {
            ".zshrc": "alias ll='ls -l'\n",
            ".zshenv": "export EMAIL={{EMAIL}}\n",
            "_hook.sh": ZSH_HOOK,
        },
        toml="[hook]\nevery_apply = true\n",
    )
    env.module(
        "scripts", {".local/bin/_hello": "#!/bin/sh\necho hello\n", "README.md": "docs"}
    )
    (env.repo / "modules/scripts/.local/bin/_hello").chmod(0o755)
    env.module(
        "firefox",
        {"_data/user.js": 'user_pref("a", 1);\n', ".local/share/ff/pinned.js.age": b""},
        hook=FIREFOX_HOOK,
    )
    env.module(
        "colima",
        {f"_{OTHER}/.colima/colima.yaml": "cpu: 4\n"},
        toml=f'[module]\nos = ["{OTHER}"]\n',
    )
    env.module(
        "local_ai",
        {
            f"_{HERE}/_hook.sh": AI_HOOK,
            f"_{OTHER}/_hook.sh": "install() { false; }\n",
            f"_{HERE}/.local/bin/local-ai": "#!/bin/sh\n",
        },
        toml='[module]\nprofiles = ["box"]\n[deps]\nmodules = ["zsh"]\n'
        f'[os.{HERE}.deps]\ntools = ["no-such-cmake-xyz"]\n',
    )
    env.with_keys(SECRETS)
    for rel, body in {
        "git/.gitconfig.age": b"[user]\n  name = common\n",
        f"git/_{HERE}/.gitconfig.age": b"[user]\n  name = here\n",
        "git/.gitconfig-work.age": b"[user]\n  name = work\n",
        "ssh/.ssh/config.age": b"Host home\n  IdentityFile ~/.ssh/keys/home_key\n",
        "ssh/.ssh/keys/home_key.age": b"-----BEGIN KEY-----\nsecret\n",
        "firefox/.local/share/ff/pinned.js.age": b'user_pref("pinned", true);\n',
    }.items():
        (env.repo / "modules" / rel).write_bytes(env.encrypt(body))
    env.profile_name = "box"
    return env


def files(env) -> list[str]:
    return sorted(p for p, kind in env.tree().items() if kind != "dir")


def test_first_apply_on_a_new_machine(dotfiles):
    env = dotfiles
    r = env.apply(passphrase=True)
    assert r.ok, r.out
    home = env.home
    assert (
        home / ".gitconfig"
    ).read_text() == "[user]\n  name = here\n"  # the os file wins
    assert not (
        home / ".gitconfig-work"
    ).exists()  # excluded on this os by its repo name
    assert (home / ".gitignore-global").is_symlink()
    for rel in (
        ".ssh/config",
        ".ssh/keys/home_key",
        ".local/share/ff/pinned.js",
        ".gitconfig",
    ):
        assert stat.S_IMODE((home / rel).stat().st_mode) == 0o600, rel
    assert (home / ".zshenv").read_text() == "export EMAIL=me@example.org\n" and not (
        home / ".zshenv"
    ).is_symlink()
    assert (home / ".zshrc").is_symlink() and not (home / "README.md").exists()
    assert (home / ".local/bin/_hello").stat().st_mode & 0o111
    assert (home / ".mozilla/firefox/p/user.js").read_text() == 'user_pref("a", 1);\n'
    assert (home / ".local/share/ai/built-for").read_text() == "box\n"
    assert (home / ".order").read_text().split() == ["zsh", "ai"]  # local_ai needs zsh
    assert (
        f"colima skipped: only for {OTHER}" in r.out and not (home / ".colima").exists()
    )
    assert "local_ai requires no-such-cmake-xyz" in r.out
    assert "zsh: zsh is not your login shell: run chsh" in r.out[r.out.index("Notes") :]
    assert not env.everything_on_disk(b"me@example.org") and not env.everything_on_disk(
        b"secret\n"
    )


def test_daily_apply_reruns_only_the_every_apply_hook(dotfiles):
    env = dotfiles
    env.apply(passphrase=True)
    assert env.ok("status", passphrase=True).ok
    r = env.dm("apply", passphrase=True, answers=[(r"Apply\?", "n")])
    assert r.ok and "Apply?" not in r.out
    assert (env.home / ".zsh/runs").read_text().count("run") == 2
    assert (env.home / ".order").read_text().split() == ["zsh", "ai", "zsh"]


def test_edits_reach_home_the_right_way(dotfiles):
    env = dotfiles
    env.apply(passphrase=True)
    env.write(
        env.repo / "modules/zsh/.zshrc", "alias la='ls -a'\n"
    )  # a link: live at once
    assert (env.home / ".zshrc").read_text() == "alias la='ls -a'\n"
    env.write(
        env.repo / "modules/firefox/_data/user.js", 'user_pref("a", 2);\n'
    )  # _data: reruns the hook
    env.set_secrets(
        {**SECRETS, "EMAIL": "new@example.org"}
    )  # a secret: rerenders the copy
    plan = env.dm("plan", passphrase=True)
    assert plan.has("hook", "firefox install") and plan.has("~render", ".zshenv")
    env.apply(passphrase=True)
    assert (
        env.home / ".mozilla/firefox/p/user.js"
    ).read_text() == 'user_pref("a", 2);\n'
    assert (env.home / ".zshenv").read_text() == "export EMAIL=new@example.org\n"


def test_another_machine_without_the_box_profile(dotfiles):
    env = dotfiles
    r = env.apply(passphrase=True, profile="default")
    assert "local_ai skipped: only for profile box" in r.out
    assert (
        not (env.home / ".local/share/ai").exists()
        and not (env.home / ".local/bin/local-ai").exists()
    )
    assert (env.home / ".order").read_text().split() == ["zsh"]


def test_a_local_list_trims_one_machine_and_undoes_the_rest(dotfiles):
    env = dotfiles
    env.apply(passphrase=True)
    (env.repo / "dotmod.local.toml").write_text('modules = ["git", "zsh"]\n')
    r = env.apply(passphrase=True, profile=None)
    assert r.ok and "modules from dotmod.local.toml" in r.out
    assert (
        not (env.home / ".mozilla").exists()
        and not (env.home / ".local/share/ai").exists()
    )
    assert (
        not (env.home / ".ssh").exists()
        and (env.home / ".gitconfig").exists()
        and (env.home / ".zshrc").exists()
    )


def test_remove_leaves_home_as_it_was(dotfiles):
    env = dotfiles
    env.write(env.home / ".config/keep/mine", "user file")
    before = files(env)
    env.apply(passphrase=True)
    r = env.ok("remove", passphrase=True)
    assert files(env) == before and "Traceback" not in r.out
    assert env.ok("remove", passphrase=True).ok  # again: nothing left to do


def test_a_moved_repo_keeps_working(dotfiles, tmp_path):
    env = dotfiles
    env.apply(passphrase=True)
    moved = tmp_path / "elsewhere"
    env.repo.rename(moved)
    env.repo = moved
    r = env.apply(passphrase=True)
    assert (
        r.ok
        and (env.home / ".zshrc").resolve() == (moved / "modules/zsh/.zshrc").resolve()
    )
