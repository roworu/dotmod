# Build llama.cpp for your gpu

**You learn:** facts. A fact is a named value for a machine. Here the fact `gpu` decides how a
program is compiled and which launcher script is linked.

!!! tip "Ready to use"
    Download [`examples/modules/llama`](https://github.com/roworu/dotmod/tree/main/examples/modules/llama) into your repo and enable it. You need `cmake` and a C++ compiler. For `cuda`, you also need the CUDA toolkit.

    ```
    curl -fsSL https://github.com/roworu/dotmod/archive/main.tar.gz | tar -xz -C ~/dotfiles/modules --strip-components=3 dotmod-main/examples/modules/llama
    dotmod --repo ~/dotfiles enable llama
    ```

```
modules/llama
├── module.toml
├── _hook.py
├── .local/bin/llama-serve
└── _cuda/.local/bin/llama-serve
```

## Set the fact

A fact must have a value before a module uses it. This profile sets it:

```toml
--8<-- "examples/dotmod.toml"
```

`workstation` extends `default` and sets `gpu = "cuda"`. You can set it in other places too. From
lowest to highest priority:

1. a probe (a command whose exit code is the value)
2. `facts` in a profile
3. `dotmod facts set gpu vulkan`, stored for this machine
4. `dotmod apply --fact gpu=vulkan`, for one run

## `module.toml`

```toml
--8<-- "examples/modules/llama/module.toml"
```

- `requires` makes `dotmod doctor` warn if `cmake` is missing.
- `[[part]]` adds the `_cuda/` folder only when `gpu` is `cuda`. A file there replaces the common
  file with the same path.

## Use 1: a different file

=== "common"

    ```sh
    --8<-- "examples/modules/llama/.local/bin/llama-serve"
    ```

=== "_cuda"

    ```sh
    --8<-- "examples/modules/llama/_cuda/.local/bin/llama-serve"
    ```

With `gpu = "cuda"`, `~/.local/bin/llama-serve` is the second script. It adds `-ngl 99`, which puts
every layer on the gpu. With any other value, it is the first one.

## Use 2: a different build

```python
--8<-- "examples/modules/llama/_hook.py"
```

dotmod gives every hook the facts as environment variables, named `DOTMOD_<NAME>`. The hook reads
`DOTMOD_GPU` and turns it into cmake flags:

| `gpu` | cmake flag |
|---|---|
| `none` | none, a cpu build (on macos, metal is on by default) |
| `cuda` | `-DGGML_CUDA=ON` |
| `vulkan` | `-DGGML_VULKAN=ON` |

Any other value stops the hook with a message. The hook also:

- asks GitHub for the latest release and downloads its source
- builds in a temporary folder, so nothing but the two programs is left behind
- copies `llama-server` and `llama-cli` to `~/.local/share/llama.cpp`
- removes that folder in `uninstall()`

## Try it

```
dotmod plan
dotmod apply
```

Change the value later:

```
dotmod facts set gpu vulkan
dotmod apply
```

A fact changed, so dotmod re-runs the hook. It runs `uninstall()` and then `install()`, which
builds again with the new flag. The launcher script switches too.

!!! note
    The build can take a long time.

!!! warning
    `uninstall()` removes the build. If a later `install()` fails, the old build is already gone.
    Run `dotmod hook llama check` first on a new machine.

## Update to a new release

The hook source does not change when llama.cpp makes a new release, so `apply` does not build
again by itself. To build the latest release:

```
dotmod apply --force
```

`--force` re-runs every hook, not only this one.

## Make it your own

- To pin one release, set `TAG` to its name, like `"b13023"`, instead of asking GitHub.
- Add a value, like `rocm`, to `GPU_FLAGS`. Add a `_rocm/` part with a `[[part]]` and
  `when = { gpu = "rocm" }` if it needs its own launcher.
