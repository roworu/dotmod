#!/bin/sh
# build the image from the working tree and run the suite; extra args go to pytest, e.g. -k hooks -x
set -e
cd "$(dirname "$0")/../.."
podman build -q -f tests/e2e/Containerfile -t dotmod-e2e .
# the hostname tests change the hostname in a new user namespace (`unshare -u -r`), hence the relaxed options
exec podman run --rm --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
    --cap-add SYS_ADMIN dotmod-e2e "$@"
