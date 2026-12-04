# dotmod

A dotfiles manager: modules, per-host profiles, reversible hooks and post-quantum age secrets,
"home-manager without nix". Python >= 3.11 sources, standard library only.

## install

Linux:

```
curl -fsSL https://github.com/roworu/dotmod/releases/latest/download/dotmod-linux-x86_64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
```

macos:

```
curl -fsSL https://github.com/roworu/dotmod/releases/latest/download/dotmod-macos-arm64 -o ~/.local/bin/dotmod && chmod +x ~/.local/bin/dotmod
```

Run the same command again to update.

`age` is bundled in the binary; set `DOTMOD_AGE=/path/to/age` to use your own instead (>= 1.3.0, `age-keygen` is looked up next to it). Sandboxed hooks additionally need `bwrap` (linux); run `dotmod doctor`
inside a repo to check.

## quick start

```
dotmod init ~/dotfiles         # repo, example module, pq key (save the printed passphrase)
dotmod new zsh                 # scaffold modules/zsh, put your files in it
dotmod enable zsh
dotmod plan                    # diff desired vs state
dotmod apply
```

## docs

- [commands](docs/commands.md): every command with examples and output
- [repo layout, modules, facts](docs/modules.md)
- [hooks](docs/hooks.md)
- [development](docs/development.md)

## how it compares

| | dotmod | GNU stow | chezmoi | yadm | home-manager |
|---|---|---|---|---|---|
| how files land in `$HOME` | symlinks (copies when rendered) | symlinks | copies | files live in `$HOME` (bare git) | symlinks into the nix store |
| templates / per-os | `{{if}}` blocks, `_<os>/` parts, facts | no | go templates | alternate files by name, templates | nix expressions |
| secrets | age (post-quantum default), whole files or `{{KEY}}` | no | age, gpg, password managers | gpg, age | via add-ons (sops-nix, agenix) |
| scripts | `install()`/`uninstall()` hooks, sandboxed, checked to mirror each other | no | run scripts | bootstrap script | activation scripts |
| undo | `dotmod remove` undoes exactly what it recorded | `stow -D` | manual / `chezmoi purge` | manual | generations rollback |
| installs packages | no | no | no | no | yes |
| needs | one binary | perl | one binary | git | nix |

dotmod is the middle ground: more than stow (templates, secrets, hooks, profiles), without
nix's declarative package management and learning curve. If you want reproducible package sets
too, use home-manager; if you only need symlinks, stow is enough.
