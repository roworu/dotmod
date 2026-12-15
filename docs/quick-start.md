# Quick start

```
dotmod init ~/dotfiles          # save the printed passphrase
cd ~/dotfiles
dotmod new zsh
cp ~/.zshrc modules/zsh/.zshrc  # a module mirrors $HOME
dotmod enable zsh
dotmod plan
```

```
Files  1 to change
  example
    + ~/.config/example/config
Conflicts  exist and aren't dotmod's: `apply --adopt` takes them over
  ! ~/.zshrc  zsh
```

dotmod never replaces a file it didn't make. `~/.zshrc` is the file you just copied, so let dotmod
take it over:

```
dotmod apply --adopt
```

`dotmod remove` undoes everything.
