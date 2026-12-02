#!/bin/sh
# build the image from the working tree and run the suite; extra args go to pytest, e.g. -k hooks -x
set -e
cd "$(dirname "$0")/../.."
podman build -q -f tests/e2e/Containerfile -t dotmod-e2e .
# bwrap inside the container needs nested user namespaces, hence the relaxed seccomp/apparmor
exec podman run --rm --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
    --cap-add SYS_ADMIN dotmod-e2e "$@"
