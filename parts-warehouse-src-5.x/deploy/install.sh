#!/bin/bash
# Run as root on the intended single-host Linux server. Does not modify the HTTPS proxy.
set -euo pipefail
umask 027
base=/opt/tuangparts-friends
conf=/etc/tuangparts-friends
data=/var/lib/tuangparts-friends
cd "$(dirname "$0")/.."
test -f community/public.py && test -f community/live.py && test -f community/portal/index.html
test "$(id -u)" = 0
test -n "${RELEASE:-}" && [[ "$RELEASE" =~ ^[a-zA-Z0-9_.-]{3,64}$ ]]
test ! -e "$base/releases/$RELEASE"
if ! getent passwd tuangfriends >/dev/null; then
  useradd --system -U --shell /usr/sbin/nologin --home-dir "$data" --no-create-home tuangfriends
fi
test "$(getent passwd tuangfriends | cut -d: -f6)" = "$data"
install -d -m 0755 "$base" "$base/releases"
install -d -o root -g tuangfriends -m 0750 "$conf"
install -d -o tuangfriends -g tuangfriends -m 0700 "$data"
dest="$base/releases/$RELEASE"
install -d -m 0755 "$dest"
install -d -m 0755 "$dest/community"
for module in __init__ hub grants live enrollment public; do
  install -m 0644 "community/$module.py" "$dest/community/"
done
cp -R community/portal "$dest/community/"
install -m 0644 deploy/check.py "$dest/check.py"
chmod -R a+rX "$dest/community"
(
  umask 022
  python3 -m venv "$dest/venv"
  "$dest/venv/bin/python" -m pip --disable-pip-version-check install --no-index --find-links wheels --no-deps --quiet -r deploy/requirements.txt
  "$dest/venv/bin/python" -m pip check
)
(cd "$dest" && runuser -u tuangfriends -- "$dest/venv/bin/python" -B check.py)
if [ "${STAGE_ONLY:-0}" = 1 ]; then
  echo "staged: $RELEASE"
  exit 0
fi
if test -L "$base/current"; then
   readlink -f "$base/current" > "$conf/previous"
fi
ln -s "$dest" "$base/.current-$RELEASE"
mv -Tf "$base/.current-$RELEASE" "$base/current"
install -m 0644 deploy/tuangparts-friends.service /etc/systemd/system/tuangparts-friends.service
systemctl daemon-reload
systemd-analyze verify tuangparts-friends.service
echo "ready: $RELEASE"
