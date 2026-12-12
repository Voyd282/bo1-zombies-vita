#!/bin/sh
# Install the recorded Vita3K AppImage build; fail closed if its checksum changes.
set -eu
D=\${1:-$HOME/v3k}
mkdir -p "$D"
D=$(cd "$D" && pwd)
APP="$D/Vita3K.AppImage"
URL=https://github.com/Vita3K/Vita3K/releases/download/continuous/Vita3K-x86_64.AppImage
MD5=81a1125eca7fb9a51282decde848600a
if [ ! -f "$APP" ]; then
  curl -fL --retry 3 -o "$APP.tmp" "$URL"
  printf '%s  %s\\n' "$MD5" "$APP.tmp" | md5sum -c -
  mv "$APP.tmp" "$APP"
else
  printf '%s  %s\\n' "$MD5" "$APP" | md5sum -c -
fi
chmod +x "$APP"
[ -d "$D/squashfs-root" ] || (cd "$D" && ./Vita3K.AppImage --appimage-extract >/dev/null)
ICD=\${VULKAN_ICD:-/usr/share/vulkan/icd.d/lvp_icd.x86_64.json}
[ -f "$ICD" ] || ICD=/opt/lavapipe/lvp_icd.json
[ -f "$ICD" ] || { echo "Missing lavapipe ICD; install mesa-vulkan-drivers." >&2; exit 1; }
mkdir -p "$D/squashfs-root/share/vulkan/icd.d"
cp "$ICD" "$D/squashfs-root/share/vulkan/icd.d/"
ln -sfn /usr/share/fonts "$D/squashfs-root/share/fonts"
export XDG_RUNTIME_DIR=\${XDG_RUNTIME_DIR:-/tmp/xdg}
mkdir -p -m 700 "$XDG_RUNTIME_DIR"
"$D/squashfs-root/AppRun" --version | tail -1
echo "Vita3K ready: $D/squashfs-root"
