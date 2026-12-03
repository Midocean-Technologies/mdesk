#!/usr/bin/env bash
# mDesk admin helper: turn on the mDesk GNOME Shell extension (mdesk-helper@mdesk.app) for every
# user of this computer, so the agent can see which app is in front on Wayland.
#
#   sudo /usr/share/mdesk/enable-gnome-extension.sh          # default for all users
#   sudo /usr/share/mdesk/enable-gnome-extension.sh --lock   # and stop users turning it off
#
# Writes a dconf system database ("local") with org.gnome.shell enabled-extensions and
# disable-user-extensions=false. Users who already chose their own extensions keep their list
# unless --lock is used; --lock also fixes the list to the extensions named below plus mDesk.
# EXTRA_EXTENSIONS="a@b c@d" adds more extensions to that list. Takes effect at the next login.
# Not run by the package; an admin decides when to use it.
set -euo pipefail

UUID=mdesk-helper@mdesk.app
LOCK=0
[ "${1:-}" = "--lock" ] && LOCK=1

if [ "$(id -u)" -ne 0 ]; then
  echo "Run as root: sudo $0 [--lock]" >&2
  exit 1
fi
if [ ! -f "/usr/share/gnome-shell/extensions/$UUID/metadata.json" ]; then
  echo "The mDesk extension is not installed (install the mDesk .deb first)." >&2
  exit 1
fi
command -v dconf >/dev/null || { echo "dconf not found (apt install dconf-cli)." >&2; exit 1; }

list="'$UUID'"
for ext in ${EXTRA_EXTENSIONS:-}; do
  list="$list, '$ext'"
done

mkdir -p /etc/dconf/profile /etc/dconf/db/local.d/locks
PROFILE=/etc/dconf/profile/user
if [ ! -f "$PROFILE" ]; then
  printf 'user-db:user\nsystem-db:local\n' > "$PROFILE"
elif ! grep -q '^system-db:local$' "$PROFILE"; then
  cp -p "$PROFILE" "$PROFILE.mdesk-backup"
  echo 'system-db:local' >> "$PROFILE"
fi

cat > /etc/dconf/db/local.d/00-mdesk-extension <<CONF
# Written by mDesk enable-gnome-extension.sh
[org/gnome/shell]
enabled-extensions=[$list]
disable-user-extensions=false
CONF

if [ "$LOCK" -eq 1 ]; then
  printf '/org/gnome/shell/enabled-extensions\n/org/gnome/shell/disable-user-extensions\n' \
    > /etc/dconf/db/local.d/locks/00-mdesk-extension
else
  rm -f /etc/dconf/db/local.d/locks/00-mdesk-extension
fi

dconf update
echo "mDesk extension enabled by default$([ "$LOCK" -eq 1 ] && echo ' and locked') for all users."
echo "Users get it at their next login. Check with: gnome-extensions info $UUID"
