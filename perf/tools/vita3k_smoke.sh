#!/bin/sh
# Functional smoke test only; Vita3K frame rates are not hardware performance data.
set -u
HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
. "$HERE/common.sh"
VPK=$1; TID=$2; SECS=\${3:-60}
OUT=\${OUT:-/tmp/v3k_$TID}
mkdir -p "$OUT"
export XDG_RUNTIME_DIR=\${XDG_RUNTIME_DIR:-/tmp/xdg}
mkdir -p -m 700 "$XDG_RUNTIME_DIR"
[ -x "$V3K/AppRun" ] || { echo "Vita3K not found: $V3K/AppRun" >&2; exit 2; }
rm -rf "$FS/ux0/app/$TID"
set +e
timeout "$SECS" xvfb-run -a -s "-screen 0 1280x720x24" "$V3K/AppRun" --frontend sdl -B Vulkan "$VPK" > "$OUT/vita3k.log" 2>&1
status=$?
set -e
echo "vita3k exit $status"
sed -n 's/.*export_sceClibPrintf\\]: //p' "$OUT/vita3k.log" | grep -v '^$' > "$OUT/app_console.txt" || true
cp "$FS"/ux0/data/bo1zombies/bo1_*.log "$OUT/" 2>/dev/null || true
grep -E 'installed successfully|Booting game|The app exited' "$OUT/vita3k.log" | sed 's/^\\[[^]]*\\] //' || true
grep -E 'command line:|clocks:|free user memory|zone pool|Com_ERROR' "$OUT/app_console.txt" | cut -c1-400 || true
if grep -q 'Could not find zone' "$OUT/app_console.txt"; then
  echo "VERDICT: PASS (engine init reached game-data load)"
else
  echo "VERDICT: CHECK $OUT/vita3k.log"
  exit 1
fi
