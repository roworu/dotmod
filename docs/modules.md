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
