import stat

import pexpect
from conftest import PASS_RE

SECRETS = {"HOMELAB_HOST": "10.0.0.7"}
CONFIG = ".ssh/config"


def setup_age_module(env, body: bytes = b"Host {{HOMELAB_HOST}}\n  User admin\n"):
    env.module("sshenc", {f"{CONFIG}.age": b""})
    env.use("sshenc")
    env.with_keys(SECRETS)
    (env.repo / f"modules/sshenc/{CONFIG}.age").write_bytes(env.encrypt(body))


def test_age_file_is_deployed_decrypted_with_the_suffix_stripped_and_0600(env):
    setup_age_module(env)
    env.apply(passphrase=True)
    f = env.home / CONFIG
    assert not f.is_symlink() and f.read_text() == "Host 10.0.0.7\n  User admin\n"
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert not any(p.endswith(".age") for p in env.tree())


def test_plaintext_of_age_files_never_reaches_repo_or_state(env):
    setup_age_module(env, b"Host topsecret-host\n")
    env.apply(passphrase=True)
    assert env.everything_on_disk(b"topsecret-host") == []


def test_binary_age_files_roundtrip_untouched(env):
    blob = bytes(range(256)) + b"{{HOMELAB_HOST}}"
    setup_age_module(env, blob)
    env.apply(passphrase=True)
    assert (env.home / CONFIG).read_bytes() == blob


def test_remove_deletes_the_decrypted_copy(env):
    setup_age_module(env)
    env.apply(passphrase=True)
    env.ok("remove", passphrase=True)
    assert env.tree() == {}


def test_rotating_the_age_file_rerenders_it(env):
    setup_age_module(env)
    env.apply(passphrase=True)
    (env.repo / f"modules/sshenc/{CONFIG}.age").write_bytes(env.encrypt(b"new\n"))
    assert env.ok("plan", passphrase=True).has("~render", CONFIG)
    env.apply(passphrase=True)
    assert (env.home / CONFIG).read_text() == "new\n"


def test_secrets_encrypt_replaces_the_plaintext_with_ciphertext(env):
    env.with_keys()
    f = env.write(env.repo / "modules/m/.token", "hunter2\n")
    env.ok("secrets", "encrypt", str(f), passphrase=True)
    assert not f.exists()
    enc = env.repo / "modules/m/.token.age"
    assert enc.is_file() and b"hunter2" not in enc.read_bytes()
    assert env.ok("secrets", "cat", str(enc), passphrase=True).out.strip().splitlines()[-1] == "hunter2"


def test_secrets_cat_needs_the_right_passphrase(env):
    setup_age_module(env)
    r = env.dm("secrets", "cat", str(env.repo / f"modules/sshenc/{CONFIG}.age"), passphrase="nope")
    assert not r.ok and "User admin" not in r.out


def test_secrets_edit_reencrypts_and_leaves_no_plaintext_temp(env):
    setup_age_module(env, b"old\n")
    enc = env.repo / f"modules/sshenc/{CONFIG}.age"
    ed = env.editor('path.write_text("edited\\n")')
    env.ok("secrets", "edit", str(enc), passphrase=True, env=ed)
    assert env.ok("secrets", "cat", str(enc), passphrase=True).out.strip().splitlines()[-1] == "edited"
    assert list(env.tmp.rglob("*")) == []


def test_secrets_edit_with_a_failing_editor_changes_nothing(env):
    setup_age_module(env, b"old\n")
    enc = env.repo / f"modules/sshenc/{CONFIG}.age"
    before = enc.read_bytes()
    ed = env.editor('path.write_text("half")\nsys.exit(1)')
    env.fail("secrets", "edit", str(enc), passphrase=True, env=ed)
    assert enc.read_bytes() == before and list(env.tmp.rglob("*")) == []


def test_secrets_edit_without_a_file_edits_the_env_secrets(env):
    env.use("templated")
    env.with_keys(SECRETS)
    ed = env.editor('path.write_text("API_TOKEN=fresh\\nHOST=h\\n")')
    env.ok("secrets", "edit", passphrase=True, env=ed)
    env.apply(passphrase=True)
    assert "fresh" in (env.home / ".config/templated/app.toml").read_text()


def test_secrets_edit_without_changes_keeps_the_file_and_edits_keep_comments(env):
    env.use("templated")
    env.with_keys(SECRETS)
    f = env.repo / "secrets.env.age"
    env.ok("secrets", "edit", passphrase=True, env=env.editor('path.write_text("# note\\n\\nAPI_TOKEN=a\\n")'))
    before = f.read_bytes()
    r = env.ok("secrets", "edit", passphrase=True, env=env.editor("pass"))
    assert "no changes" in r.out and f.read_bytes() == before
    env.ok("secrets", "edit", passphrase=True,
           env=env.editor('path.write_text(path.read_text().replace("=a", "=b"))'))
    assert env.ok("secrets", "cat", str(f), passphrase=True).out.endswith("# note\n\nAPI_TOKEN=b\n")


def test_drift_in_a_decrypted_copy_is_reported_and_not_clobbered_silently(env):
    setup_age_module(env)
    env.apply(passphrase=True)
    f = env.home / CONFIG
    f.write_text(f.read_text() + "Host added-by-ssh-keygen\n")
    assert CONFIG in env.fail("status", passphrase=True).out
    env.dm("apply", answers=[(r"\[y/N\]", "n")], passphrase=True)
    assert "added-by-ssh-keygen" in f.read_text()


def test_pull_takes_an_edited_copy_back_into_the_repo(env):
    setup_age_module(env)
    env.apply(passphrase=True)
    f = env.home / CONFIG
    f.write_text("Host 10.0.0.7\n  User root\n")
    env.ok("secrets", "pull", str(f), passphrase=True)
    enc = env.repo / f"modules/sshenc/{CONFIG}.age"
    assert "User root" in env.ok("secrets", "cat", str(enc), passphrase=True).out
    assert env.ok("status", passphrase=True).ok
    assert env.ok("plan", passphrase=True).plan() == []


def test_pull_puts_placeholders_back_for_secret_values(env):
    """The pulled file must keep {{KEY}} where the value came from the secrets file."""
    setup_age_module(env)
    env.apply(passphrase=True)
    f = env.home / CONFIG
    f.write_text("Host 10.0.0.7\n  User root\n")
    env.ok("secrets", "pull", str(f), passphrase=True)
    enc = env.repo / f"modules/sshenc/{CONFIG}.age"
    assert "{{HOMELAB_HOST}}" in env.ok("secrets", "cat", str(enc), passphrase=True).out


def test_pull_of_an_unmanaged_path_fails(env):
    setup_age_module(env)
    env.apply(passphrase=True)
    other = env.write(env.home / "other", "x")
    env.fail("secrets", "pull", str(other), passphrase=True)


def test_git_diff_shows_decrypted_text_for_age_files(env):
    env.git_init()
    env.run("git", "config", "--local", "diff.age.textconv", f"{env.exe} secrets cat")
    (env.repo / ".gitattributes").write_text("*.age diff=age\n")
    setup_age_module(env, b"line one\n")
    enc = env.repo / f"modules/sshenc/{CONFIG}.age"
    env.run("git", "add", "-A")
    env.run("git", "commit", "-qm", "x")
    ed = env.editor('path.write_text("line two\\n")')
    env.ok("secrets", "edit", str(enc), passphrase=True, env=ed)
    out = _git_diff(env)
    assert "-line one" in out and "+line two" in out


def _git_diff(env) -> str:
    """git diff on a tty, so age can ask for the passphrase."""
    child = pexpect.spawn("git", ["diff"], env={**env.vars, "GIT_CONFIG_GLOBAL": "/dev/null"},
                          cwd=str(env.repo), encoding="utf-8", timeout=60)
    out = ""
    while True:
        i = child.expect([PASS_RE, pexpect.EOF])
        out += child.before
        if i == 1:
            return out
        child.sendline(env.passphrase)


def test_age_file_without_an_identity_fails_clearly(env):
    setup_age_module(env)
    (env.home / ".local/share/dotmod/identity.age").unlink()
    r = env.fail("apply", "--yes")
    assert "identity" in r.out.lower()
    assert not (env.home / CONFIG).exists()
