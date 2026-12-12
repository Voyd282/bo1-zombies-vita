#!/bin/sh
# Shared, overridable paths for PS Vita development tools.
: "${TC:=$HOME/tc}"
: "${V3K:=$HOME/v3k/squashfs-root}"
: "${FS:=${XDG_DATA_HOME:-$HOME/.local/share}/Vita3K/Vita3K}"
export TC V3K FS
if [ -f "$TC/env.sh" ]; then . "$TC/env.sh"; fi
if [ -d "$TC/vitasdk/bin" ]; then
  VITASDK=${VITASDK:-$TC/vitasdk}
  PATH="$VITASDK/bin:$PATH"
  export VITASDK PATH
fi
