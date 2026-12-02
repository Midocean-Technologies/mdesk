#!/usr/bin/env bash
# mDesk admin helper for monitored Ubuntu machines: make GDM start Xorg sessions instead of
# Wayland (on Wayland the agent can't read the active window, idle time or take screenshots).
#
#   sudo /usr/share/mdesk/force-xorg.sh
#
# Sets WaylandEnable=false in /etc/gdm3/custom.conf (a backup is kept next to it). Takes effect
# at the next login. Not run by the package; an admin decides when to use it.
set -euo pipefail

CONF=/etc/gdm3/custom.conf

if [ "$(id -u)" -ne 0 ]; then
  echo "Run as root: sudo $0" >&2
  exit 1
fi
if [ ! -f "$CONF" ]; then
  echo "$CONF not found. Is GDM the display manager on this machine?" >&2
  exit 1
fi

cp -p "$CONF" "$CONF.mdesk-backup"

if grep -qE '^[[:space:]]*#?[[:space:]]*WaylandEnable[[:space:]]*=' "$CONF"; then
  sed -i -E 's/^[[:space:]]*#?[[:space:]]*WaylandEnable[[:space:]]*=.*/WaylandEnable=false/' "$CONF"
elif grep -q '^\[daemon\]' "$CONF"; then
  sed -i '/^\[daemon\]/a WaylandEnable=false' "$CONF"
else
  printf '\n[daemon]\nWaylandEnable=false\n' >> "$CONF"
fi

echo "WaylandEnable=false set in $CONF (backup: $CONF.mdesk-backup)."
echo "Users get an Xorg session at their next login (or after: sudo systemctl restart gdm3)."
