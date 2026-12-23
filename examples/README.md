# dotmod examples

A small dotfiles repo. Each module teaches one thing, from easy to complex. Each hook comes in
python (`_hook.py`) and bash (`_hook.sh`); if both are there, `_hook.py` runs. The
[docs](https://roworu.github.io/dotmod/examples/) explain them.

| Module | Teaches |
|---|---|
| `tmux` | the basics: a module mirrors `$HOME`, and dotmod links it; `exclude` keeps notes out |
| `git` | one config for every os, with `_<os>/` folders |
| `ssh` | secrets: encrypt part of a file or the whole file |
| `fonts` | a first hook: download a file, with a checksum |
| `uv` | a hook that runs on every apply, to stay on the latest release |
| `settings` | a hook per os, reading its list from `_data/` |
| `zsh` | a bigger hook: plugins, a PATH built from what exists, and a note for you |
| `llama` | build a program per machine: profiles, per-os and per-profile tools, a module it needs |
| `dotmod.toml` | profiles: which machines exist |

To use a module, download it into your own repo and add its name to `modules` in
`dotmod.toml`:

```
curl -fsSL https://github.com/roworu/dotmod/archive/main.tar.gz | tar -xz -C ~/dotfiles/modules --strip-components=3 dotmod-main/examples/modules/tmux
```
