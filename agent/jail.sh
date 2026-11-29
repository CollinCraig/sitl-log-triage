#!/usr/bin/env bash
# Start a command in the agent's jail (WSL, bubblewrap).
# Usage: jail.sh SANDBOX_DIR LOG_ID plain|baseline [COMMAND ARGS...]
# Default command: the MCP log server for that one log.
#
# Inside the jail there is: the system's /usr (read-only, for Python, numpy and pymavlink), the tool
# directory at /tool (read-only), ONE blinded log at /log/<id>.BIN (read-only), and with "baseline"
# the baseline's output for that log at /log/baseline.json. /tmp and /home are empty and in memory.
# There is no /mnt (so no Windows drive, no repository, no labels), no home directory of the real
# user, and no network: --unshare-all gives the jail its own empty network namespace.
set -euo pipefail
sandbox="${1:?sandbox dir}"; id="${2:?log id}"; variant="${3:?plain|baseline}"; shift 3
[[ "$id" =~ ^[0-9a-f]{12}$ ]] || { echo "jail.sh: bad log id" >&2; exit 2; }
log="$sandbox/logs/$id.BIN"
[ -f "$log" ] || { echo "jail.sh: no such log" >&2; exit 2; }
extra=(); server_args=("/log/$id.BIN")
case "$variant" in
  plain) ;;
  baseline) extra=(--ro-bind "$sandbox/baseline/$id.json" /log/baseline.json); server_args+=(/log/baseline.json) ;;
  *) echo "jail.sh: variant must be plain or baseline" >&2; exit 2 ;;
esac
[ "$#" -gt 0 ] || set -- python3 -u /tool/server.py "${server_args[@]}"
exec bwrap --unshare-all --die-with-parent --clearenv \
  --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 --symlink usr/bin /bin \
  --ro-bind /etc/ld.so.cache /etc/ld.so.cache \
  --proc /proc --dev /dev --tmpfs /tmp --tmpfs /home --dir /log \
  --ro-bind "$sandbox/tool" /tool --ro-bind "$log" "/log/$id.BIN" "${extra[@]}" \
  --setenv PATH /usr/bin --setenv HOME /tmp --setenv PYTHONDONTWRITEBYTECODE 1 --setenv LANG C.UTF-8 \
  --chdir /tmp "$@"
