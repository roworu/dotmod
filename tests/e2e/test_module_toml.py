"""module.toml tables: [module], [files], [hook], [deps], and the [os.<os>.*] / [profile.<name>.*] overrides."""

import sys

from conftest import counting_hook, hook

HERE = "macos" if sys.platform == "darwin" else "linux"
OTHER = "linux" if HERE == "macos" else "macos"


def calls(env, name="count"):
    log = env.home / ".cache" / name / "calls"
    return log.read_text().count("install") if log.exists() else 0


def order_hook(name: str) -> str:
    """A hook that appends its module name to ~/.cache/order, so hook order is visible."""
    return (
        f"from pathlib import Path\nLOG = Path.home() / '.cache' / 'order'\n\n"
        f"def install():\n    LOG.parent.mkdir(parents=True, exist_ok=True)\n"
        f"    with LOG.open('a') as f:\n        f.write('{name}\\n')\n"
    )


def order(env) -> list[str]:
    return (env.home / ".cache/order").read_text().split()


# ---- [os.<os>.*] and [profile.<name>.*] ---------------------------------------------------------


def test_profile_table_comes_after_the_os_table(env):
    env.module(
        "m",
        {"a": "1", "b": "2", "c": "3", "d": "4"},
        toml=f"""\
[files]
exclude = ["a"]
[os.{HERE}.files]
exclude = ["b"]
[os.{OTHER}.files]
exclude = ["c"]
[profile.mine.files]
exclude = ["d"]
""",
    )
    env.use("m", name="mine")
    env.apply()
    assert sorted(env.tree()) == ["c"]
    env.use("m", name="desk")
    env.apply()
    assert sorted(env.tree()) == ["c", "d"]


def test_old_top_level_keys_stop_before_any_change(env):
    env.module("m", {".m": "1"}, toml=f'platforms = ["{OTHER}"]\n')
    env.use("m")
    for cmd in (("apply", "--yes"), ("plan",), ("doctor",)):
        assert "error: module m: module.toml: unknown key 'platforms'" in env.fail(*cmd).out
    assert env.tree() == {}


def test_a_typo_in_an_override_is_refused(env):
    env.module("m", {".m": "1"}, toml=f"[os.{HERE}.hook]\nevery_aply = true\n")
    env.use("m")
    assert f"unknown key os.{HERE}.hook.'every_aply'" in env.fail("apply", "--yes").out


# ---- [module] ----------------------------------------------------------------------------------


def test_module_os_skips_the_module_elsewhere(env):
    env.module("m", {".m": "x"}, toml=f'[module]\nos = ["{OTHER}"]\n', hook=hook("m"))
    env.use("m")
    r = env.apply()
    assert r.ok and f"m skipped: only for {OTHER}" in r.out and env.tree() == {}


def test_module_profiles_skip_the_module_in_other_profiles(env):
    env.module(
        "gpu",
        {".gpu": "x"},
        toml='[module]\nprofiles = ["workstation"]\n',
        hook=hook("gpu"),
    )
    env.module("base", {".base": "x"})
    env.use("gpu", "base", name="mine")
    r = env.apply()
    assert "gpu skipped: only for profile workstation" in r.out
    assert (env.home / ".base").is_symlink() and not (env.home / ".gpu").exists()
    env.use("gpu", "base", name="workstation")
    env.apply()
    assert (env.home / ".gpu").is_symlink() and (
        env.home / ".cache/gpu/marker"
    ).exists()
    env.use(
        "gpu", "base", name="other"
    )  # back on the other machine: undone like a disabled module
    env.apply()
    assert not (env.home / ".gpu").exists() and not (env.home / ".cache/gpu").exists()


# ---- [hook] every_apply ------------------------------------------------------------------------


def test_every_apply_reruns_install_on_each_apply(env):
    env.module("m", toml="[hook]\nevery_apply = true\n", hook=counting_hook())
    env.use("m")
    env.apply()
    env.apply()
    assert calls(env) == 2
    plan = env.ok("plan")
    assert (
        plan.has("hook", "m install, every apply") and "nothing to do" not in plan.out
    )


def test_without_every_apply_install_runs_once(env):
    env.module("m", toml="[hook]\nevery_apply = false\n", hook=counting_hook())
    env.use("m")
    env.apply()
    assert "nothing to do" in env.apply().out and calls(env) == 1


def test_every_apply_alone_does_not_ask(env):
    env.module("m", toml="[hook]\nevery_apply = true\n", hook=counting_hook())
    env.use("m")
    env.apply()
    r = env.dm("apply", answers=[(r"Apply\?", "n")])
    assert r.ok and "Apply?" not in r.out and calls(env) == 2


def test_every_apply_with_file_changes_still_asks(env):
    env.module("m", toml="[hook]\nevery_apply = true\n", hook=counting_hook())
    env.use("m")
    env.apply()
    env.write(env.repo / "modules/m/.new", "x")
    r = env.dm("apply", answers=[(r"Apply\?", "n")])
    assert "Apply?" in r.out and not (env.home / ".new").exists() and calls(env) == 1


def test_every_apply_without_a_tty_does_not_need_yes(env):
    env.module("m", toml="[hook]\nevery_apply = true\n", hook=counting_hook())
    env.use("m")
    env.apply()
    assert env.ok("apply").ok and calls(env) == 2


def test_every_apply_can_be_turned_off_per_os_and_per_profile(env):
    env.module(
        "m",
        toml=f"[hook]\nevery_apply = true\n[os.{HERE}.hook]\nevery_apply = false\n",
        hook=counting_hook(),
    )
    env.module(
        "n",
        toml="[hook]\nevery_apply = true\n[profile.t.hook]\nevery_apply = false\n",
        hook=counting_hook("n"),
    )
    env.use("m", "n")
    env.apply()
    assert (
        "nothing to do" in env.apply().out and calls(env) == 1 and calls(env, "n") == 1
    )


def test_a_failing_every_apply_hook_fails_each_apply(env):
    env.module(
        "m",
        toml="[hook]\nevery_apply = true\n",
        hook="def install():\n    raise SystemExit('offline')\n",
    )
    env.use("m")
    for _ in range(2):
        r = env.apply()
        assert not r.ok and "m install: offline" in r.out


def test_every_apply_hook_is_undone_on_remove(env):
    env.module("m", toml="[hook]\nevery_apply = true\n", hook=hook("m"))
    env.use("m")
    env.apply()
    env.ok("remove")
    assert env.tree() == {}


# ---- [deps] ------------------------------------------------------------------------------------


def test_needed_modules_run_their_hooks_first(env):
    env.module("app", toml='[deps]\nmodules = ["shell"]\n', hook=order_hook("app"))
    env.module("shell", toml='[deps]\nmodules = ["fonts"]\n', hook=order_hook("shell"))
    env.module("fonts", hook=order_hook("fonts"))
    env.use("app", "shell", "fonts")
    env.apply()
    assert order(env) == ["fonts", "shell", "app"]


def test_a_needed_module_that_is_not_enabled_stops_before_any_change(env):
    env.module(
        "app", {".app": "x"}, toml='[deps]\nmodules = ["shell"]\n', hook=hook("app")
    )
    env.module("shell", {".sh": "x"})
    env.use("app")
    r = env.fail("apply", "--yes")
    assert (
        "error: module app needs 'shell', which isn't enabled here" in r.out
        and env.tree() == {}
    )
    assert "needs 'shell'" in env.fail("plan").out


def test_a_needed_module_skipped_on_this_os_counts_as_not_enabled(env):
    env.module("app", toml='[deps]\nmodules = ["mac"]\n')
    env.module("mac", toml=f'[module]\nos = ["{OTHER}"]\n')
    env.use("app", "mac")
    assert "needs 'mac'" in env.fail("apply", "--yes").out


def test_needs_can_differ_per_os(env):
    env.module("app", {".app": "x"}, toml=f'[os.{OTHER}.deps]\nmodules = ["absent"]\n')
    env.use("app")
    assert env.apply().ok and (env.home / ".app").is_symlink()


def test_modules_that_need_each_other_are_refused(env):
    env.module("a", toml='[deps]\nmodules = ["b"]\n')
    env.module("b", toml='[deps]\nmodules = ["a"]\n')
    env.use("a", "b")
    assert "modules need each other" in env.fail("apply", "--yes").out


def test_missing_tools_warn_in_apply_and_doctor_but_the_hook_runs(env):
    env.module(
        "m",
        toml=f'[deps]\ntools = ["sh"]\n[os.{HERE}.deps]\ntools = ["no-such-tool-xyz"]\n'
        f'[os.{OTHER}.deps]\ntools = ["other-os-tool-xyz"]\n',
        hook=hook("m"),
    )
    env.use("m")
    r = env.apply()
    assert (
        r.ok
        and "m requires no-such-tool-xyz, not found" in r.out
        and "requires sh" not in r.out
    )
    assert (env.home / ".cache/m/marker").exists() and "other-os-tool-xyz" not in r.out
    d = env.ok("doctor")
    assert "m requires no-such-tool-xyz" in d.out and "other-os-tool-xyz" not in d.out


def test_missing_tools_warn_in_the_hook_command(env):
    env.module("m", toml='[deps]\ntools = ["no-such-tool-xyz"]\n', hook=hook("m"))
    env.use("m")
    assert "m requires no-such-tool-xyz" in env.ok("hook", "m", "install").out


def test_a_bad_module_toml_never_skips_an_uninstall(env):
    mod = env.module("m", {".m": "1"}, hook=hook("m"))
    env.use("m")
    env.apply()
    env.write(mod / "module.toml", 'requires = ["x"]\n')
    r = env.fail("remove")
    assert "unknown key 'requires'" in r.out and (env.home / ".m").is_symlink()
    assert (env.home / ".cache/m/marker").exists()
    env.write(mod / "module.toml", '[deps]\ntools = ["sh"]\n')
    env.ok("remove")
    assert env.tree() == {}
