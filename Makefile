# "make install" installs for the current user; no root needed.
# Packages use: make install-files DESTDIR=... PREFIX=/usr
PREFIX ?= $(HOME)/.local
BINDIR = $(PREFIX)/bin
LIBDIR = $(PREFIX)/lib/clidesk
SHAREDIR = $(PREFIX)/share
ID = io.github.harinathmamidala.CliDesk

.PHONY: run test test-gui check-deps install install-files uninstall

run:
	./bin/clidesk

test:
	python3 -m unittest tests/test_core.py

# Runs off-screen; needs weston, kwin_wayland or Xvfb.
test-gui:
	tests/headless.sh python3 tests/test_terminal.py
	tests/headless.sh python3 tests/test_process.py

check-deps:
	@python3 -c "import gi; [gi.require_version(*v) for v in (('Gtk', '4.0'), ('Adw', '1'), ('Vte', '3.91'))]; from gi.repository import Adw, Gtk, Vte" \
		|| { echo 'Missing dependency; see "Install" in README.md.'; exit 1; }

install: check-deps install-files
	-update-desktop-database -q "$(SHAREDIR)/applications"

install-files:
	install -d "$(DESTDIR)$(LIBDIR)/clidesk" "$(DESTDIR)$(SHAREDIR)/applications"
	install -m644 clidesk/*.py "$(DESTDIR)$(LIBDIR)/clidesk/"
	install -Dm755 bin/clidesk "$(DESTDIR)$(BINDIR)/clidesk"
	install -Dm644 data/$(ID).svg "$(DESTDIR)$(SHAREDIR)/icons/hicolor/scalable/apps/$(ID).svg"
	install -Dm644 data/$(ID).metainfo.xml "$(DESTDIR)$(SHAREDIR)/metainfo/$(ID).metainfo.xml"
	sed 's|@BINDIR@|$(BINDIR)|' data/$(ID).desktop.in > "$(DESTDIR)$(SHAREDIR)/applications/$(ID).desktop"
	chmod 644 "$(DESTDIR)$(SHAREDIR)/applications/$(ID).desktop"

# Applications you created keep their settings and return after a reinstall.
uninstall:
	rm -rf "$(LIBDIR)"
	rm -f "$(BINDIR)/clidesk" "$(SHAREDIR)/applications/$(ID).desktop" \
		"$(SHAREDIR)/icons/hicolor/scalable/apps/$(ID).svg" \
		"$(SHAREDIR)/metainfo/$(ID).metainfo.xml"
	-update-desktop-database -q "$(SHAREDIR)/applications"
