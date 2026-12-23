"""Module layouts real dotfiles have: huge trees, odd names, symlinks in the repo and in $HOME, clashes."""

import os
import shutil

import pytest



def no_crash(r) -> None:
    assert "Traceback" not in r.out, r.out


# ---- big and odd trees -----------------------------------------------------------------------------

def test_a_big_nested_tree_applies_idempotently_and_removes_clean(env):
    files = {f".config/nvim/lua/p{i % 10}/sub{i % 7}/f{i}.lua": f"-- {i}\n" for i in range(600)}
    env.module("nvim", files)
    env.use("nvim")
    env.apply(timeout=120)
    assert sum(1 for v in env.tree().values() if v.startswith("link:")) == 600
    assert not env.ok("plan").plan()
    env.ok("remove")
    assert env.tree() == {}


ODD_NAMES = ["with space", "ünïcode-✓", "-leading-dash", "x" * 200, "semi;colon", "quote'single", "dollar$HOME", "tilde~"]


def test_odd_file_names_link_and_unlink(env):
    env.module("odd", {f".config/odd/{n}": "x" for n in ODD_NAMES})
    env.use("odd")
    env.apply()
    for n in ODD_NAMES:
        assert env.is_link_to_repo(f".config/odd/{n}", "odd"), n
    env.ok("remove")
    assert env.tree() == {}


def test_only_root_level_special_names_are_skipped(env):
    env.module("m", {"README.md": "doc", "module.toml": "", "_skipped": "x",
                     ".config/m/README.md": "kept", ".config/m/module.toml": "kept", ".config/m/_kept": "kept"})
    env.use("m")
    env.apply()
    assert set(env.tree()) == {".config", ".config/m", ".config/m/README.md", ".config/m/module.toml", ".config/m/_kept"}


def test_dotfiles_inside_dot_directories_and_placeholders_files_link(env):
    env.module("m", {".config/app/.hidden/.deep/.keep": "", ".gitkeep": "", ".config/app/.gitkeep": ""})
    env.use("m")
    env.apply()
    assert env.is_link_to_repo(".config/app/.hidden/.deep/.keep", "m") and env.is_link_to_repo(".gitkeep", "m")


def test_names_that_differ_only_by_case_are_two_files_on_linux(env):
    env.module("m", {"Foo": "1", "foo": "2"})
    env.use("m")
    env.apply()
    assert (env.home / "Foo").read_text() == "1" and (env.home / "foo").read_text() == "2"


def test_empty_modules_are_harmless(env):
    env.module("empty")
    env.module("tomlonly", toml="[module]\ndescription = 'nothing'\n")
    env.use("empty", "tomlonly", "plain")
    env.apply()
    assert not env.ok("plan").plan()
    env.ok("remove")
    assert env.tree() == {}


def test_large_and_binary_files_are_linked_untouched(env):
    blob = os.urandom(8 * 1024 * 1024)
    env.module("m", {".local/share/wall.bin": blob})
    env.use("m")
    env.apply()
    assert (env.home / ".local/share/wall.bin").read_bytes() == blob
    assert env.is_link_to_repo(".local/share/wall.bin", "m")


def test_a_binary_file_containing_a_placeholder_stays_a_link(env):
    env.with_keys({"TOKEN": "s3cret"})
    blob = b"\x89PNG\r\n\x1a\n\xff\xfe{{TOKEN}}\xff\x00"
    env.module("m", {".local/share/img.png": blob})
    env.use("m")
    env.apply(passphrase=True)
    assert (env.home / ".local/share/img.png").read_bytes() == blob
    assert env.is_link_to_repo(".local/share/img.png", "m")
    assert not env.everything_on_disk(b"s3cret")


# ---- symlinks in the repo ---------------------------------------------------------------------------

def test_a_symlink_inside_a_module_is_linked_as_is(env):
    env.module("m", {".config/m/real": "x"})
    os.symlink("real", env.repo / "modules/m/.config/m/alias")
    env.use("m")
    r = env.apply()
    no_crash(r)
    assert r.ok and (env.home / ".config/m/alias").read_text() == "x"
    env.ok("remove")
    assert env.tree() == {}


def test_a_dangling_symlink_inside_a_module_does_not_crash_dotmod(env):
    env.module("m", {".config/m/real": "x"})
    os.symlink("/nonexistent/target", env.repo / "modules/m/.config/m/dead")
    env.use("m")
    no_crash(env.dm("apply", "--yes"))
    no_crash(env.dm("status"))
    env.ok("remove")
    assert env.tree() == {}


def test_a_symlink_loop_inside_a_module_does_not_crash_dotmod(env):
    env.module("m", {".config/m/real": "x"})
    os.symlink("loop-b", env.repo / "modules/m/.config/m/loop-a")
    os.symlink("loop-a", env.repo / "modules/m/.config/m/loop-b")
    env.use("m")
    no_crash(env.dm("apply", "--yes", timeout=30))
    env.dm("remove")
    assert env.tree() == {}


def test_a_symlink_to_another_module_resolves_after_apply(env):
    env.module("a", {".config/a/f": "from-a"})
    env.module("b", {})
    os.symlink(env.repo / "modules/a/.config/a/f", env.repo / "modules/b/g")
    env.use("a", "b")
    env.apply()
    assert (env.home / "g").read_text() == "from-a"


# ---- the destination side ---------------------------------------------------------------------------

def test_a_directory_in_home_where_a_file_would_be_linked_is_a_conflict_not_a_deletion(env):
    (env.home / ".config/m/f").mkdir(parents=True)
    (env.home / ".config/m/f/keep").write_text("mine")
    env.module("m", {".config/m/f": "x"})
    env.use("m")
    r = env.fail("apply", "--yes")
    assert "f" in r.out and "Traceback" not in r.out
    assert (env.home / ".config/m/f/keep").read_text() == "mine"


def test_a_file_in_home_where_a_parent_directory_is_needed_is_a_clean_error(env):
    env.write(env.home / ".config", "i am a file")
    env.module("m", {".config/m/f": "x"})
    env.use("m")
    r = env.fail("apply", "--yes")
    no_crash(r)
    assert (env.home / ".config").read_text() == "i am a file"


def test_a_symlinked_config_dir_in_home_is_followed_and_left_alone_on_remove(env):
    (env.root / "elsewhere").mkdir()
    os.symlink(env.root / "elsewhere", env.home / ".config")
    env.module("m", {".config/m/f": "x"})
    env.use("m")
    env.apply()
    assert (env.root / "elsewhere/m/f").is_symlink()
    env.ok("remove")
    assert (env.home / ".config").is_symlink() and not any((env.root / "elsewhere").iterdir())


def test_two_modules_providing_the_same_path_are_refused_before_any_change(env):
    env.module("a", {".config/x/f": "a", ".only-a": "a"})
    env.module("b", {".config/x/f": "b"})
    env.use("a", "b")
    r = env.fail("apply", "--yes")
    assert "a" in r.out and "b" in r.out and "f" in r.out
    assert env.tree() == {}


def test_a_file_in_one_module_and_a_directory_in_another_at_the_same_path_are_refused(env):
    env.module("a", {".config/x": "file"})
    env.module("b", {".config/x/f": "inside"})
    env.use("a", "b")
    r = env.dm("apply", "--yes")
    no_crash(r)
    assert not r.ok


# ---- paths of the repo and of home --------------------------------------------------------------------

def test_repo_in_a_path_with_spaces_and_unicode(env):
    odd = env.root / "my dot files é"
    shutil.move(env.repo, odd)
    env.repo = odd
    env.use("plain")
    env.apply(repo=odd, cwd=env.root)
    assert env.is_link_to_repo(".config/plain/config", "plain")
    env.ok("remove", repo=odd, cwd=env.root)
    assert env.tree() == {}


def set_home(env, path) -> None:
    env.vars.update({"HOME": str(path), "XDG_DATA_HOME": f"{path}/.local/share", "XDG_CONFIG_HOME": f"{path}/.config",
                     "XDG_CACHE_HOME": f"{path}/.cache"})


@pytest.mark.parametrize("kind", ["spaces", "symlinked"])
def test_unusual_home_paths(env, kind):
    if kind == "spaces":
        home = env.root / "my home dir"
        home.mkdir()
    else:
        home = env.root / "home-link"
        os.symlink(env.home, home)
    set_home(env, home)
    env.use("plain", "hooked")
    env.apply()
    assert (home / ".config/plain/config").is_symlink()
    assert (home / ".cache/hooked/marker").exists()
    env.ok("remove")
    assert not any(p for p in home.resolve().rglob("*") if ".local/share/dotmod" not in str(p) and p.name != ".local" and p.name != "share")
