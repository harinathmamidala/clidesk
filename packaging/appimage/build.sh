#!/bin/bash
# Build CliDesk-VERSION-x86_64.AppImage. Run on Ubuntu 24.04, the oldest
# supported system, with the .deb's dependencies and the packages listed in
# .github/workflows/release.yml installed.
# Usage: build.sh OUTPUT_DIR APPIMAGETOOL RUNTIME
set -euo pipefail
out=$(realpath "$1") tool=$(realpath "$2") runtime=$(realpath "$3")
cd "$(dirname "$0")/../.."
id=io.github.harinathmamidala.CliDesk
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' clidesk/__init__.py)
multi=/usr/lib/x86_64-linux-gnu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
app=$work/AppDir
umask 022
mkdir -p "$app"/{bin,lib,packages,typelibs,no-modules,loaders,share/glib-2.0/schemas,share/icons}

python=$(readlink -f /usr/bin/python3)
pyname=$(basename "$python")
cp "$python" "$app/bin/python3"
cp -r "/usr/lib/$pyname" "$app/lib/"
rm -rf "$app/lib/$pyname"/{test,idlelib,ensurepip,tkinter,turtledemo,lib2to3,config-*,__pycache__}
cp -r /usr/lib/python3/dist-packages/gi "$app/packages/"
cp -r clidesk "$app/"
find "$app" -name __pycache__ -prune -exec rm -rf {} +
cp packaging/appimage/{AppRun,start.py} "$app/"
chmod 755 "$app/AppRun"

cp "$multi"/girepository-1.0/*.typelib "$app/typelibs/"
cp /usr/lib/girepository-1.0/*.typelib "$app/typelibs/" 2>/dev/null || true
cp "$multi"/gdk-pixbuf-2.0/2.10.0/loaders/*.so "$app/loaders/"
"$multi"/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders "$app"/loaders/*.so \
    | sed "s|$app|@APPDIR@|" > "$app/loaders.cache.in"
cp /usr/share/glib-2.0/schemas/org.gtk.gtk4.* "$app/share/glib-2.0/schemas/"
glib-compile-schemas "$app/share/glib-2.0/schemas"
cp -r /usr/share/icons/hicolor "$app/share/icons/"
[ -d /usr/share/icons/Adwaita ] && cp -r /usr/share/icons/Adwaita "$app/share/icons/"

# Libraries that must come from the host: libc, the graphics stack and what it
# shares with GTK, and fonts.
host='^(ld-linux|libc\.|libm\.|libdl\.|libpthread|librt\.|libresolv|libutil\.|libstdc\+\+|libgcc_s|libGL|libEGL|libOpenGL|libgbm|libdrm|libX11|libxcb\.|libwayland|libfontconfig|libfreetype|libexpat|libz\.)'
{ ldd "$app/bin/python3" "$app/lib/$pyname"/lib-dynload/*.so "$app"/packages/gi/*.so \
    "$app"/loaders/*.so "$multi"/lib{gtk-4.so.1,adwaita-1.so.0,vte-2.91-gtk4.so.0}
  for lib in lib{gtk-4.so.1,adwaita-1.so.0,vte-2.91-gtk4.so.0}; do echo "x => $multi/$lib (0)"; done
} 2>/dev/null | awk '$2 == "=>" && $3 ~ /^\// {print $3}' | sort -u | while read -r lib; do
    [[ $(basename "$lib") =~ $host ]] || cp -L "$lib" "$app/lib/"
done

make -s install-files DESTDIR="$work/files" PREFIX=/usr
cp "$work/files/usr/share/icons/hicolor/scalable/apps/$id.svg" "$app/"
mkdir -p "$app/share/icons/hicolor/scalable/apps" "$app/usr/share/metainfo"
cp "$app/$id.svg" "$app/share/icons/hicolor/scalable/apps/"
cp "data/$id.metainfo.xml" "$app/usr/share/metainfo/$id.appdata.xml"
sed -e 's|^Exec=.*|Exec=clidesk|' -e '/^TryExec/d' "$work/files/usr/share/applications/$id.desktop" > "$app/$id.desktop"
cp LICENSE "$app/"

ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$tool" --no-appstream --runtime-file "$runtime" \
    "$app" "$out/CliDesk-$version-x86_64.AppImage"
