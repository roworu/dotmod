# dotmod

A dotfiles manager with modules, per-host profiles, reversible hooks and post-quantum age secrets.
"home-manager without nix", in one binary.

**Docs:** <https://roworu.github.io/dotmod/>

## Features

- symlinks module files into `$HOME`, and `dotmod remove` undoes exactly that
- one module per app, with `_linux/`, `_macos/` and `_windows/` parts
- profiles per machine, and facts for `{{if}}` blocks
- secrets with age (post-quantum), as `{{KEY}}` placeholders or whole `.age` files
- sandboxed `_hook.py` hooks for anything that is not a file

## How it works

```mermaid
flowchart TD
  subgraph inputs["inputs"]
    cli["command line<br>--repo, --profile, --fact"]
    toml["dotmod.toml<br>profiles, secrets, probes"]
    mods["modules/&lt;name&gt;/<br>module.toml, files, _&lt;os&gt;/, parts, _hook.py"]
    sec["secrets.env.age, *.age files"]
    mfacts["facts.toml in the state dir"]
  end

  toml --> prof["1. pick the profile<br>--profile, else the hostname, else default<br>merge extends"]
  cli --> prof
  prof --> facts["2. resolve facts, last wins<br>built-in, probes, profile facts,<br>facts.toml, --fact"]
  mfacts --> facts
  prof --> sel["3. select modules<br>add depends, check conflicts,<br>skip other platforms"]
  mods --> sel
  sel --> layer["4. layer files, later wins<br>common minus exclude, then _&lt;os&gt;/,<br>then parts whose when matches"]
  facts --> layer
  layer --> render["5. read each file<br>condition blocks, then placeholders,<br>decrypt .age"]
  sec -- "decrypted in memory,<br>passphrase on the tty" --> render
  render --> kind{"blocks, a known placeholder,<br>or an .age file?"}
  kind -- no --> link["symlink to the repo file"]
  kind -- yes --> copy["rendered copy<br>.age files get mode 0600"]

  link --> plan["6. plan: diff against state<br>+link, ~render, -remove, !conflict,<br>hook previews, lint warnings"]
  copy --> plan
  state[("state dir<br>state.json, managed_hooks, hooks/")] --> plan
  plan --> ask{"apply: confirm?<br>--yes skips"}
  ask -- yes --> unhook["7. uninstall stale hooks<br>with the stored source"]
  unhook --> files["8. write files<br>refuse a foreign file,<br>update state.json after each"]
  files --> hook["9. install changed hooks<br>source or facts changed"]
  hook --> live{"live = true,<br>or no bwrap?"}
  live -- no --> bwrap["bwrap sandbox<br>$HOME as overlay, no network<br>unless network = true,<br>commit changes after the check"]
  live -- yes --> trace["traced, not sandboxed<br>audit hook records writes"]

  files --> home["$HOME"]
  bwrap --> home
  trace --> home
  files -- "path, kind, hash" --> state
  hook -- "source, touched paths, leftovers" --> state
  state --> remove["dotmod remove<br>driven by state only"]
  remove -- "undoes exactly that" --> home
```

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
dotmod enable zsh
dotmod plan
dotmod apply
```

See the [docs](https://roworu.github.io/dotmod/examples/) for examples.

## Development

See [docs/development.md](docs/development.md) and [CHANGELOG.md](CHANGELOG.md).
