#!/usr/bin/env bash
# List arducopter processes with start time, parent and work directory. Read-only.
for p in $(pgrep -x arducopter); do
  ps -o pid=,ppid=,lstart=,etime= -p "$p"
  echo "   cwd: $(readlink "/proc/$p/cwd")"
done
date
