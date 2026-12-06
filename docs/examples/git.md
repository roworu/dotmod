# One git config for every os

**You learn:** how to keep one module for all systems and split only what differs, with `_linux/`,
`_macos/` and `_windows/` parts.

!!! tip "Ready to use"
    Download [`examples/modules/git`](https://github.com/roworu/dotmod/tree/main/examples/modules/git) into your repo and enable it. Then change the name and email in `.gitconfig`.

    ```
    curl -fsSL https://github.com/roworu/dotmod/archive/main.tar.gz | tar -xz -C ~/dotfiles/modules --strip-components=3 dotmod-main/examples/modules/git
    dotmod --repo ~/dotfiles enable git
    ```

Make one module per app, not one per os. The same settings go in the module root. What differs goes
in a folder named for the os.

```
modules/git
├── .gitconfig
├── _linux/.config/git/os
├── _macos/.config/git/os
└── _windows/.config/git/os
```

## The common part

```
--8<-- "examples/modules/git/.gitconfig"
```

This file is the same everywhere. Its last lines ask git to read `~/.config/git/os`. That file is
different on each os.

## The os parts

dotmod uses the folder that matches the os it runs on. It links that folder's files as if they sat
in the module root.

`_linux/.config/git/os`:

```
--8<-- "examples/modules/git/_linux/.config/git/os"
```

`_macos/.config/git/os`:

```
--8<-- "examples/modules/git/_macos/.config/git/os"
```

`_windows/.config/git/os`:

```
--8<-- "examples/modules/git/_windows/.config/git/os"
```

## Try it

```
dotmod plan
```

```
+link    /home/you/.gitconfig
+link    /home/you/.config/git/os (from _linux)
```

`plan` shows which part each file came from.

## Rules

- A file in `_<os>/` with the same path as a common file replaces it on that os.
- A file with a path that is not in the common tree is added on that os only.
- Only the folder for the current os is read. The others are ignored.

## For one line, use a condition

A part is too much for one changed line. Put a condition block in the file instead:

```
[core]
	editor = vim
{{if os == "windows"}}
	sshCommand = C:/Windows/System32/OpenSSH/ssh.exe
{{end}}
```

The block markers must be on their own lines. A file with a block becomes a rendered copy, not a
symlink, so you must run `apply` after each edit. Use a part when you want to keep the symlink.

For other splits, see [facts and conditions](../modules.md#facts-and-conditions). The
[next example](ssh.md) keeps secrets out of the repo.
