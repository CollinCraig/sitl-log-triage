#!/usr/bin/env bash
# GNU tar, gzip and sha256sum. Supply the parent of blind/ and an output directory.
set -euo pipefail
source_dir=$(realpath "${1:?directory containing blind/}")
mkdir -p "${2:?output directory}"
out=$(realpath "$2")
name=sitl-log-triage-v2-holdout-blind-bins.tar.gz
# Validate the file set and public digests before packing.
python3 - "$source_dir/blind" "$(dirname "$0")/../published/v4/holdout/inventory.json" <<'PY'
import hashlib, json, sys
from pathlib import Path
directory, manifest = map(Path, sys.argv[1:])
rows = json.loads(manifest.read_bytes())
if len(rows) != 40 or {p.name for p in directory.iterdir()} != {f"{key}.BIN" for key in rows}:
    raise SystemExit("unexpected binary inventory")
for key, row in rows.items():
    path = directory / f"{key}.BIN"
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != row["bin_sha256"]:
        raise SystemExit(f"binary digest mismatch: {key}")
PY
tmp=$(mktemp "$out/.v2-archive.XXXXXXXX")
trap 'rm -f "$tmp"' EXIT
(
    cd "$source_dir"
    export LC_ALL=C
    tar --format=ustar --mtime=@0 --owner=0 --group=0 --numeric-owner --mode=0644 -cf - blind/*.BIN
) | gzip -n -6 > "$tmp"
mv "$tmp" "$out/$name"
(cd "$out" && sha256sum "$name" > "$name.sha256")
