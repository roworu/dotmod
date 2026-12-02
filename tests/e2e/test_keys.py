import re

PQ = re.compile(r"age1pq1[0-9a-z]+")


def recipients(env) -> list[str]:
    return [l for l in (env.repo / "recipients.txt").read_text().splitlines() if l and not l.startswith("#")]


def test_keys_init_creates_a_protected_pq_identity(env):
    r = env.ok("keys", "init")
    ident = env.home / ".local/share/dotmod/identity.age"
    data = ident.read_bytes()
    assert data.startswith(b"age-encryption.org/"), "identity is passphrase-encrypted"
    assert b"AGE-SECRET-KEY" not in data
    assert len(recipients(env)) == 1 and PQ.fullmatch(recipients(env)[0])
    assert re.search(r"passphrase:\s*\S+", r.out) and "password manager" in r.out
    assert "AGE-SECRET-KEY" not in r.out


def test_keys_init_prints_the_passphrase_only_once(env):
    env.ok("keys", "init")
    r = env.ok("keys", "show")
    assert "passphrase" not in r.out.lower()


def test_keys_init_never_overwrites_an_identity(env):
    env.with_keys()
    ident = env.home / ".local/share/dotmod/identity.age"
    before = ident.read_bytes()
    env.fail("keys", "init")
    assert ident.read_bytes() == before


def test_keys_show_lists_recipients_not_secrets(env):
    env.with_keys()
    r = env.ok("keys", "show")
    assert recipients(env)[0] in r.out and "SECRET" not in r.out


def test_add_recipient_appends_a_valid_key(env):
    env.with_keys()
    _, pub = env.new_identity()
    env.ok("keys", "add-recipient", pub)
    assert pub in recipients(env) and len(recipients(env)) == 2


def test_add_recipient_twice_adds_one_line(env):
    env.with_keys()
    _, pub = env.new_identity()
    env.ok("keys", "add-recipient", pub)
    env.ok("keys", "add-recipient", pub)
    assert recipients(env).count(pub) == 1


def test_add_recipient_rejects_garbage(env):
    env.with_keys()
    before = (env.repo / "recipients.txt").read_text()
    env.fail("keys", "add-recipient", "not-a-key")
    assert (env.repo / "recipients.txt").read_text() == before


def test_classic_recipient_is_refused_in_a_pq_repo(env):
    env.with_keys()
    before = (env.repo / "recipients.txt").read_text()
    key = env.root / "classic.key"
    env.run("age-keygen", "-pq=false", "-o", str(key))
    r = env.fail("keys", "add-recipient", env.run("age-keygen", "-y", str(key)).stdout.strip())
    assert "classic" in r.out
    assert (env.repo / "recipients.txt").read_text() == before


def test_classic_mode_accepts_classic_recipients_and_doctor_warns(env, tmp_path):
    env.with_keys()
    text = (env.repo / "dotmod.toml").read_text().replace('recipients = "recipients.txt"',
                                                          'recipients = "recipients.txt"\nclassic = true')
    (env.repo / "dotmod.toml").write_text(text)
    (env.repo / "recipients.txt").write_text("")
    key = tmp_path / "classic.key"
    env.run("age-keygen", "-pq=false", "-o", str(key))
    pub = env.run("age-keygen", "-y", str(key)).stdout.strip()
    env.ok("keys", "add-recipient", pub)
    assert pub in recipients(env)
    assert "classic" in env.ok("doctor").out.lower()


def test_rekey_adds_a_backup_key_to_every_age_file(env):
    env.with_keys({"K": "v"})
    env.module("m", {".bin.age": env.encrypt(b"\0\xff binary \x00")})
    backup, pub = env.new_identity()
    env.ok("keys", "add-recipient", pub)
    env.ok("keys", "rekey", passphrase=True)
    assert env.age_decrypt(backup, (env.repo / "secrets.env.age").read_bytes()).stdout == b"K=v\n"
    assert env.age_decrypt(backup, (env.repo / "modules/m/.bin.age").read_bytes()).stdout == b"\0\xff binary \x00"


def test_rekey_after_removing_a_recipient_locks_that_key_out(env):
    env.with_keys({"K": "v"})
    backup, pub = env.new_identity()
    env.ok("keys", "add-recipient", pub)
    env.ok("keys", "rekey", passphrase=True)
    kept = [l for l in (env.repo / "recipients.txt").read_text().splitlines() if l != pub]
    (env.repo / "recipients.txt").write_text("\n".join(kept) + "\n")
    env.ok("keys", "rekey", passphrase=True)
    assert env.age_decrypt(backup, (env.repo / "secrets.env.age").read_bytes()).returncode != 0
    env.use("plain")
    env.ok("plan", passphrase=True)


def test_rekey_keeps_apply_working(env):
    env.with_keys({"API_TOKEN": "tok", "HOST": "h"})
    env.use("templated")
    _, pub = env.new_identity()
    env.ok("keys", "add-recipient", pub)
    env.ok("keys", "rekey", passphrase=True)
    env.apply(passphrase=True)
    assert "tok" in (env.home / ".config/templated/app.toml").read_text()


def test_old_age_on_path_is_a_hard_stop_with_install_hints(env):
    """Needs a source install: a wheel's bundled age would be preferred over PATH."""
    env.with_keys({"K": "v"})
    fake = env.bin / "age"
    fake.write_text('#!/bin/sh\n[ "$1" = "--version" ] && echo "v1.1.1" && exit 0\nexit 1\n')
    fake.chmod(0o755)
    shim = env.root / "emptybin"
    shim.mkdir()
    (shim / "age").symlink_to(fake)
    r = env.fail("keys", "rekey", env={"PATH": str(shim)})
    assert "age" in r.out and ("install" in r.out.lower() or "1.3" in r.out)


def test_doctor_reports_which_age_is_used(env):
    r = env.ok("doctor")
    assert "age" in r.out and re.search(r"\d+\.\d+", r.out)
