# dotmod

A dotfiles manager with modules, per-host profiles, hooks and post-quantum age secrets, in one binary.

1. `dotmod.toml` lists the modules of each profile. dotmod picks the profile for this machine.
2. Each file in `modules/<name>/` is linked into `$HOME`. A file with secrets becomes a copy.
3. A module's `_hook.py` or `_hook.sh` does what a file can't (downloads, builds).
4. `plan` shows the changes, `apply` makes them, `remove` undoes them.

Start with [install](install.md) and the [quick start](quick-start.md), then copy from the
[examples](examples.md). Reference: [commands](commands.md), [modules](modules.md), [hooks](hooks.md).
