import os
import shutil
import stat


def test_links_point_at_repo_files_and_keep_exec_bit(env):
    env.use("plain")
    env.apply()
    assert env.is_link_to_repo(".config/plain/config", "plain")
    hi = env.home / ".local/bin/plain-hi"
    assert env.is_link_to_repo(".local/bin/plain-hi", "plain") and os.access(hi, os.X_OK)
    assert (env.home / ".config/plain/config").read_text() == "key = value\n"


def test_readme_and_underscore_entries_are_never_linked(env):
    env.module("m", {"README.md": "docs", "_notes.md": "n", "_private/x": "x", ".real": "r",
                     "sub/README.md": "vendored docs"}, hook=None)
    env.use("m")
    env.apply()
    assert env.tree() == {".real": f"link:{env.repo / 'modules/m/.real'}", "sub": "dir",
                          "sub/README.md": f"link:{env.repo / 'modules/m/sub/README.md'}"}


def test_hook_file_is_not_linked(env):
    env.use("hooked")
    env.apply()
    assert not any(p.endswith("_hook.py") for p in env.tree())


def test_foreign_file_is_never_overwritten(env):
    env.use("plain")
    target = env.write(env.home / ".config/plain/config", "mine\n")
    r = env.fail("apply", "--yes")
    assert str(target) in r.out or ".config/plain/config" in r.out
    assert target.read_text() == "mine\n" and not target.is_symlink()


def test_foreign_symlink_is_never_replaced(env):
    env.use("plain")
    (env.home / ".config/plain").mkdir(parents=True)
    (env.home / ".config/plain/config").symlink_to("/etc/hostname")
    env.fail("apply", "--yes")
    assert os.readlink(env.home / ".config/plain/config") == "/etc/hostname"


def test_remove_after_a_conflict_takes_only_what_was_linked(env):
    env.use("plain", "git")
    env.write(env.home / ".gitconfig", "mine\n")
    env.fail("apply", "--yes")
    env.ok("remove")
    assert (env.home / ".gitconfig").read_text() == "mine\n"
    assert not (env.home / ".config/plain/config").exists()


def test_second_apply_changes_nothing(env):
    env.use("plain", "hooked", "zsh")
    env.apply()
    before = {p: (env.home / p).lstat().st_mtime_ns for p in env.tree()}
    env.apply()
    assert {p: (env.home / p).lstat().st_mtime_ns for p in env.tree()} == before


def test_plan_lists_everything_to_do_and_changes_nothing(env):
    env.use("plain", "hooked")
    r = env.ok("plan")
    assert r.has("+link", ".config/plain/config") and r.has("+link", ".local/bin/plain-hi")
    assert r.has("+link", ".config/hooked/a.conf")
    assert any(a == "hook" and "hooked" in p and "install" in p for a, p in r.plan())
    assert env.tree() == {} and env.state_files() == []


def test_plan_is_empty_after_apply(env):
    env.use("plain", "hooked", "zsh")
    env.apply()
    assert env.ok("plan").plan() == []


def test_plan_shows_removal_of_a_disabled_module(env):
    env.use("plain", "git")
    env.apply()
    env.use("plain", name="without")
    r = env.ok("plan")
    assert r.has("-remove", ".gitconfig") and not r.has("-remove", ".config/plain/config")


def test_disabled_module_is_undone_on_apply(env):
    env.use("plain", "hooked")
    env.apply()
    env.use("plain", name="without")
    env.apply()
    assert not (env.home / ".config/hooked").exists() and not (env.home / ".cache/hooked/marker").exists()
    assert env.is_link_to_repo(".config/plain/config", "plain")


def test_new_module_is_added_incrementally(env):
    env.use("plain")
    env.apply()
    before = (env.home / ".config/plain/config").lstat().st_mtime_ns
    env.use("plain", "git", name="more")
    env.apply()
    assert env.is_link_to_repo(".gitconfig", "git")
    assert (env.home / ".config/plain/config").lstat().st_mtime_ns == before


def test_shared_dir_is_removed_with_the_last_module(env):
    env.use("plain", "scripts")
    env.apply()
    env.use("plain", name="without")
    env.apply()
    assert (env.home / ".local/bin/plain-hi").is_symlink() and not (env.home / ".local/bin/one").exists()
    env.use(name="none")
    env.apply()
    assert not (env.home / ".local").exists()


def test_preexisting_dirs_survive_removal(env):
    (env.home / ".local/bin").mkdir(parents=True)
    env.write(env.home / ".local/bin/mine", "x")
    env.use("plain")
    env.apply()
    env.ok("remove")
    assert (env.home / ".local/bin/mine").exists() and not (env.home / ".config").exists()
    assert not (env.home / ".local/bin/plain-hi").exists()


def test_remove_undoes_everything_and_is_repeatable(env):
    env.use("plain", "hooked", "zsh", "fonts", "templated")
    env.apply()
    env.ok("remove")
    assert env.tree() == {}
    env.ok("remove")


def test_remove_with_nothing_applied_is_fine(env):
    env.use("plain")
    env.ok("remove")


def test_remove_works_after_the_module_left_the_repo(env):
    env.use("plain", "hooked")
    env.apply()
    shutil.rmtree(env.repo / "modules/hooked")
    env.toml('[profiles.t2]\nmodules = ["plain"]')
    r = env.ok("remove", profile="t2")
    # the hook's source is gone, so its uninstall() can't run: dotmod says so and keeps its output
    assert "hooked: hook is gone from the repo" in r.out
    assert set(env.tree()) == {".cache", ".cache/hooked", ".cache/hooked/marker"}


def test_replaced_link_is_the_users_file_and_survives_remove(env):
    env.use("plain")
    env.apply()
    f = env.home / ".config/plain/config"
    f.unlink()
    f.write_text("user took over\n")
    env.ok("remove")
    assert f.read_text() == "user took over\n"


def test_missing_enabled_module_aborts_before_any_change(env):
    env.use("plain", "ghost")
    r = env.fail("apply", "--yes")
    assert "ghost" in r.out
    assert env.tree() == {}


def test_apply_restores_a_deleted_link(env):
    env.use("plain")
    env.apply()
    (env.home / ".config/plain/config").unlink()
    assert env.ok("plan").has("+link", ".config/plain/config")
    env.apply()
    assert env.is_link_to_repo(".config/plain/config", "plain")


def test_repo_file_modes_follow_through_links(env):
    env.use("scripts")
    env.apply()
    assert stat.S_IMODE((env.home / ".local/bin/one").stat().st_mode) & 0o111
