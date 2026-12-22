#!/bin/bash
# Run a command inside a private off-screen display, D-Bus session and data
# directory, so window tests never touch the real desktop.
# Usage: tests/headless.sh [weston|kwin|x11] command...
set -u
case "${1:-}" in weston|kwin|x11) display=$1; shift ;; *) display= ;; esac
if [ -z "$display" ]; then
    if command -v weston >/dev/null; then display=weston
    elif command -v kwin_wayland >/dev/null; then display=kwin
    else display=x11; fi
fi

tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
mkdir -m700 "$tmp/run"
export XDG_RUNTIME_DIR=$tmp/run XDG_DATA_HOME=$tmp/data XDG_CONFIG_HOME=$tmp/config
export XDG_CACHE_HOME=$tmp/cache GSETTINGS_BACKEND=memory GTK_A11Y=none GDK_DEBUG=no-portals LOG=$tmp/display.log
export GSK_RENDERER=${GSK_RENDERER:-cairo} DISPLAY_KIND=$display
unset DISPLAY WAYLAND_DISPLAY

# A bus without service activation: nothing of the real desktop gets started.
cat > "$tmp/bus.conf" <<BUS
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:dir=$tmp/run</listen>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/>
  </policy>
</busconfig>
BUS

dbus-run-session --config-file="$tmp/bus.conf" -- bash -c '
case $DISPLAY_KIND in
    weston) weston --backend=headless --socket=clidesk-test --idle-time=0 >"$LOG" 2>&1 & ;;
    kwin) kwin_wayland --virtual --no-lockscreen --width 1400 --height 1000 \
            --socket clidesk-test >"$LOG" 2>&1 & ;;
    x11) Xvfb -displayfd 3 -screen 0 1400x1000x24 3>"$XDG_RUNTIME_DIR/x" >"$LOG" 2>&1 & ;;
esac
server=$!
for _ in $(seq 100); do
    [ -S "$XDG_RUNTIME_DIR/clidesk-test" ] || [ -s "$XDG_RUNTIME_DIR/x" ] && break
    sleep 0.1
done
if [ "$DISPLAY_KIND" = x11 ]; then
    export GDK_BACKEND=x11 DISPLAY=:$(cat "$XDG_RUNTIME_DIR/x")
else
    export GDK_BACKEND=wayland WAYLAND_DISPLAY=clidesk-test
fi
CLIDESK_GUI_TESTS=1 "$@"
status=$?
[ $status = 0 ] || tail -5 "$LOG" >&2
kill $server
exit $status' headless "$@"
