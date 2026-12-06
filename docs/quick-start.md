# Quick start

This page makes a repo, adds one module and applies it. Every command is in the
[command reference](commands.md).

## 1. Make the repo

```
dotmod init ~/dotfiles
```

This writes `dotmod.toml`, an example module and a post-quantum age key. The passphrase is printed
once. Save it in your password manager.

```
~/dotfiles
├── dotmod.toml
├── recipients.txt
└── modules/example/.config/example/config
```

```toml
# dotmod.toml
[secrets]
file = "secrets.env.age"
recipients = "recipients.txt"

[profiles.default]
modules = ["example"]
```

## 2. Add a module

A module is a folder in `modules/` that mirrors `$HOME`. To manage `~/.zshrc`, put the file at
`modules/zsh/.zshrc`.

```
cd ~/dotfiles
dotmod new zsh
cp ~/.zshrc modules/zsh/.zshrc
dotmod enable zsh
```

`enable` adds `"zsh"` to `modules` in `dotmod.toml`.

## 3. Look, then apply

`plan` shows the changes and touches nothing.

```
dotmod plan
```

```
files (1)
  +link    ~/.config/example/config
conflicts (1)
  !conflict ~/.zshrc already exists and is not managed by dotmod
```

dotmod will not replace a file it does not manage. Move the old file away, then apply.

```
mv ~/.zshrc ~/.zshrc.bak
dotmod apply
```

## 4. Undo

```
dotmod remove
```

dotmod records what it put in `$HOME`, so `remove` undoes exactly that.

## Next

- [Examples](examples/index.md) for common setups.
- [Repo layout and modules](modules.md) for every `module.toml` key.
