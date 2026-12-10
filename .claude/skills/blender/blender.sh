#!/bin/bash
# Headless Blender launcher for cloud sessions.
#   blender.sh                          -> install if missing, print version
#   blender.sh -P script.py -- args...  -> run a bpy script headless
# Installs Ubuntu's blender + numpy (glTF export) + xvfb/mesa (EEVEE/Workbench) on first use.
set -e
PKGS="blender python3-numpy xvfb xauth libgl1-mesa-dri"
if ! dpkg -s $PKGS >/dev/null 2>&1; then
  SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
  echo "[blender.sh] installing: $PKGS" >&2
  $SUDO env DEBIAN_FRONTEND=noninteractive apt-get update -qq >&2
  $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends $PKGS >&2
fi
if [ $# -eq 0 ]; then
  blender --version | head -1
  exit 0
fi
exec xvfb-run -a -s "-screen 0 1280x1024x24" \
  blender -b --factory-startup --python-exit-code 1 "$@"
