Name:           clidesk
Version:        1.0.0
Release:        1%{?dist}
Summary:        Turn command-line tools into standalone desktop applications
License:        GPL-3.0-or-later
URL:            https://github.com/harinathmamidala/clidesk
Source0:        %{url}/archive/refs/tags/v%{version}/%{name}-%{version}.tar.gz
BuildArch:      noarch
BuildRequires:  make
Requires:       python3 >= 3.10
Requires:       python3-gobject
# Provides cairo-1.0.typelib, which GTK's bindings load.
Requires:       gobject-introspection
Requires:       gtk4 >= 4.14
Requires:       libadwaita >= 1.5
Requires:       vte291-gtk4 >= 0.76
Requires:       librsvg2
Requires:       hicolor-icon-theme

%global appid io.github.harinathmamidala.CliDesk
# Private modules in /usr/lib/clidesk; do not byte-compile outside Python's path.
%global __brp_python_bytecompile %{nil}

%description
CLI Desk gives any command-line tool its own desktop application, with a
name, an icon, a launcher entry and independent windows.

%prep
%autosetup

%build

%install
make install-files DESTDIR=%{buildroot} PREFIX=/usr

%files
%license LICENSE
%doc README.md
/usr/bin/clidesk
/usr/lib/clidesk/
/usr/share/applications/%{appid}.desktop
/usr/share/icons/hicolor/scalable/apps/%{appid}.svg
/usr/share/metainfo/%{appid}.metainfo.xml
