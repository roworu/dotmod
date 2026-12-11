# Repo layout and modules

How a dotfiles repo is laid out, every `module.toml` key, and how facts and conditions work.

## The repo

```
~/dotfiles
├── dotmod.toml          # profiles and secrets
├── recipients.txt       # age public keys, committed
├── secrets.env.age      # encrypted KEY=value lines
└── modules/
    ├── git/
    └── zsh/
```

```toml
# dotmod.toml
[secrets]
file = "secrets.env.age"
recipients = "recipients.txt"                     # age1pq1... lines
identity = "~/.local/share/dotmod/identity.age"   # default, passphrase-protected, never in the repo

[profiles.default]
modules = ["git", "zsh"]

[profiles.workstation]   # picked by hostname or --profile
extends = "default"
modules = ["alacritty"]
facts = { gpu = "cuda" }
```

A profile is picked in this order: `--profile NAME`, then a profile named like the hostname, then
`default`. `extends` merges another profile into this one.

## Modules

`modules/<name>/` mirrors `$HOME` (or `root` from `module.toml`). dotmod symlinks each file there.

dotmod does not link:

- `module.toml` and `README.md` at the module root
- anything at the module root that starts with `_` (`_hook.py`, `_linux/`, ...)
- tool caches anywhere (`__pycache__`, `.ruff_cache`, `.mypy_cache`, `.pytest_cache`)

## module.toml

Every key is optional.

```toml
description = "ghostty terminal"
platforms = ["linux", "macos", "windows"]  # default all, skipped elsewhere with a note
requires = ["ghostty"]                     # binaries, `doctor` warns if missing
depends = ["fonts"]                        # enabled along with this one
conflicts = []                             # modules that can't be enabled with this one
root = "~/.config/ghostty"                 # where files go, default "~", %VAR% is expanded
exclude = []                               # globs of common files to skip
live = false                               # hook can't be sandboxed, see hooks
network = false                            # hook may use the network
always_run = false                         # rerun the hook on every apply

[os.windows]                               # any top-level key, overridden on that os
root = "%LOCALAPPDATA%/ghostty"

[[part]]                                   # extra files when facts match
dir = "_cuda"
when = { gpu = "cuda" }
```

The hook keys are explained in [hooks](hooks.md).

## Os differences

Make one module per app, not one per os. Pick the simplest tool that works:

1. `[os.<os>]` in `module.toml`, to change a key on one os.
2. A `_linux/`, `_macos/` or `_windows/` folder, for files on that os only. A file there replaces the
   common file with the same path. Works best with the app's own include feature.
3. A [condition block](#condition-blocks), for a few lines in a file that can't include.

Later wins:

- keys: top-level, then `[os.<os>]`
- files: common files minus `exclude`, then `_<os>/`, then matching part folders

`plan` shows which part a file came from. A `_hook.py` in an os or part folder replaces the common
one the same way. A part folder is never linked as common files, even when its name has no `_`.

## Facts

A fact is a name and a value, like `gpu = "cuda"`. Conditions and `[[part]] when` use facts. Hooks
get them as `DOTMOD_<NAME>` environment variables.

Built-in facts: `os`, `arch`, `distro`, `hostname`, `user`, `profile`. You can't override them.

Your own facts come from four places. Later wins:

1. probes in `dotmod.toml`
2. `facts` in the profile
3. this machine: `dotmod facts set gpu none` (stored in `<state dir>/facts.toml`)
4. one run: `dotmod apply --fact gpu=cuda`

A probe is a command. It is true if the command exits 0:

```toml
[facts.direct-connected]
run = "ping -c1 -W1 homelab.lan"
```

A probe runs only when a condition uses it, with a short timeout. An unknown fact in a condition is
an error.

## Condition blocks

A block keeps or drops whole lines. Blocks can nest. A file with blocks becomes a rendered copy, not a
symlink.

```
{{if os == "macos"}}
  UseKeychain yes
{{elif distro in ["fedora", "rhel"] and not direct-connected}}
  GSSAPIAuthentication no
{{else}}
  ControlMaster auto
{{end}}
```

Tests: `==`, `!=`, `in [...]`, `not in [...]`. Join them with `and`, `or`, `not` and parentheses.

Blocks are rendered before `{{KEY}}` secret placeholders. See [secrets](commands.md#secrets).
