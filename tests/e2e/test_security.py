"""Security-flavored cases: what a hook can reach, what leaks into its environment, and file modes of secrets."""

import shutil
import stat
import uuid
from pathlib import Path

import pytest

from conftest import SANDBOX_MODES
from test_hooks import run_probe


# ---- what a sandboxed hook can reach --------------------------------------------------------------

def test_a_symlink_in_home_does_not_give_a_hook_the_hidden_ssh_dir(env, bwrap):
    env.write(env.home / ".ssh/id", "private-key")
    (env.home / "innocent").symlink_to(env.home / ".ssh/id")
    out = run_probe(env, '(Path.home() / "innocent").read_text()')
    assert out != "private-key" and "private-key" not in out


def test_a_hook_cannot_list_the_hidden_dirs_either(env, bwrap):
    env.write(env.home / ".ssh/id", "k")
    env.write(env.home / ".gnupg/k", "k")
    out = run_probe(env, '[p.name for p in Path.home().iterdir() if p.name in (".ssh", ".gnupg")] + '
                         '[p.name for d in (".ssh", ".gnupg") if (Path.home() / d).is_dir() for p in (Path.home() / d).iterdir()]')
    assert "id" not in out and "'k'" not in out


def test_a_hook_cannot_reach_dotmods_state_or_identity_by_any_path(env, bwrap):
    env.with_keys()
    env.dm("keys", "show")
    own = 'Path.home() / ".local/share/dotmod"'
    probe = (f'[(Path.home() / ".local/share/dotmod/identity.age").exists(), '
             f'(Path("/proc/self/root") / str(Path.home()).lstrip("/") / ".local/share/dotmod/identity.age").exists(), '
             f'list(({own}).iterdir()) if ({own}).is_dir() else []]')
    assert run_probe(env, probe) == "[False, False, []]"


def test_a_hook_cannot_write_through_a_symlink_in_home_to_outside(env, bwrap):
    outside = Path("/var/tmp") / f"dotmod-e2e-{uuid.uuid4().hex}"
    outside.mkdir()
    try:
        (env.home / "out").symlink_to(outside)
        run_probe(env, '(Path.home() / "out" / "pwn").write_text("x") or "wrote"')
        assert not list(outside.iterdir())
    finally:
        shutil.rmtree(outside, ignore_errors=True)


# ---- what a hook's environment holds ----------------------------------------------------------------

@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_decrypted_secrets_and_the_passphrase_never_reach_a_hooks_environment(env, toml):
    env.with_keys({"TOKEN": "s3cret-value-123"})
    src = '''\
import os
from pathlib import Path

OUT = Path.home() / ".cache" / "envdump" / "env"


def install() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(repr(sorted(os.environ.items())))


def uninstall() -> None:
    OUT.unlink(missing_ok=True)
    for d in (OUT.parent, OUT.parent.parent):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
'''
    env.module("m", {".config/app/conf": "t={{TOKEN}}\n"}, hook=src, toml=toml)
    env.use("m")
    env.apply(passphrase=True)
    dump = (env.home / ".cache/envdump/env").read_text()
    assert "s3cret-value-123" not in dump and env.passphrase not in dump


# ---- file modes of secrets ------------------------------------------------------------------------------

def test_secrets_edit_keeps_the_plaintext_temp_file_private(env):
    env.with_keys({"TOKEN": "s3cret"})
    seen = env.root / "seen"
    editor = env.editor(f'import os\nPath({str(seen)!r}).write_text(f"{{path.stat().st_mode & 0o777:o}} {{path.parent.stat().st_mode & 0o777:o}}")')
    env.ok("secrets", "edit", env=editor, passphrase=True)
    file_mode, dir_mode = (int(x, 8) for x in seen.read_text().split())
    assert file_mode & 0o077 == 0, oct(file_mode)
    assert dir_mode & 0o022 == 0 or file_mode & 0o077 == 0


def test_a_rendered_copy_holding_a_secret_is_not_readable_by_others(env):
    env.with_keys({"TOKEN": "s3cret"})
    env.module("m", {".netrc": "password {{TOKEN}}\n"})
    (env.repo / "modules/m/.netrc").chmod(0o644)
    env.use("m")
    env.apply(passphrase=True)
    assert stat.S_IMODE((env.home / ".netrc").stat().st_mode) & 0o077 == 0


def test_a_rendered_copy_keeps_a_stricter_repo_mode(env):
    env.with_keys({"TOKEN": "s3cret"})
    env.module("m", {".netrc": "password {{TOKEN}}\n"})
    (env.repo / "modules/m/.netrc").chmod(0o600)
    env.use("m")
    env.apply(passphrase=True)
    assert stat.S_IMODE((env.home / ".netrc").stat().st_mode) == 0o600
