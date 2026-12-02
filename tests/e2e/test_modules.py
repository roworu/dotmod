from conftest import hook


def test_root_and_os_parts_from_the_ghostty_fixture(env):
    env.use("ghostty")
    env.apply()
    g = env.home / ".config/ghostty"
    assert env.is_link_to_repo(".config/ghostty/config", "ghostty", "config")
    assert (g / "os.conf").read_text() == "font-size = 14\n"
    assert not (g / "module.toml").exists() and not any(p.startswith("_") for p in env.tree(g))
    assert not (env.home / "config").exists()


def test_other_os_parts_are_not_applied(env):
    env.use("ghostty")
    env.apply()
    assert (env.home / ".config/ghostty/os.conf").resolve().parent.name == "_linux"


def test_os_part_replaces_a_common_file_with_the_same_path(env):
    env.module("m", {"a": "common\n", "_linux/a": "linux\n", "_windows/a": "windows\n", "_linux/only": "x\n"},
               toml='root = "~/.m"\n')
    env.use("m")
    env.apply()
    assert (env.home / ".m/a").read_text() == "linux\n" and (env.home / ".m/only").exists()


def test_exclude_globs_skip_common_files(env):
    env.module("m", {"keep": "1", "skip.log": "2", "d/skip.log": "3", "d/keep": "4"},
               toml='exclude = ["*.log", "d/*.log"]\n')
    env.use("m")
    env.apply()
    assert sorted(p for p, k in env.tree().items() if k != "dir") == ["d/keep", "keep"]


def test_os_table_for_this_os_overrides_top_level_keys(env):
    env.module("m", {"f": "1"}, toml='root = "~/.a"\n[os.linux]\nroot = "~/.b"\n[os.macos]\nroot = "~/.c"\n'
                                     '[os.windows]\nroot = "~/.d"\n')
    env.use("m")
    env.apply()
    assert (env.home / ".b/f").is_symlink() and not any(p in env.tree() for p in (".a", ".c", ".d"))


def test_platform_mismatch_skips_the_module_with_a_note(env):
    env.module("mac", {".macrc": "x"}, toml='platforms = ["macos"]\n', hook=hook("mac"))
    env.use("mac", "plain")
    plan = env.ok("plan")
    assert "mac" in plan.out and plan.plan() and not plan.has("+link", ".macrc")
    r = env.apply()
    assert r.ok and not (env.home / ".macrc").exists() and not (env.home / ".cache/mac").exists()


def test_requires_only_warns_in_doctor(env):
    env.module("needy", {".n": "x"}, toml='requires = ["definitely-not-installed-bin", "sh"]\n')
    env.use("needy")
    assert env.apply().ok
    r = env.ok("doctor")
    assert "definitely-not-installed-bin" in r.out and "needy" in r.out


def test_depends_pulls_in_other_modules(env):
    env.module("app", {".app": "x"}, toml='depends = ["fonts"]\n')
    env.use("app")
    assert env.ok("plan").has("+link", ".app") and any("fonts" in p for a, p in env.ok("plan").plan())
    env.apply()
    assert (env.home / ".local/share/fonts/Fake.ttf").exists()


def test_dependency_goes_away_with_its_last_dependent(env):
    env.module("app", {".app": "x"}, toml='depends = ["fonts"]\n')
    env.use("app")
    env.apply()
    env.ok("disable", "app")
    env.apply()
    assert not (env.home / ".local/share/fonts/Fake.ttf").exists()


def test_depends_on_an_unknown_module_is_an_error(env):
    env.module("app", {".app": "x"}, toml='depends = ["ghost"]\n')
    env.use("app")
    assert "ghost" in env.fail("plan").out


def test_conflicting_modules_are_refused_before_any_change(env):
    env.module("a", {".a": "x"}, toml='conflicts = ["b"]\n')
    env.module("b", {".b": "x"})
    env.use("a", "b")
    r = env.fail("apply", "--yes")
    assert "a" in r.out and "b" in r.out and env.tree() == {}


def test_git_variants_are_enable_one_or_the_other(env):
    env.toml('[profiles.both]\nmodules = ["git", "git_windows"]')
    env.fail("apply", "--yes", profile="both")


def test_invalid_module_toml_names_the_module(env):
    env.module("bad", {".b": "x"}, toml="this is = = not toml\n")
    env.use("bad")
    assert "bad" in env.fail("plan").out


def test_conditional_part_follows_the_fact(env):
    env.module("llama", {"base": "b"}, toml='root = "~/.llama"\n[[part]]\ndir = "_cuda"\nwhen = { gpu = "cuda" }\n',
               hook=None)
    env.write(env.repo / "modules/llama/_cuda/kernel", "cuda\n")
    env.use("llama")
    env.apply("--fact", "gpu=none")
    assert not (env.home / ".llama/kernel").exists()
    env.apply("--fact", "gpu=cuda")
    assert (env.home / ".llama/kernel").read_text() == "cuda\n"
    env.apply("--fact", "gpu=none")
    assert not (env.home / ".llama/kernel").exists()


def test_later_matching_part_wins(env):
    env.module("m", {"f": "common\n", "_a/f": "a\n", "_b/f": "b\n"},
               toml='root = "~/.m"\n[[part]]\ndir = "_a"\nwhen = { x = "1" }\n[[part]]\ndir = "_b"\nwhen = { x = "1" }\n')
    env.use("m")
    env.apply("--fact", "x=1")
    assert (env.home / ".m/f").read_text() == "b\n"


def test_plan_names_the_part_each_file_came_from(env):
    env.use("ghostty")
    out = env.ok("plan").out
    assert any("os.conf" in l and "_linux" in l for l in out.splitlines())


def test_part_hooks_run_only_when_the_part_matches(env):
    env.module("m", {"f": "1"}, toml='[[part]]\ndir = "_cuda"\nwhen = { gpu = "cuda" }\n')
    env.write(env.repo / "modules/m/_cuda/_hook.py", hook("cuda"))
    env.write(env.repo / "modules/m/_linux/_hook.py", hook("linux"))
    env.write(env.repo / "modules/m/_windows/_hook.py", hook("windows"))
    env.use("m")
    env.apply("--fact", "gpu=none")
    assert (env.home / ".cache/linux/marker").exists() and not (env.home / ".cache/cuda").exists()
    assert not (env.home / ".cache/windows").exists()
    env.apply("--fact", "gpu=cuda")
    assert (env.home / ".cache/cuda/marker").exists()


def test_an_os_hook_replaces_the_common_hook(env):
    env.module("m", {"f": "1"})
    env.write(env.repo / "modules/m/_hook.py", hook("common"))
    env.write(env.repo / "modules/m/_linux/_hook.py", hook("linux"))
    env.use("m")
    env.apply()
    assert (env.home / ".cache/linux/marker").exists() and not (env.home / ".cache/common").exists()


def test_a_module_without_module_toml_mirrors_home(env):
    env.use("plain")
    env.apply()
    assert env.is_link_to_repo(".config/plain/config", "plain")
