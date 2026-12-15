"""Security-flavored cases: what leaks into a hook's environment, and file modes of secrets."""

import stat


# ---- what a hook's environment holds ----------------------------------------------------------------

def test_decrypted_secrets_and_the_passphrase_never_reach_a_hooks_environment(env):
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
    env.module("m", {".config/app/conf": "t={{TOKEN}}\n"}, hook=src)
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
