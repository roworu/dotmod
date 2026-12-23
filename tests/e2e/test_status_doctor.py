

def test_status_is_clean_after_apply(env):
    env.use("plain", "hooked", "zsh")
    env.apply()
    assert env.ok("status").ok


def test_status_reports_a_missing_link(env):
    env.use("plain")
    env.apply()
    (env.home / ".config/plain/config").unlink()
    r = env.fail("status")
    assert ".config/plain/config" in r.out


def test_status_reports_a_broken_link(env):
    env.module("m", {".gone": "x"})
    env.use("m")
    env.apply()
    (env.repo / "modules/m/.gone").unlink()
    r = env.fail("status")
    assert ".gone" in r.out


def test_status_reports_a_link_replaced_by_a_file(env):
    env.use("plain")
    env.apply()
    f = env.home / ".config/plain/config"
    f.unlink()
    f.write_text("mine\n")
    assert ".config/plain/config" in env.fail("status").out


def test_status_changes_nothing(env):
    env.use("plain")
    env.apply()
    (env.home / ".config/plain/config").unlink()
    before = env.tree()
    env.dm("status")
    assert env.tree() == before


def test_doctor_is_green_for_a_healthy_repo(env):
    env.use("plain", "hooked", "zsh", "fonts")
    env.apply()
    r = env.ok("doctor")
    assert "✓ age" in r.out and "✓ profile t: 4 modules" in r.out and "python for hooks" in r.out


def test_doctor_warns_about_missing_required_tools(env):
    env.module("needy", {".n": "x"}, toml='[deps]\ntools = ["no-such-tool-xyz"]\n')
    env.use("needy")
    r = env.ok("doctor")
    assert "no-such-tool-xyz" in r.out and "needy" in r.out
