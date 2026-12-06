# dotmod

dotmod is a dotfiles manager with modules, per-host profiles, reversible hooks and post-quantum age
secrets. It is "home-manager without nix". It is written in Python (>= 3.11) and uses only the
standard library.

## install

linux:

```
curl -fsSL --create-dirs https://github.com/roworu/dotmod/releases/latest/download/dotmod-linux-x86_64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
```

macos:

```
curl -fsSL --create-dirs https://github.com/roworu/dotmod/releases/latest/download/dotmod-macos-arm64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
```

Run the same command again to update.

`age` is bundled in the binary. To use your own, set `DOTMOD_AGE=/path/to/age`. It must be >= 1.3.0,
and dotmod looks for `age-keygen` next to it. Sandboxed hooks also need `bwrap` (linux). To check,
run `dotmod doctor` inside a repo.

## quick start

```
dotmod init ~/dotfiles         # repo, example module, pq key (save the printed passphrase)
dotmod new zsh                 # scaffold modules/zsh, put your files in it
dotmod enable zsh
dotmod plan                    # diff desired vs state
dotmod apply
```

## docs

Read them at <https://roworu.github.io/dotmod/>, or in `docs/`.

- [commands](docs/commands.md): every command with examples and output
- [repo layout, modules, facts](docs/modules.md)
- [hooks](docs/hooks.md)
- [development](docs/development.md)

## how it compares

| | dotmod | stow | chezmoi | yadm | home-manager |
|---|---|---|---|---|---|
| files in `$HOME` | symlinks | symlinks | copies | real files | symlinks |
| templates | `{{if}}` blocks, facts | no | go templates | yes | nix |
| secrets | age, post-quantum | no | age, gpg | gpg, age | add-ons |
| scripts | sandboxed hooks | no | yes | bootstrap | yes |
| undo | `dotmod remove` | `stow -D` | manual | manual | rollback |
| needs | one binary | perl | one binary | git | nix |

dotmod is the middle ground between stow and home-manager. It does more than stow (templates,
secrets, hooks, profiles). Unlike home-manager, it does not install packages, and it has no nix learning curve.
If you want reproducible package sets too, use home-manager. If you only need symlinks, stow is
enough.
