#!/bin/bash
# Build clidesk_VERSION_all.deb into the given directory (default: current).
set -euo pipefail
out=$(realpath "${1:-.}")
cd "$(dirname "$0")/../.."
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' clidesk/__init__.py)
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"
umask 022
make -s install-files DESTDIR="$root" PREFIX=/usr
install -Dm644 /dev/stdin "$root/usr/share/doc/clidesk/copyright" <<'COPYRIGHT'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: clidesk
Source: https://github.com/harinathmamidala/clidesk

Files: *
Copyright: 2026 harinathmamidala
License: GPL-3.0-or-later
 On Debian systems, the full text of the GNU General Public License version 3
 is in /usr/share/common-licenses/GPL-3.
COPYRIGHT
install -Dm644 /dev/stdin "$root/DEBIAN/control" <<CONTROL
Package: clidesk
Version: $version
Section: utils
Priority: optional
Architecture: all
Maintainer: harinathmamidala <harinathmamidala@users.noreply.github.com>
Installed-Size: $(du -sk "$root/usr" | cut -f1)
Depends: python3 (>= 3.10), python3-gi (>= 3.48), gir1.2-gtk-4.0 (>= 4.14), gir1.2-adw-1 (>= 1.5), gir1.2-vte-3.91 (>= 0.76), librsvg2-common, hicolor-icon-theme
Homepage: https://github.com/harinathmamidala/clidesk
Description: turn command-line tools into standalone desktop applications
 CLI Desk gives any command-line tool its own desktop application, with a
 name, an icon, a launcher entry and independent windows.
CONTROL
dpkg-deb --root-owner-group --build "$root" "$out/clidesk_${version}_all.deb"
