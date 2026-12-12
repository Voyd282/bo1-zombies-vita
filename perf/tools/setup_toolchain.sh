#!/bin/sh
# Install pinned VitaSDK and supporting libraries. Usage: sh setup_toolchain.sh [TC_DIR]
set -eu
TC=\${1:-\${TC:-$HOME/tc}}
mkdir -p "$TC/src" "$TC/vgl"
TC=$(cd "$TC" && pwd)
SDK_URL=https://github.com/vitasdk/autobuilds/releases/download/master-linux-v2.540/vitasdk-x86_64-linux-gnu-2026-05-24_12-05-02.tar.bz2
SDK_MD5=6cce66b6a54298ca3bed50fa07b24d26
say() { printf '\\n== %s\\n' "$*"; }
if [ ! -x "$TC/vitasdk/bin/arm-vita-eabi-gcc" ]; then
  curl -fL --retry 3 -o "$TC/vsdk.tar.bz2.tmp" "$SDK_URL"
  printf '%s  %s\\n' "$SDK_MD5" "$TC/vsdk.tar.bz2.tmp" | md5sum -c -
  mv "$TC/vsdk.tar.bz2.tmp" "$TC/vsdk.tar.bz2"
  tar -xjf "$TC/vsdk.tar.bz2" -C "$TC"
fi
export VITASDK="$TC/vitasdk" PATH="$TC/vitasdk/bin:$PATH"
fetch() {
  name=$1; url=$2; rev=$3
  if [ ! -d "$TC/src/$name/.git" ]; then git clone "$url" "$TC/src/$name"
  else git -C "$TC/src/$name" fetch --tags origin
  fi
  git -C "$TC/src/$name" checkout --detach "$rev"
  actual=$(git -C "$TC/src/$name" rev-parse --short=7 HEAD)
  expected=$(printf '%s' "$rev" | cut -c1-7)
  [ "$actual" = "$expected" ] || { echo "Wrong revision for $name: $actual" >&2; exit 1; }
}
fetch vitaGL https://github.com/Rinnegatamante/vitaGL.git a226645
fetch vitaShaRK https://github.com/Rinnegatamante/vitaShaRK.git df24065
fetch math-neon https://github.com/Rinnegatamante/math-neon.git 0faab81
fetch SceShaccCgExt https://github.com/Rinnegatamante/SceShaccCgExt.git 1021923
install -m 0644 "$TC/src/SceShaccCgExt/include/shacccg_ext.h" "$VITASDK/arm-vita-eabi/include/"
make -C "$TC/src/math-neon" install
make -C "$TC/src/vitaShaRK" install
build_vgl() {
  variant=$1; args=$2; d="$TC/vgl/work_$variant"
  rm -rf "$d"; mkdir -p "$d" "$TC/vgl/$variant"
  cp -R "$TC/src/vitaGL/." "$d/"
  (cd "$d" && make clean && make -j"\${JOBS:-$(getconf _NPROCESSORS_ONLN)}" $args)
  install -m 0644 "$d/libvitaGL.a" "$TC/vgl/$variant/libvitaGL.a"
}
build_vgl stock ""
build_vgl fast "TEXTURES_SPEEDHACK=1"
install -m 0644 "$TC/vgl/stock/libvitaGL.a" "$VITASDK/arm-vita-eabi/lib/libvitaGL.a"
install -m 0644 "$TC/src/vitaGL/source/vitaGL.h" "$VITASDK/arm-vita-eabi/include/"
cat > "$TC/env.sh" <<EOF
export TC="$TC"
export VITASDK="$TC/vitasdk"
export PATH="\\$VITASDK/bin:\\$PATH"
export VGL_STOCK="$TC/vgl/stock" VGL_FAST="$TC/vgl/fast"
export V3K="\\\${V3K:-$HOME/v3k/squashfs-root}"
export FS="\\\${FS:-\\\${XDG_DATA_HOME:-$HOME/.local/share}/Vita3K/Vita3K}"
EOF
say "Toolchain ready. Source $TC/env.sh"
