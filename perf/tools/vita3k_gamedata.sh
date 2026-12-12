#!/bin/sh
# Install user-supplied BO1 data into Vita3K. Game assets are never committed.
set -eu
HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
. "$HERE/common.sh"
SRC=\${1:-/mnt/project-files}
SHACC=\${2:-}
TMP=\${TMP:-\${TMPDIR:-/tmp}/bo1zombies-gamedata}
mkdir -p "$TMP" "$FS/ux0/data" "$FS/ur0/data"
set -- "$SRC"/bo1zombies.zip.0*
[ -f "$1" ] || { echo "No split archives found in $SRC" >&2; exit 2; }
cat "$SRC"/bo1zombies.zip.0* > "$TMP/bo1zombies.zip"
rm -rf "$FS/ux0/data/bo1zombies"
python3 -I - "$TMP/bo1zombies.zip" "$FS/ux0/data" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    for item in z.infolist():
        name = item.filename
        if name.endswith(('.vpk', '.log')):
            continue
        if '..' in name or name.startswith('/'):
            raise ValueError('unsafe archive path: ' + name)
        z.extract(item, sys.argv[2])
PY
if [ -n "$SHACC" ]; then install -m 0644 "$SHACC" "$FS/ur0/data/libshacccg.suprx"; fi
[ -f "$FS/ur0/data/libshacccg.suprx" ] || echo "WARNING: libshacccg.suprx missing"
rm -f "$TMP/bo1zombies.zip"
du -sh "$FS/ux0/data/bo1zombies"
