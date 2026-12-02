import pytest


def render(env, text: str, *args: str) -> str:
    env.module("c", {".c": text})
    env.use("c")
    env.apply(*args)
    return (env.home / ".c").read_text()


def test_ssh_fixture_on_linux_without_a_direct_connection(env):
    env.use("ssh")
    env.with_keys({"HOMELAB_HOST": "10.0.0.7"})
    env.apply("--fact", "direct-connected=false", passphrase=True)
    f = env.home / ".ssh/config"
    assert not f.is_symlink()
    assert f.read_text() == ("Host *\n  ServerAliveInterval 60\n\nHost homelab\n  HostName 10.0.0.7\n  User admin\n"
                             "  IdentityFile ~/.ssh/keys/homelab_key\n  ProxyJump bastion\n")


def test_ssh_fixture_direct_connection_branch(env):
    env.use("ssh")
    env.apply("--fact", "direct-connected=true")
    out = (env.home / ".ssh/config").read_text()
    assert "ControlMaster auto" in out and "ProxyJump" not in out and "UseKeychain" not in out
    assert "{{HOMELAB_HOST}}" in out, "unknown secret stays"


def test_a_file_with_blocks_is_a_copy_even_without_secrets(env):
    assert render(env, "a\n{{if os == \"linux\"}}\nb\n{{end}}\nc\n") == "a\nb\nc\n"
    assert not (env.home / ".c").is_symlink()


def test_a_file_without_blocks_stays_a_link(env):
    render(env, "plain\n")
    assert (env.home / ".c").is_symlink()


def test_block_markers_must_be_whole_lines(env):
    text = 'x {{if os == "linux"}} y {{end}}\n'
    assert render(env, text) == text
    assert (env.home / ".c").is_symlink()


@pytest.mark.parametrize("cond,expected", [
    ('os == "linux"', True), ('os == "macos"', False), ('os != "macos"', True), ('os != "linux"', False),
    ('os in ["macos", "linux"]', True), ('os in ["macos", "windows"]', False),
    ('os not in ["macos"]', True), ('os not in ["linux"]', False),
    ('os == "linux" and user == "e2e"', True), ('os == "linux" and user == "x"', False),
    ('os == "macos" or user == "e2e"', True), ('os == "macos" or user == "x"', False),
    ('not os == "macos"', True), ('not (os == "linux")', False),
    ('os == "macos" or os == "linux" and user == "x"', False),   # and binds tighter than or
    ('(os == "macos" or os == "linux") and user == "e2e"', True),
    ('flag', True), ('not flag', False), ('flag and os == "linux"', True),
    ('my-flag', True),
])
def test_conditions(env, cond, expected):
    text = f"{{{{if {cond}}}}}\nyes\n{{{{else}}}}\nno\n{{{{end}}}}\n"
    assert render(env, text, "--fact", "flag=true", "--fact", "my-flag=true") == ("yes\n" if expected else "no\n")


def test_elif_chain_takes_the_first_true_branch(env):
    text = ('{{if os == "macos"}}\nA\n{{elif os == "linux"}}\nB\n{{elif os == "linux"}}\nC\n{{else}}\nD\n{{end}}\n')
    assert render(env, text) == "B\n"


def test_if_without_else_can_render_nothing(env):
    assert render(env, 'a\n{{if os == "macos"}}\nb\n{{end}}\nc\n') == "a\nc\n"


def test_blocks_nest(env):
    text = ('{{if os == "linux"}}\nL\n{{if user == "x"}}\nX\n{{else}}\nnotX\n{{end}}\nL2\n{{else}}\nO\n{{end}}\n'
            '{{if os == "macos"}}\n{{if user == "e2e"}}\nhidden\n{{end}}\n{{end}}\nend\n')
    assert render(env, text) == "L\nnotX\nL2\nend\n"


def test_missing_trailing_newline_is_preserved(env):
    assert render(env, '{{if os == "linux"}}\nb\n{{end}}\nlast') == "b\nlast"


def test_conditions_and_placeholders_combine(env):
    env.with_keys({"TOKEN": "t0k"})
    env.module("c", {".c": '{{if os == "linux"}}\nt={{TOKEN}}\n{{end}}\n'})
    env.use("c")
    env.apply(passphrase=True)
    assert (env.home / ".c").read_text() == "t=t0k\n"


def test_conditions_work_inside_encrypted_files(env):
    env.with_keys({"TOKEN": "t0k"})
    env.module("c")
    env.use("c")
    plain = b'{{if os == "linux"}}\nt={{TOKEN}}\n{{else}}\nnope\n{{end}}\n'
    env.write(env.repo / "modules/c/.c.age", env.encrypt(plain))
    env.apply(passphrase=True)
    assert (env.home / ".c").read_text() == "t=t0k\n"


def test_changing_a_fact_changes_the_rendered_file(env):
    text = '{{if flag}}\non\n{{else}}\noff\n{{end}}\n'
    assert render(env, text, "--fact", "flag=true") == "on\n"
    assert env.ok("plan", "--fact", "flag=false").has("~render", ".c")
    env.apply("--fact", "flag=false")
    assert (env.home / ".c").read_text() == "off\n"
    assert env.ok("plan", "--fact", "flag=false").plan() == []


@pytest.mark.parametrize("text,needle", [
    ('{{if os == "linux"}}\nx\n', "c"),                       # unterminated
    ('x\n{{end}}\n', "end"),
    ('x\n{{else}}\ny\n{{end}}\n', "else"),
    ('{{if os == "linux"}}\n{{else}}\n{{elif flag}}\n{{end}}\n', "elif"),
    ('{{if os ==}}\nx\n{{end}}\n', "if"),
    ('{{if os == "linux" and}}\nx\n{{end}}\n', "if"),
    ('{{if nope}}\nx\n{{end}}\n', "nope"),
])
def test_broken_blocks_fail_in_plan_naming_the_module(env, text, needle):
    env.module("c", {".c": text})
    env.use("c")
    r = env.fail("plan", "--fact", "flag=true")
    assert "c" in r.out and needle in r.out
    assert env.tree() == {}
