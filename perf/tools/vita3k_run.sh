#!/bin/sh
# Functional/crash check only. Never use emulator frame times as Vita performance data.
set -eu
HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
. "$HERE/common.sh"
TID=$1; SECS=$2; EXTRA=\${3:-}; SHOT=\${4:-30}
OUT=\${OUT:-/tmp/v3k_run_$TID}
CMD="$FS/ux0/app/$TID/bench/cmdline.txt"
[ -x "$V3K/AppRun" ] || { echo "Vita3K not found: $V3K/AppRun" >&2; exit 2; }
[ "$SECS" -gt 0 ] && [ "$SHOT" -gt 0 ] || { echo "seconds and screenshot interval must be positive" >&2; exit 2; }
rm -rf "$OUT"; mkdir -p "$OUT/shots"
export XDG_RUNTIME_DIR=\${XDG_RUNTIME_DIR:-/tmp/xdg}
mkdir -p -m 700 "$XDG_RUNTIME_DIR"
RESTORE=0; XPID=; VPID=
cleanup() {
  status=$?
  if [ "$RESTORE" -eq 1 ] && [ -f "$OUT/cmdline.orig.txt" ]; then cp "$OUT/cmdline.orig.txt" "$CMD"; fi
  [ -z "$VPID" ] || { kill "$VPID" 2>/dev/null || true; wait "$VPID" 2>/dev/null || true; }
  [ -z "$XPID" ] || kill "$XPID" 2>/dev/null || true
  exit "$status"
}
trap cleanup EXIT HUP INT TERM
if [ -n "$EXTRA" ]; then
  [ -f "$CMD" ] || { echo "No $CMD (only BENCH apps accept extra cmdline)" >&2; exit 2; }
  cp "$CMD" "$OUT/cmdline.orig.txt"; RESTORE=1
  printf '\\n%s\\n' "$EXTRA" >> "$CMD"
fi
touch "$OUT/.start"
DISP=:\${DISP:-77}
Xvfb "$DISP" -screen 0 1280x720x24 >/dev/null 2>&1 & XPID=$!
sleep 2
DISPLAY=$DISP "$V3K/AppRun" --frontend sdl -B Vulkan -r "$TID" > "$OUT/vita3k.log" 2>&1 & VPID=$!
t=0
while [ "$t" -lt "$SECS" ] && kill -0 "$VPID" 2>/dev/null; do
  sleep "$SHOT"; t=$((t + SHOT))
  DISPLAY=$DISP import -window root "$OUT/shots/t$(printf '%04d' "$t").png" 2>/dev/null || true
done
kill "$VPID" 2>/dev/null || true; wait "$VPID" 2>/dev/null || true; VPID=
kill "$XPID" 2>/dev/null || true; XPID=
if [ "$RESTORE" -eq 1 ]; then cp "$OUT/cmdline.orig.txt" "$CMD"; RESTORE=0; fi
sed -n 's/.*export_sceClibPrintf\\]: //p' "$OUT/vita3k.log" | grep -v '^$' > "$OUT/app_console.txt" || true
find "$FS/ux0/data/bo1zombies" -maxdepth 1 -name '*.log' -newer "$OUT/.start" -exec cp {} "$OUT/" \\; 2>/dev/null || true
{
  echo "ran $t seconds of $SECS"
  if [ "$t" -lt "$SECS" ]; then echo "EMULATOR/APP EXITED EARLY"; fi
  grep -aE 'Com_ERROR|Script runtime error|script compile error|ERROR: Bad|Unhandled|Sys_Error|abort|crash' "$OUT/app_console.txt" | grep -v 'is missing' | head -20 || true
  grep -aE 'Abort|exception|Unimplemented|crash' "$OUT/vita3k.log" | sed 's/^\\[[^]]*\\] //' | sort | uniq -c | sort -rn | head -10 || true
  grep -aE 'BO1_BENCH' "$OUT/app_console.txt" | tail -3 || true
  grep -a 'BO1_FRAMEPERF' "$OUT/app_console.txt" | tail -1 | cut -c1-120 || true
} > "$OUT/verdict.txt"
cat "$OUT/verdict.txt"; ls "$OUT/shots" | tail -3
