# the python that builds the release binaries, the same locally and in CI
export UV_PYTHON := trim(read(".python-version"))

set positional-arguments

exe := if os() == "windows" { ".exe" } else { "" }
sep := if os() == "windows" { ";" } else { ":" }
run := "uv run --no-project --isolated"

# list the recipes
default:
    @just --list

# all tests that need no build: unit, then e2e
test-all: test-unit test-e2e

# unit tests on the host; args go to pytest
test-unit *args:
    {{run}} --with pytest python -m pytest tests/unit "$@"

# e2e tests in a container (podman); args go to pytest, e.g. -k hooks -x
test-e2e *args:
    podman build -q -f tests/e2e/Containerfile -t dotmod-e2e .
    # the hostname tests change the hostname in a new user namespace (`unshare -u -r`), hence the relaxed options
    podman run --rm --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
        --cap-add SYS_ADMIN dotmod-e2e "$@"

# build the release binary into dist/, with age bundled (needs go)
build:
    mkdir -p dist/bin
    cd tools/age && go build -o ../../dist/bin/ filippo.io/age/cmd/age filippo.io/age/cmd/age-keygen
    echo "from dotmod.cli import main; main()" > dist/entry.py
    # --refresh-package: uv would reuse a cached dotmod when only src/ changed
    {{run}} --refresh-package dotmod --with . --with pyinstaller pyinstaller --noconfirm --onefile --name dotmod \
        --copy-metadata dotmod --specpath dist --workpath dist/build \
        --add-binary "bin/age{{exe}}{{sep}}bin" --add-binary "bin/age-keygen{{exe}}{{sep}}bin" dist/entry.py

# some tests import the dotmod package, but the `dotmod` they run is the first on PATH: PATH is set
# inside `uv run` so that is the built binary, plus the age we built
binary_pytest := run + " --refresh-package dotmod --with . --with pytest --with pexpect " + \
    "sh -c 'PATH=\"$PWD/dist/bin:$PWD/dist:$PATH\" exec python -m pytest \"$@\"' sh"

# e2e tests on the host against the binary from `just build`
[linux]
test-binary:
    # the bundled age always wins over PATH, so a fake old age on PATH can't be tested
    {{binary_pytest}} tests/e2e \
        --deselect tests/e2e/test_keys.py::test_old_age_on_path_is_a_hard_stop_with_install_hints

# e2e hook tests on the host against the binary from `just build`
[macos]
test-binary:
    # the other tests assume linux (_linux folders, hostname profile)
    {{binary_pytest}} tests/e2e/test_hooks.py

# build the docs site into site/
docs:
    {{run}} --with mkdocs-material --with "mkdocs<2" mkdocs build --strict

# print a version's CHANGELOG.md section, fail if there is none
notes version:
    @awk -v v="$1" '/^## /{p = ($2 == v); next} p; p && NF {found = 1} END {exit !found}' CHANGELOG.md \
        || { echo "no CHANGELOG.md section for $1" >&2; exit 1; }
