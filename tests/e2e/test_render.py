SECRETS = {"API_TOKEN": "tok-123", "HOST": "example.org"}
APP = ".config/templated/app.toml"


def rendered(env):
    env.use("templated")
    env.with_keys(SECRETS)
    env.apply(passphrase=True)
    return env.home / APP


def test_secret_files_become_rendered_copies(env):
    f = rendered(env)
    assert not f.is_symlink()
    assert f.read_text() == 'token = "tok-123"\nhost = "example.org"\n'


def test_file_without_a_matching_secret_stays_a_symlink(env):
    rendered(env)
    # lowercase-with-spaces placeholder that is not a known key: kept verbatim, still linked
    v = env.home / ".config/templated/vendored.js"
    assert env.is_link_to_repo(".config/templated/vendored.js", "templated")
    assert "{{ not_a_secret }}" in v.read_text()


def test_placeholders_may_have_inner_spaces(env):
    env.module("sp", {".sp": "a={{ API_TOKEN }}\n"})
    env.use("sp")
    env.with_keys(SECRETS)
    env.apply(passphrase=True)
    assert (env.home / ".sp").read_text() == "a=tok-123\n"


def test_missing_key_is_kept_and_named_in_a_warning(env):
    env.with_keys({"API_TOKEN": "tok-123"})
    env.use("templated")
    r = env.apply(passphrase=True)
    assert r.ok and "HOST" in r.out
    assert (env.home / APP).read_text() == 'token = "tok-123"\nhost = "{{HOST}}"\n'


def test_no_secrets_file_keeps_placeholders_as_links(env):
    env.use("templated")
    r = env.apply()
    assert env.is_link_to_repo(APP, "templated")
    assert "secret" in r.out.lower()


def test_values_are_inserted_verbatim(env):
    nasty = r'p@ss $HOME \n & "q" = x # y'
    env.module("v", {".v": "{{A}}|{{B}}\n"})
    env.use("v")
    env.with_keys({"A": nasty, "B": "k=v=w"})
    env.apply(passphrase=True)
    assert (env.home / ".v").read_text() == f"{nasty}|k=v=w\n"


def test_comments_and_blank_lines_in_the_secrets_file_are_ignored(env):
    env.module("v", {".v": "{{A}}\n"})
    env.use("v")
    env.with_keys()
    (env.repo / "secrets.env.age").write_bytes(env.encrypt(b"# note\n\nA=1\n"))
    env.apply(passphrase=True)
    assert (env.home / ".v").read_text() == "1\n"


def test_plaintext_secrets_exist_only_in_the_rendered_copy(env):
    rendered(env)
    assert env.everything_on_disk(b"tok-123") == []


def test_unchanged_secrets_mean_no_plan_actions(env):
    rendered(env)
    assert env.ok("plan", passphrase=True).plan() == []


def test_rotated_secret_is_rerendered(env):
    f = rendered(env)
    env.set_secrets({**SECRETS, "API_TOKEN": "tok-456"})
    assert env.ok("plan", passphrase=True).has("~render", APP)
    env.apply(passphrase=True)
    assert "tok-456" in f.read_text()


def test_foreign_file_at_a_render_target_is_not_overwritten(env):
    env.write(env.home / APP, "mine\n")
    env.use("templated")
    env.with_keys(SECRETS)
    env.fail("apply", "--yes", passphrase=True)
    assert (env.home / APP).read_text() == "mine\n"


def test_edited_copy_is_kept_unless_confirmed(env):
    f = rendered(env)
    f.write_text("edited by an app\n")
    env.set_secrets({**SECRETS, "API_TOKEN": "tok-456"})
    env.dm("apply", answers=[(r"\[y/N\]", "n")], passphrase=True)
    assert f.read_text() == "edited by an app\n"
    env.apply(passphrase=True)
    assert "tok-456" in f.read_text()


def test_edited_copy_is_reported_by_status(env):
    f = rendered(env)
    f.write_text("edited\n")
    r = env.fail("status", passphrase=True)
    assert APP in r.out


def test_remove_deletes_rendered_copies(env):
    rendered(env)
    env.ok("remove", passphrase=True)
    assert env.tree() == {}


def test_wrong_passphrase_applies_nothing(env):
    env.use("plain", "templated")
    env.with_keys(SECRETS)
    r = env.dm("apply", "--yes", passphrase="wrong horse")
    assert not r.ok
    assert env.everything_on_disk(b"tok-123", skip=()) == []
    assert not (env.home / APP).exists() or b"tok-123" not in (env.home / APP).read_bytes()
