# dotmod examples

A small dotfiles repo. Each module teaches one thing, from easy to complex. Each hook comes in
python (`_hook.py`) and bash (`_hook.sh`); if both are there, `_hook.py` runs. The
[docs](https://roworu.github.io/dotmod/examples/) explain them.

| Module | Teaches |
|---|---|
| `tmux` | the basics: a module mirrors `$HOME`, and dotmod links it |
| `git` | one config for every os, with `_<os>/` folders |
| `ssh` | secrets: encrypt part of a file or the whole file |
| `fonts` | a first hook: download a file, with a checksum |
| `llama` | build a program differently per machine, by profile |
| `zsh` | a bigger hook: plugins and a PATH built from what exists |
| `dotmod.toml` | profiles: which modules each machine gets |

To use a module, download it into your own repo and enable it:

```
curl -fsSL https://github.com/roworu/dotmod/archive/main.tar.gz | tar -xz -C ~/dotfiles/modules --strip-components=3 dotmod-main/examples/modules/tmux
dotmod --repo ~/dotfiles enable tmux
```
