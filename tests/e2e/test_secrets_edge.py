"""Secrets and templates as people really write them: other template syntaxes, awkward values, CRLF, removed keys."""

import pytest


def deployed(env, rel: str = ".config/app/conf") -> str:
    return (env.home / rel).read_text()


def one(env, content: str, secrets: dict[str, str] | None = None, name: str = "m") -> None:
    env.with_keys(secrets or {"TOKEN": "s3cret"})
    env.module(name, {".config/app/conf": content})
    env.use(name)


# ---- text that looks like a template but is not ------------------------------------------------------

FOREIGN_TEMPLATES = [
    "image: {{ .Values.image.tag }}\n",                 # helm
    "Hello {{ user.name | upper }}\n",                  # jinja
    "run: echo ${{ secrets.GH_TOKEN }}\n",              # github actions
    "const s = `{{ not-a-key }}`;\n",                   # js
    "{% if x %}{{ y }}{% endif %}\n",                   # jinja blocks
    "{{TOKEN_}} {{ 1ABC }} {{}} {{ }}\n",               # nearly-keys
    "{{{ triple }}}\n",                                 # mustache
]


@pytest.mark.parametrize("content", FOREIGN_TEMPLATES)
def test_foreign_template_syntax_is_left_alone_and_stays_a_link(env, content):
    one(env, content)
    env.apply(passphrase=True)
    assert deployed(env) == content
    assert env.is_link_to_repo(".config/app/conf", "m")


def test_a_foreign_template_next_to_a_real_placeholder_only_fills_the_real_one(env):
    one(env, "{{ .Values.x }} token={{TOKEN}} {{ other | f }}\n")
    env.apply(passphrase=True)
    assert deployed(env) == "{{ .Values.x }} token=s3cret {{ other | f }}\n"


# ---- awkward secret values ---------------------------------------------------------------------------

VALUES = {
    "equals": "a=b=c",
    "hash": "pa#ss",
    "quotes": 'say "hi" and \'bye\'',
    "backslash": r"C:\Users\x\1 \g<0>",
    "dollar": "$HOME ${X} $1",
    "unicode": "пароль-✓",
    "braces": "{{OTHER}}",
    "spaces-inside": "two  spaces",
}


@pytest.mark.parametrize("key,value", VALUES.items())
def test_secret_values_arrive_byte_for_byte(env, key, value):
    k = "K_" + key.upper().replace("-", "_")
    one(env, f"v=[{{{{{k}}}}}]\n", {k: value, "OTHER": "must-not-be-used"})
    env.apply(passphrase=True)
    assert deployed(env) == f"v=[{value}]\n"


def test_a_value_that_looks_like_a_placeholder_is_not_expanded_again(env):
    one(env, "{{A}}\n", {"A": "{{B}}", "B": "second-pass"})
    env.apply(passphrase=True)
    assert deployed(env) == "{{B}}\n"


def test_an_empty_value_renders_as_nothing(env):
    one(env, "x={{EMPTY}}|\n", {"EMPTY": ""})
    r = env.apply(passphrase=True)
    assert deployed(env) == "x=|\n", r.out


def test_placeholders_at_file_edges_adjacent_and_repeated(env):
    one(env, "{{TOKEN}}{{TOKEN}} {{ TOKEN }}\n{{TOKEN}}", {"TOKEN": "t"})
    env.apply(passphrase=True)
    assert deployed(env) == "tt t\nt"


def test_a_utf8_bom_file_keeps_its_bom(env):
    one(env, "\ufeffkey={{TOKEN}}\n")
    env.apply(passphrase=True)
    assert (env.home / ".config/app/conf").read_bytes() == b"\xef\xbb\xbfkey=s3cret\n"


# ---- windows line endings (git autocrlf) -------------------------------------------------------------

def test_a_crlf_secrets_file_gives_values_without_carriage_returns(env):
    one(env, "t={{TOKEN}}\n")
    env.write(env.repo / "secrets.env.age", env.encrypt(b"TOKEN=s3cret\r\nOTHER=x\r\n"))
    env.apply(passphrase=True)
    assert deployed(env) == "t=s3cret\n"


def test_condition_blocks_in_a_crlf_file_render_and_keep_crlf(env):
    text = '{{if os == "linux"}}\r\nlinux\r\n{{else}}\r\nother\r\n{{end}}\r\nalways\r\n'
    env.module("m", {".config/app/conf": text})
    env.use("m")
    r = env.apply()
    assert r.ok, r.out
    assert (env.home / ".config/app/conf").read_bytes() == b"linux\r\nalways\r\n"


def test_a_placeholder_in_a_crlf_file_keeps_the_line_endings(env):
    one(env, "a={{TOKEN}}\r\nb=1\r\n")
    env.apply(passphrase=True)
    assert (env.home / ".config/app/conf").read_bytes() == b"a=s3cret\r\nb=1\r\n"


# ---- secrets that go away or change -------------------------------------------------------------------

def test_a_removed_secret_stops_being_deployed(env):
    one(env, "t={{TOKEN}}\n")
    env.apply(passphrase=True)
    assert deployed(env) == "t=s3cret\n"
    env.set_secrets({"UNRELATED": "x"})
    r = env.apply(passphrase=True)
    assert r.ok
    assert "s3cret" not in deployed(env)
    env.ok("remove", passphrase=True)
    assert env.tree() == {}


def test_one_removed_key_among_several_keeps_its_placeholder_and_warns(env):
    one(env, "a={{A}} b={{B}}\n", {"A": "1", "B": "2"})
    env.apply(passphrase=True)
    env.set_secrets({"A": "1"})
    r = env.apply(passphrase=True)
    assert deployed(env) == "a=1 b={{B}}\n" and "B" in r.out


def test_a_secret_added_later_turns_a_link_into_a_rendered_copy(env):
    one(env, "t={{TOKEN}}\n", {"OTHER": "x"})
    env.apply(passphrase=True)
    assert env.is_link_to_repo(".config/app/conf", "m")
    env.set_secrets({"TOKEN": "now-here"})
    env.apply(passphrase=True)
    assert deployed(env) == "t=now-here\n" and not (env.home / ".config/app/conf").is_symlink()
    env.ok("remove", passphrase=True)
    assert env.tree() == {}


def test_secrets_file_with_a_malformed_line_does_not_crash_dotmod(env):
    one(env, "t={{TOKEN}}\n")
    env.write(env.repo / "secrets.env.age", env.encrypt(b"TOKEN=ok\nthis line has no equals sign\n=novalue-key\n"))
    r = env.dm("apply", "--yes", passphrase=True)
    assert "Traceback" not in r.out
    if r.ok:
        assert deployed(env) == "t=ok\n"


def test_duplicate_keys_in_the_secrets_file_take_the_last_value(env):
    one(env, "t={{TOKEN}}\n")
    env.write(env.repo / "secrets.env.age", env.encrypt(b"TOKEN=first\nTOKEN=second\n"))
    env.apply(passphrase=True)
    assert deployed(env) == "t=second\n"


# ---- keys and identities ---------------------------------------------------------------------------------

def test_identity_with_loose_permissions_does_not_crash_dotmod(env):
    one(env, "t={{TOKEN}}\n")
    (env.home / ".local/share/dotmod/identity.age").chmod(0o644)
    r = env.dm("apply", "--yes", passphrase=True)
    assert "Traceback" not in r.out


def test_a_second_machine_with_a_backup_identity_can_decrypt_after_rekey(env):
    one(env, "t={{TOKEN}}\n")
    key, recipient = env.new_identity()
    env.ok("keys", "add-recipient", recipient)
    env.ok("keys", "rekey", passphrase=True)
    out = env.age_decrypt(key, (env.repo / "secrets.env.age").read_bytes())
    assert out.returncode == 0 and b"TOKEN=s3cret" in out.stdout
