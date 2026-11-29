#!/usr/bin/env bash
# Run a command in a private network namespace: its own loopback, no route to anything else.
# A simulator started inside cannot reach, or be reached by, any other process on this machine.
# Usage: scripts/netns-run.sh COMMAND [ARGS...]
#
# Two steps, because bringing the loopback up needs namespace root and scripts/sitl-up of
# precision-landing-lab refuses to run as root: the outer namespace maps the user to root and
# brings lo up, the inner user namespace maps back to the normal user id.
set -euo pipefail
[ "$#" -ge 1 ] || { echo "usage: netns-run.sh COMMAND [ARGS...]" >&2; exit 2; }
uid="$(id -u)"; gid="$(id -g)"
[ "$uid" -ne 0 ] || { echo "netns-run.sh: do not run as root" >&2; exit 2; }
export NETNS_UID="$uid" NETNS_GID="$gid"
exec unshare -Urn bash -c '
  set -euo pipefail
  ip link set lo up
  exec unshare -U --map-user="$NETNS_UID" --map-group="$NETNS_GID" bash -c '"'"'
    set -euo pipefail
    # Proof for the job log: this namespace has only a loopback interface.
    links="$(ip -o link show | wc -l)"
    [ "$links" -eq 1 ] || { echo "netns-run.sh: expected only lo, found $links interfaces" >&2; exit 3; }
    [ "$(id -u)" -eq "$NETNS_UID" ] || { echo "netns-run.sh: user id is not mapped back" >&2; exit 3; }
    echo "netns-run.sh: private network namespace $(readlink /proc/self/ns/net), interfaces: lo only"
    exec "$@"
  '"'"' inner "$@"
' outer "$@"
