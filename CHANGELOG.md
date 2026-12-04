# changelog

## 0.1.2

- release binaries can run hooks again: hook code runs with `python3` from `PATH` instead of dotmod itself
- a failed `live = true` hook (or any hook run without the sandbox) is undone and retried on the next `apply` instead of counting as installed
- a failing hook `install()` no longer stops the hooks after it: `apply` runs them all, lists the failed ones and exits 1

## 0.1.1

- a module now runs one hook: an `_<os>/` or part `_hook.py` replaces the common one instead of running in addition
- docs: hook layering, missing pages

## 0.1.0

- first release
