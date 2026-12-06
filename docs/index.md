# dotmod

dotmod is a dotfiles manager with modules, per-host profiles, reversible hooks and post-quantum age
secrets. It is "home-manager without nix". It is written in Python (>= 3.11) and uses only the
standard library.

A dotfiles repo holds `dotmod.toml` and a `modules/<name>/` folder per app. dotmod symlinks each
module's files into `$HOME`. It renders `{{KEY}}` placeholders and `*.age` files from age secrets. It
runs a module's `_hook.py` for anything that is not a file.

- Start with [install](install.md) and the [quick start](quick-start.md).
- Copy from the [examples](examples/index.md).
- Look up details in the [reference](commands.md).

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

## How it compares

| | dotmod | stow | chezmoi | yadm | home-manager |
|---|---|---|---|---|---|
| files in `$HOME` | symlinks | symlinks | copies | real files | symlinks |
| templates | `{{if}}` blocks, facts | no | go templates | yes | nix |
| secrets | age, post-quantum | no | age, gpg | gpg, age | add-ons |
| scripts | sandboxed hooks | no | yes | bootstrap | yes |
| undo | `dotmod remove` | `stow -D` | manual | manual | rollback |
| needs | one binary | perl | one binary | git | nix |

dotmod is the middle ground between stow and home-manager. It does more than stow (templates,
secrets, hooks, profiles). Unlike home-manager, it does not install packages, and it has no nix
learning curve. If you want reproducible package sets too, use home-manager. If you only need
symlinks, stow is enough.
