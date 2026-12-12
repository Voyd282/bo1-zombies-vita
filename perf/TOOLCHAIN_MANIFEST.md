# Toolchain manifest

Recorded versions and reproducible installation instructions for the Linux
PS Vita development environment.

## Build environment

| Item | Value |
| --- | --- |
| OS / architecture | Ubuntu 24.04 x86_64 |
| Host dependencies | curl, git, make, gcc/g++, bzip2, Python 3 |
| VitaSDK | autobuild `master-linux-v2.540`, archive dated 2026-05-24 |
| VitaSDK archive MD5 | `6cce66b6a54298ca3bed50fa07b24d26` |
| arm-vita-eabi-gcc | 15.2.0 (recorded build) |
| vitaGL | `a226645` |
| vitaShaRK | `df24065` |
| math-neon | `0faab81` |
| SceShaccCgExt | `1021923` |

`perf/tools/setup_toolchain.sh` verifies the SDK archive and checks out each
supporting library at its recorded revision. It writes `$TC/env.sh`.

## Vita3K

| Item | Value |
| --- | --- |
| Recorded build | v0.2.1 build 4545-418c5bb0 |
| Recorded AppImage MD5 | `81a1125eca7fb9a51282decde848600a` |
| Runtime | Xvfb and Mesa lavapipe (software Vulkan) |
| Default extracted path | `$HOME/v3k/squashfs-root` |
| Default data path | `${XDG_DATA_HOME:-$HOME/.local/share}/Vita3K/Vita3K` |

The download URL is the moving upstream `continuous` release. The installer
fails closed if the downloaded file no longer matches the recorded MD5. Verify
a new build and checksum before changing this pin.

Vita3K is for install/boot/crash checks only. Its software-rendered frame rates
are not performance evidence for physical Vita hardware.

## Game renderer

BO1 Zombies uses SceGxm directly, not vitaGL. The vitaGL build is a separate
SDK/link smoke test, not an optimization path for the game's renderer.

## Shared path overrides

All environment-aware scripts source `perf/tools/common.sh`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `TC` | `$HOME/tc` | VitaSDK and library installation |
| `V3K` | `$HOME/v3k/squashfs-root` | Extracted Vita3K runtime |
| `FS` | `${XDG_DATA_HOME:-$HOME/.local/share}/Vita3K/Vita3K` | Vita3K virtual filesystem |

Override these variables in a shell or CI job; no script edits are needed.
