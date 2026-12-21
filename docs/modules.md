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

## One machine only

If `dotmod.local.toml` is next to `dotmod.toml`, its list replaces the profile's modules on this
machine. Here only `ssh` is enabled, whatever the profile has:

```toml
modules = ["ssh"]
```

Don't commit it: `init` adds it to `.gitignore`, in an older repo add it yourself. With `--profile`
the file is ignored.

`dotmod enable --local NAME` and `dotmod disable --local NAME` edit the list. If there is no file yet,
`enable --local` starts with only that module, `disable --local` with the profile's modules without it.

## Files

`modules/<name>/` mirrors `$HOME`: `modules/zsh/.zshrc` is linked to `~/.zshrc`. Not linked:
`module.toml`, `README.md` and anything starting with `_` at the module root, and tool caches
(`__pycache__`, ...).

Files for one os go in `_linux/`, `_macos/` or `_windows/`, which mirror `$HOME` too. A file there
replaces the common file with the same path.

## module.toml

Every key is optional.

```toml
description = "ghostty terminal"
platforms = ["linux", "macos"]   # skipped elsewhere
requires = ["ghostty"]           # `doctor` warns if missing
exclude = ["*.log"]              # common files to skip

[os.windows]                     # override any key on one os
exclude = [".config/ghostty/*"]
```
