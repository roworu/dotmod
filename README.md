# dotmod

A dotfiles manager with modules, per-host profiles, hooks and post-quantum age secrets.
"home-manager without nix", in one binary.

**Docs:** <https://roworu.github.io/dotmod/>

## Features

- symlinks module files into `$HOME`, and `dotmod remove` undoes exactly that
- one module per app, with `_linux/`, `_macos/` and `_windows/` folders
- profiles per machine
- secrets with age (post-quantum), as `{{KEY}}` placeholders or whole `.age` files
- plain python `_hook.py` or bash `_hook.sh` hooks for anything that is not a file

## Install

linux:

```
curl -fsSL --create-dirs https://github.com/roworu/dotmod/releases/latest/download/dotmod-linux-x86_64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
```

macos:

```
curl -fsSL --create-dirs https://github.com/roworu/dotmod/releases/latest/download/dotmod-macos-arm64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
```

Run the same command again to update.

## Quick start

```
dotmod init ~/dotfiles   # save the printed passphrase
cd ~/dotfiles
dotmod new zsh           # put your files in modules/zsh
$EDITOR dotmod.toml      # add "zsh" to modules
dotmod plan
dotmod apply
```

See the [docs](https://roworu.github.io/dotmod/examples/) for examples.

## Development

See [docs/development.md](docs/development.md) and [CHANGELOG.md](CHANGELOG.md).
