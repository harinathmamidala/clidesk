import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from clidesk import desktop, environment, icons  # noqa: E402
from clidesk.cli import main  # noqa: E402
from clidesk.model import AppConfig, ConfigError, Store, new_id  # noqa: E402


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        patch = mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp / "data")})
        patch.start()
        self.addCleanup(patch.stop)
        self.store = Store()

    def make(self, **values) -> AppConfig:
        config = AppConfig(**{"name": "Tool", "command": "no-such-tool", **values})
        desktop.install(self.store, config)
        return config


class ModelTest(TempHome):
    def test_round_trip(self):
        config = self.make(args="--a 'b c'", env={"KEY": "va=lue\n"}, tabs=True)
        loaded = self.store.load(config.id)
        self.assertEqual(loaded, config)
        self.assertEqual(loaded.argv(), ["no-such-tool", "--a", "b c"])

    def test_config_is_private(self):
        config = self.make(env={"TOKEN": "x"})
        path = self.store.dir(config.id) / "config.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_rejects_bad_values(self):
        for values in ({"name": " "}, {"name": "a\nExec=evil"}, {"command": ""},
                       {"command": "''"}, {"args": "'open"}, {"cwd": "/no/such/dir"},
                       {"cwd": "relative"}, {"env": {"A B": "x"}}, {"on_exit": "explode"}, {"titlebar": "x"},
                       {"description": "a\nb"}):
            with self.subTest(values), self.assertRaises(ConfigError):
                self.make(**values)
        self.assertEqual(self.store.list(), [])

    def test_titlebar_choice(self):
        for desktop_name, setting, system in (
                ("KDE", "auto", True), ("ubuntu:GNOME", "auto", False), ("", "auto", False),
                ("GNOME", "system", True), ("KDE", "builtin", False)):
            with self.subTest(desktop_name, setting=setting), \
                    mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": desktop_name}):
                config = AppConfig(name="T", command="t", titlebar=setting)
                self.assertEqual(config.uses_system_titlebar(), system)

    def test_ids_cannot_escape_the_store(self):
        for bad in ("..", "../x", "/etc", "", "a/b", "a\n"):
            with self.subTest(bad), self.assertRaises(ConfigError):
                self.store.dir(bad)

    def test_ids_are_valid_and_unique(self):
        for name in ("Claude", "7zip", "日本", "--", "x" * 200):
            self.assertRegex(new_id(name), r"^[a-z][a-z0-9_]*$")
        self.assertNotEqual(new_id("a"), new_id("a"))

    def test_damaged_and_unknown_entries(self):
        good = self.make()
        for name, text in (("bad_1", "{"), ("bad_2", "[]"), ("bad_3", "{}")):
            (self.store.root / name).mkdir()
            (self.store.root / name / "config.json").write_text(text)
        self.assertEqual([c.id for c in self.store.list()], [good.id])


class DesktopTest(TempHome):
    def test_entry_is_valid(self):
        config = self.make(name="My \\ Tool", description="100% nice")
        path = desktop.entry_path(config)
        self.assertEqual(path.name, f"{config.app_id}.desktop")
        text = path.read_text()
        self.assertIn(f"StartupWMClass={config.app_id}\n", text)
        self.assertIn("Name=My \\\\ Tool\n", text)
        if shutil.which("desktop-file-validate"):
            result = subprocess.run(["desktop-file-validate", path], capture_output=True, text=True)
            self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_exec_survives_awkward_paths(self):
        from gi.repository import GLib
        launcher = '/tmp/a b/"$x`\\%f/clidesk'
        with mock.patch.dict(os.environ, {"CLIDESK_LAUNCHER": launcher}):
            config = self.make()
        entry = GLib.KeyFile()
        entry.load_from_file(str(desktop.entry_path(config)), GLib.KeyFileFlags.NONE)
        line = entry.get_string("Desktop Entry", "Exec").replace("%%", "%")
        self.assertEqual(GLib.shell_parse_argv(line)[1], [launcher, "run", config.id])

    def test_edit_keeps_identity_and_replaces_icon(self):
        config = self.make()
        before, old_icon = desktop.entry_path(config), icons.current_icon(self.store, config.id)
        config.name = "Renamed"
        desktop.install(self.store, config)
        self.assertEqual(desktop.entry_path(config), before)
        self.assertIn("Name=Renamed\n", before.read_text())
        self.assertNotEqual(icons.current_icon(self.store, config.id), old_icon)
        self.assertEqual(len(list(self.store.dir(config.id).glob("icon-*"))), 1)

    def test_custom_icon_is_copied(self):
        source = self.tmp / "logo.svg"
        source.write_text(icons.generated_svg("Z"))
        config = self.make(icon=str(source))
        source.unlink()
        desktop.install(self.store, config)  # saving again must not need the original
        self.assertTrue(Path(config.icon).is_file())
        self.assertIn(f"Icon={config.icon}\n", desktop.entry_path(config).read_text())

    def test_bad_icon_creates_nothing(self):
        broken = self.tmp / "broken.png"
        broken.write_text("not an image")
        for icon in (broken, self.tmp / "missing.png"):
            with self.subTest(icon), self.assertRaises(ConfigError):
                self.make(icon=str(icon))
        self.assertEqual(self.store.list(), [])

    def test_same_tool_twice_and_delete(self):
        one, two = self.make(), self.make()
        desktop.uninstall(self.store, one)
        self.assertEqual([c.id for c in self.store.list()], [two.id])
        self.assertFalse(desktop.entry_path(one).exists())
        self.assertTrue(desktop.entry_path(two).exists())

    def test_sync_keeps_a_working_launcher(self):
        installed = self.tmp / "clidesk"
        installed.write_text("#!/bin/sh\n")
        installed.chmod(0o755)
        with mock.patch.dict(os.environ, {"CLIDESK_LAUNCHER": str(installed)}):
            config = self.make()
        self.assertEqual(desktop.sync(self.store), 0)
        installed.unlink()
        self.assertEqual(desktop.sync(self.store), 1)
        self.assertNotIn(str(installed), desktop.entry_path(config).read_text())

    def test_sync_removes_only_own_orphans(self):
        config = self.make()
        folder = desktop.applications_dir()
        old = folder / f"dev.clidesk.app.{config.id}.desktop"
        old.write_text(desktop.entry_path(config).read_text())
        gone = folder / "x.gone_1.desktop"
        gone.write_text("[Desktop Entry]\nX-CliDesk-Id=gone_1\n")
        foreign = folder / "firefox.desktop"
        foreign.write_text("[Desktop Entry]\nName=Firefox\n")
        damaged = folder / "x.bad_1.desktop"
        damaged.write_text("[Desktop Entry]\nX-CliDesk-Id=bad_1\n")
        self.store.dir("bad_1").mkdir()
        self.assertEqual(desktop.sync(self.store), 2)
        self.assertEqual({p.name for p in folder.glob("*.desktop")},
                         {desktop.entry_path(config).name, foreign.name, damaged.name})

    def test_sync_repairs_entries(self):
        config = self.make()
        self.assertEqual(desktop.sync(self.store), 0)
        desktop.entry_path(config).unlink()
        self.assertEqual(desktop.sync(self.store), 1)
        self.assertTrue(desktop.entry_path(config).exists())


class EnvironmentTest(TempHome):
    def shell(self, body: str) -> str:
        path = self.tmp / "shell"
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)
        return str(path)

    def test_reads_shell_environment_despite_noise(self):
        shell = self.shell('echo "welcome PATH=nope"\nexport FROM_RC="a\nb"\nexec /bin/sh -c "$2"\n')
        with mock.patch.dict(os.environ, {"SHELL": shell}):
            env = environment.login_environment()
        self.assertEqual(env["FROM_RC"], "a\nb")

    def test_falls_back_when_shell_hangs(self):
        with mock.patch.dict(os.environ, {"SHELL": self.shell("sleep 5\n"), "OURS": "1"}):
            self.assertEqual(environment.login_environment(timeout=0.2)["OURS"], "1")

    def test_child_environment(self):
        env = environment.child_environment(
            {"PATH": "/bin", "KONSOLE_VERSION": "1", "TMUX": "x", "A": "old"}, {"A": "new"})
        self.assertEqual(env["A"], "new")
        self.assertNotIn("KONSOLE_VERSION", env)
        self.assertNotIn("TMUX", env)

    def test_find_executable(self):
        self.shell("")
        self.assertIsNotNone(environment.find_executable("sh", {"PATH": "/bin"}, "/"))
        self.assertIsNotNone(environment.find_executable("./shell", {}, str(self.tmp)))
        self.assertIsNone(environment.find_executable("nope-nope", {"PATH": "/bin"}, "/"))


class CliTest(TempHome):
    def test_create(self):
        with mock.patch("builtins.print"):
            self.assertEqual(main(["create", "Top", "htop", "--env", "A=b=c", "--tabs"]), 0)
            self.assertEqual(main(["create", "Top", "htop", "--cwd", "/no/such"]), 1)
        (config,) = self.store.list()
        self.assertEqual((config.env, config.tabs), ({"A": "b=c"}, True))


if __name__ == "__main__":
    unittest.main()
