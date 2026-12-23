# Modules

```
~/dotfiles
├── dotmod.toml
├── recipients.txt       # age public keys
├── secrets.env.age      # encrypted KEY=value lines
└── modules/
    ├── git/
    └── zsh/
```

```toml
# dotmod.toml
[secrets]
file = "secrets.env.age"
recipients = "recipients.txt"

[profiles.default]
modules = ["git", "zsh"]

[profiles.workstation]   # picked by --profile, else by hostname, else "default"
extends = "default"
modules = ["alacritty"]
```

To turn a module on or off, edit its profile's `modules` list and run `dotmod apply`.

## One machine only

If `dotmod.local.toml` is next to `dotmod.toml`, its list replaces the profile's modules on this
machine. Here only `ssh` is enabled, whatever the profile has:

```toml
modules = ["ssh"]
```

Don't commit it: `init` adds it to `.gitignore`, in an older repo add it yourself. With `--profile`
the file is ignored.

## Files

`modules/<name>/` mirrors `$HOME`: `modules/zsh/.zshrc` is linked to `~/.zshrc`. Not linked:
`module.toml`, `README.md` and anything starting with `_` at the module root, and tool caches
(`__pycache__`, ...).

Files for one os go in `_linux/`, `_macos/` or `_windows/`, which mirror `$HOME` too. A file there
replaces the common file with the same path.

## module.toml

Every table and key is optional.

```toml
[module]
description = "ghostty terminal"
os = ["linux", "macos"]          # skipped on other os
profiles = ["workstation"]       # skipped in other profiles

[files]
exclude = ["*.log"]              # common files to skip

[hook]
every_apply = true               # run install() on every apply, not only when the hook changes

[deps]
modules = ["fonts"]              # must be enabled too; their hooks run first
tools = ["ghostty"]              # `doctor`, and `apply` before the hook, warn if missing

[os.macos.files]                 # on one os
exclude = [".config/ghostty/linux-only"]

[profile.laptop.hook]            # in one profile
every_apply = false
```

`[os.<os>.<table>]` and `[profile.<name>.<table>]` change keys of that table: a list is added to
the list above it, any other value replaces it. The profile tables come last.

A list can't be replaced, only added to. For a different list on each os, keep only what every os
shares in the common table, and the rest in the os tables. Without a common list, each os gets
exactly its own:

```toml
[deps]
tools = ["git"]                        # every os

[os.linux.deps]
tools = ["cmake", "pkg-config", "c++"] # linux: git, cmake, pkg-config, c++

[os.macos.deps]
tools = ["uv", "make", "xcrun"]        # macos: git, uv, make, xcrun
```

An unknown table or key, such as a typo or a key from an older dotmod, is an error: `apply`,
`plan` and `doctor` name it and change nothing.
