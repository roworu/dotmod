# Link your first files

**You learn:** the basics. A module is a folder that mirrors `$HOME`. dotmod links its files into
place.

!!! tip "Ready to use"
    Download [`examples/modules/tmux`](https://github.com/roworu/dotmod/tree/main/examples/modules/tmux) into your repo and enable it.

    ```
    curl -fsSL https://github.com/roworu/dotmod/archive/main.tar.gz | tar -xz -C ~/dotfiles/modules --strip-components=3 dotmod-main/examples/modules/tmux
    dotmod --repo ~/dotfiles enable tmux
    ```

```
modules/tmux
├── README.md
└── .config/tmux/tmux.conf
```

## The module mirrors `$HOME`

The path inside the module is the path inside `$HOME`.

| In the repo | On your machine |
|---|---|
| `modules/tmux/.config/tmux/tmux.conf` | `~/.config/tmux/tmux.conf` |

```
--8<-- "examples/modules/tmux/.config/tmux/tmux.conf"
```

dotmod makes the missing folders, then makes `tmux.conf` a symlink to the file in your repo. You edit
the file in the repo, or through the link. Both change the same file.

`README.md` at the module root is for you. dotmod never links it. The same is true for
`module.toml` and for anything at the module root that starts with `_`.

## Try it

`enable` adds the module to the current profile. `plan` shows the changes and touches nothing.

```
dotmod enable tmux
dotmod plan
```

```
files (1)
  +link    ~/.config/tmux/tmux.conf
```

Then apply it:

```
dotmod apply
```

dotmod asks first. Add `--yes` to skip the question.

## Check on it

```
dotmod status
```

```
clean
```

`status` reports a link that is missing, broken or replaced, and a copy you edited. It exits 1 if
anything drifted.

## What if the file already exists?

dotmod never replaces a file it did not make. `plan` reports it, and `apply` refuses:

```
!conflict /home/you/.config/tmux/tmux.conf already exists and is not managed by dotmod
```

Move your old file into the module, then apply:

```
mv ~/.config/tmux/tmux.conf ~/dotfiles/modules/tmux/.config/tmux/tmux.conf
dotmod apply
```

## Undo

```
dotmod remove
```

dotmod records what it put in `$HOME`, so `remove` takes away exactly that.

## Next

The next example keeps one module for every os. See [one git config for every os](git.md).
