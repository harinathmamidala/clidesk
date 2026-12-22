# CLI Desk

**Turn any command-line tool into its own desktop app.**

Give CLI Desk a command such as `claude`, `nvim` or `htop`. It creates an app
with its own name, icon, launcher entry and windows, so you can start the tool
from your application menu instead of opening a terminal first.

![The CLI Desk dashboard, listing four created apps](docs/dashboard.png)

## What you get

- **Real desktop apps.** Each one shows up in your launcher and taskbar with its
  own name and icon.
- **Separate from each other.** Closing or crashing one app never affects another.
- **A full terminal.** Colors, mouse, resizing and full-screen tools work.
- **Several windows**, and tabs if you want them.
- **Clear errors.** If a tool fails, the window stays open, says why and offers a
  restart.
- **At home on your desktop.** Uses Plasma's own title bar on KDE and follows your
  light or dark setting.

| htop as an app | Neovim as an app, with tabs |
| --- | --- |
| ![htop running in its own window](docs/htop.png) | ![Neovim running in its own window with two tabs](docs/neovim.png) |

## Create your first app

1. Open **CLI Desk** and click **Create New Application**.
2. Enter the command and a name. Everything else is optional.
3. Click **Create Application**. The app is now in your application launcher.

<img src="docs/create.png" alt="The form for creating a new application" width="560">

To change, copy or delete an app later, use the ⋮ menu next to it. Deleting an app
never uninstalls the tool itself.

## Install

CLI Desk runs on Linux, on Wayland and X11. It needs **Ubuntu 24.04, Debian 13, or
a current Fedora or Arch-based system** (GTK 4.14, libadwaita 1.5 and VTE 0.76 or
newer).

### Packages

Download the file for your system from the
[latest release](https://github.com/harinathmamidala/clidesk/releases/latest), then
run the command in your download folder.

| System | File | Install with |
| --- | --- | --- |
| Ubuntu, Debian | `.deb` | `sudo apt install ./clidesk_1.0.0_all.deb` |
| Fedora | `.rpm` | `sudo dnf install ./clidesk-1.0.0-1.noarch.rpm` |
| Arch, CachyOS | `.pkg.tar.zst` | `sudo pacman -U clidesk-1.0.0-1-any.pkg.tar.zst` |
| Other distros, 64-bit Intel/AMD | `.AppImage` | `chmod +x CliDesk-1.0.0-x86_64.AppImage`, then run it |

Keep the AppImage where it is once you have created apps, since they point to it.
It needs glibc 2.39 or newer.

### From source

**1. Install the libraries it needs**

Arch, CachyOS, Manjaro:

```sh
sudo pacman -S --needed git make python-gobject gtk4 libadwaita vte4 librsvg
```

Ubuntu, Debian:

```sh
sudo apt install git make python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-vte-3.91 librsvg2-common
```

Fedora:

```sh
sudo dnf install git make python3-gobject gobject-introspection gtk4 libadwaita vte291-gtk4 librsvg2
```

**2. Install CLI Desk** for your user; this step needs no root:

```sh
git clone https://github.com/harinathmamidala/clidesk.git
cd clidesk
make install
```

Then open **CLI Desk** from your application launcher. To remove it, run
`make uninstall` in the same folder.

## Keyboard shortcuts

These work inside the apps you create. All other keys go to the tool.

| Keys | Action |
| --- | --- |
| Ctrl+Shift+C / Ctrl+Shift+V | Copy / paste |
| Ctrl+Shift+N | New window |
| Ctrl+Shift+T | New tab, if tabs are on |
| Ctrl+Shift+W | Close the tab or window |
| Ctrl+Tab | Next tab |
| Ctrl+Shift+Q | Quit all windows of this app |
| Ctrl+Plus / Ctrl+Minus / Ctrl+0 | Zoom in / out / reset |
| Ctrl+click | Open a web link |

## Using it from the command line

```sh
clidesk                    # open the dashboard
clidesk create "Notes" nvim --cwd ~/notes --tabs --icon ~/notes.png
clidesk list               # show your apps and their IDs
clidesk run ID             # also: stop ID, delete ID
clidesk create --help      # all options
```

## Good to know

- **Closing a window ends the tool**, as in a terminal. Turn on *Confirm before
  closing* for tools where you could lose work.
- **Your shell setup applies.** Tools start with your login shell's environment, so
  programs in places like `~/.local/bin` are found.
- **Environment variables are saved as plain text** in
  `~/.local/share/clidesk/apps/`, readable only by your user.

## Development

Python, GTK 4, libadwaita and VTE.

```sh
make run        # start from the source folder
make test       # unit tests
make test-gui   # window tests, off-screen (needs weston, KWin or Xvfb)
```

| File | Role |
| --- | --- |
| `clidesk/builder.py` | Dashboard |
| `clidesk/runner.py` | Terminal windows and process handling |
| `clidesk/model.py` | Settings, validation and storage |
| `clidesk/desktop.py` | Launcher entries |
| `clidesk/icons.py` | Importing, finding and drawing icons |
| `clidesk/environment.py` | The environment tools start with |
| `clidesk/control.py` | Finding and stopping running apps over D-Bus |

See [RELEASING.md](RELEASING.md) for how releases are made. Bug reports are welcome
in the [issue tracker](https://github.com/harinathmamidala/clidesk/issues).

## License

[GPL-3.0-or-later](LICENSE)
