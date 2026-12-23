from conftest import hook


def test_os_files_from_the_ghostty_fixture(env):
    env.use("ghostty")
    env.apply()
    g = env.home / ".config/ghostty"
    assert env.is_link_to_repo(".config/ghostty/config", "ghostty")
    assert (g / "os.conf").read_text() == "font-size = 14\n"
    assert (g / "os.conf").resolve().parts[-4] == "_linux"
    assert not (env.home / "module.toml").exists() and not any(
        p.startswith("_") for p in env.tree()
    )
    assert not (env.home / "AppData").exists()


def test_os_dir_replaces_a_common_file_with_the_same_path(env):
    env.module(
        "m",
        {
            ".m/a": "common\n",
            "_linux/.m/a": "linux\n",
            "_windows/.m/a": "windows\n",
            "_linux/.m/only": "x\n",
        },
    )
    env.use("m")
    env.apply()
    assert (env.home / ".m/a").read_text() == "linux\n" and (
        env.home / ".m/only"
    ).exists()


def test_exclude_globs_skip_common_files(env):
    env.module(
        "m",
        {"keep": "1", "skip.log": "2", "d/skip.log": "3", "d/keep": "4"},
        toml='[files]\nexclude = ["*.log", "d/*.log"]\n',
    )
    env.use("m")
    env.apply()
    assert sorted(p for p, k in env.tree().items() if k != "dir") == ["d/keep", "keep"]


def test_os_table_for_this_os_adds_to_lists(env):
    env.module(
        "m",
        {"a": "1", "b": "2", "c": "3"},
        toml='[files]\nexclude = ["a"]\n[os.linux.files]\nexclude = ["b"]\n[os.macos.files]\nexclude = ["c"]\n',
    )
    env.use("m")
    env.apply()
    assert (env.home / "c").is_symlink() and not (env.home / "a").exists() and not (env.home / "b").exists()


def test_platform_mismatch_skips_the_module_with_a_note(env):
    env.module("mac", {".macrc": "x"}, toml='[module]\nos = ["macos"]\n', hook=hook("mac"))
    env.use("mac", "plain")
    plan = env.ok("plan")
    assert (
        "mac skipped: only for macos" in plan.out
        and plan.plan()
        and not plan.has("+link", ".macrc")
    )
    r = env.apply()
    assert (
        r.ok
        and not (env.home / ".macrc").exists()
        and not (env.home / ".cache/mac").exists()
    )


def test_requires_only_warns_in_doctor(env):
    env.module(
        "needy", {".n": "x"}, toml='[deps]\ntools = ["definitely-not-installed-bin", "sh"]\n'
    )
    env.use("needy")
    assert env.apply().ok
    r = env.ok("doctor")
    assert (
        "needy requires definitely-not-installed-bin" in r.out
        and "requires sh" not in r.out
    )


def test_git_variants_are_enable_one_or_the_other(env):
    env.use("git", "git_windows")
    r = env.fail("plan")
    assert "provided by both" in r.out


def test_invalid_module_toml_names_the_module(env):
    env.module("broken", {".b": "x"}, toml="this is = = not toml\n")
    env.use("broken")
    r = env.fail("plan")
    assert "broken" in r.out and "module.toml" in r.out


def test_unknown_module_toml_keys_are_refused(env):
    env.module("old", {".o": "x"}, toml="live = true\n", hook=hook("old"))
    env.use("old")
    r = env.fail("apply", "--yes")
    assert "module old: module.toml: unknown key 'live'" in r.out and env.tree() == {}


def test_a_module_without_module_toml_mirrors_home(env):
    env.module("bare", {".bare/x": "1", ".barerc": "2"})
    env.use("bare")
    env.apply()
    assert env.is_link_to_repo(".bare/x", "bare") and env.is_link_to_repo(
        ".barerc", "bare"
    )
