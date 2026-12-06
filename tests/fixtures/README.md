# fixtures

`repo/` is a mock dotfiles repo (it mirrors real-world layouts). Tests copy it to a temp dir and point `$HOME` and the state dir at temp dirs.

| module | covers |
|---|---|
| `plain` | symlinks, nested dirs, executable file, `README.md` never linked |
| `hooked` | `_hook.py` never linked, plain `install()`/`uninstall()` round trip |
| `templated` | `{{KEY}}` rendered copy, unknown placeholder kept as is (`vendored.js`) |
| `ghostty` | step 6, not implemented yet: `module.toml`, `_<os>/` parts |
| `ssh` | step 6, not implemented yet: inline `if/elif/else` blocks on `os` and a probed fact (`direct-connected`), mixed with a `{{KEY}}` placeholder |
| `git` / `git_windows` | same files in two modules (enable one or the other): `[includeIf]` driven by `{{WORK_DIR}}`, case-insensitive variant. Both ship `~/.config/git/work` with `{{WORK_EMAIL}}` |
| `zsh` | hook with helper `PARTS` run in order by `install()`, reversed by `uninstall()`. Hook output (`~/.zsh_paths`, `~/.zsh/plugins.zsh`) is not in the manifest |
| `fonts` | hook-only module (no linkable files) that writes under `~/.local/share` |
| `scripts` | links into `.local/bin` shared with other modules (dirs created once, removed when empty) |

Cases tests build on top of these: a foreign file already at a link target (must raise), a disabled module
still being undone, a crashing hook, the manifest after a partial run.

Profiles: `default` (plain, hooked, templated, zsh, fonts, scripts, git), `laptop` (extends default + ghostty, ssh).
`secrets.env.age` is not committed. Tests generate a key and encrypt at runtime.

