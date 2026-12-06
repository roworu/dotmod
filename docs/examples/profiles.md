# Machines and profiles

**You learn:** how to give each machine its own modules and facts.

A profile is a list of modules, and it can set facts. This is the `dotmod.toml` that goes with the
other examples.

!!! tip "Ready to use"
    [`examples/dotmod.toml`](https://github.com/roworu/dotmod/blob/main/examples/dotmod.toml) uses the modules from the other examples.

```toml
--8<-- "examples/dotmod.toml"
```

- `default` has five modules and sets `gpu = "none"`.
- `workstation` extends `default`. It adds `llama` and changes `gpu` to `"cuda"`.

## Which profile is used

1. `--profile NAME`, if you pass it.
2. A profile with the name of the machine's hostname.
3. `default`.

So a machine named `workstation` gets the `workstation` profile with no flag. On any other machine,
use `dotmod --profile workstation ...`.

## Change a profile

```
dotmod --profile default enable llama
dotmod --profile default disable llama
```

`enable` and `disable` edit `modules = [...]` in `dotmod.toml`.

## Machine-only facts

A fact in a profile is shared by every machine that uses the profile. To differ on one machine
without a new profile, set the fact for this machine:

```
dotmod facts set gpu vulkan
```

dotmod stores it outside the repo, in `~/.local/state/dotmod/facts.toml`. It beats the profile's value.

See [facts and conditions](../modules.md#facts-and-conditions) for all four places a fact can come
from.
