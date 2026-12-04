"""What reaches a hook's environment: the user's LD_LIBRARY_PATH in a release binary (not the bundle's),
and the desktop session variables."""

import shutil

import pytest

from conftest import SANDBOX_MODES, ld_hook, shim
from test_hooks import frozen_dotmod

# what the pyinstaller bootloader does to the environment of the process it starts
BOOTLOADER = {"LD_LIBRARY_PATH": "/tmp/_MEI123abc:/opt/user-libs", "LD_LIBRARY_PATH_ORIG": "/opt/user-libs"}

# a system binary linked against the system libs: breaks when handed the bundle's, like flatpak did
FLATPAK_SHIM = '''\
#!/bin/sh
case "$LD_LIBRARY_PATH" in
*_MEI*) echo "flatpak: $LD_LIBRARY_PATH/libcrypto.so.3: version mismatch" >&2; exit 1;;
esac
echo x86_64
'''


# ---- system binaries called from hooks in a release binary ----------------------------------------

@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_frozen_hook_calls_a_system_binary_that_needs_the_system_libs(env, toml):
    shim(env, "flatpak", FLATPAK_SHIM)
    frozen_dotmod(env)
    env.module("m", hook=ld_hook('subprocess.run(["flatpak", "--default-arch"], capture_output=True, text=True, check=True).stdout.strip()'), toml=toml)
    env.use("m")
    r = env.apply(env=BOOTLOADER)
    assert (env.home / ".cache/ld/out").exists(), r.out
    assert (env.home / ".cache/ld/out").read_text() == "x86_64"
    env.ok("remove", env=BOOTLOADER)  # uninstall() runs it again
    shutil.rmtree(env.home / ".shims")
    assert env.tree() == {}


@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_frozen_hook_sees_the_users_ld_library_path(env, toml):
    frozen_dotmod(env)
    env.module("m", hook=ld_hook('__import__("os").environ.get("LD_LIBRARY_PATH")'), toml=toml)
    env.use("m")
    env.apply(env=BOOTLOADER)
    assert (env.home / ".cache/ld/out").read_text() == "/opt/user-libs"


def test_frozen_hook_gets_no_ld_library_path_when_the_user_had_none(env):
    frozen_dotmod(env)
    env.module("m", hook=ld_hook('__import__("os").environ.get("LD_LIBRARY_PATH")'), toml="live = true\n")
    env.use("m")
    env.apply(env={"LD_LIBRARY_PATH": "/tmp/_MEI123abc"})
    assert (env.home / ".cache/ld/out").read_text() == "None"


def test_unfrozen_hook_keeps_the_ld_library_path_untouched(env):
    env.module("m", hook=ld_hook('__import__("os").environ.get("LD_LIBRARY_PATH")'), toml="live = true\n")
    env.use("m")
    env.apply(env={"LD_LIBRARY_PATH": "/opt/user-libs"})
    assert (env.home / ".cache/ld/out").read_text() == "/opt/user-libs"


# ---- the desktop session reaches hooks (hyprctl, gsettings, `KDE in XDG_CURRENT_DESKTOP`) ----------

@pytest.mark.parametrize("toml", SANDBOX_MODES)
def test_hook_sees_the_session_environment(env, toml):
    names = ("XDG_CURRENT_DESKTOP", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DBUS_SESSION_BUS_ADDRESS")
    session = {n: f"value-of-{n}" for n in names}
    body = "[__import__('os').environ.get(n) for n in %r]" % (names,)
    env.module("m", hook=ld_hook(body), toml=toml)
    env.use("m")
    env.apply(env=session)
    assert (env.home / ".cache/ld/out").read_text() == str(list(session.values()))
