"""Builds the environment a CLI tool sees when it is launched from the desktop.

Desktop sessions usually lack what the user's shell startup files set up, such
as ~/.local/bin or a Node version manager in PATH. We ask the user's shell for
its environment once, the same way graphical editors do.
"""

from __future__ import annotations

import os
import pwd
import shutil
import subprocess

_MARK = b"__clidesk_env__"
# Set by the shell itself, or describing a terminal that we are not.
_DROP = {
    "_", "SHLVL", "PWD", "OLDPWD", "TERM", "COLORTERM", "VTE_VERSION", "TERM_PROGRAM",
    "TERM_PROGRAM_VERSION", "TERMINFO", "WINDOWID", "TMUX", "TMUX_PANE", "STY",
    "COLUMNS", "LINES", "CLIDESK_LAUNCHER", "CLIDESK_PROBE",
}
_DROP_PREFIXES = ("KONSOLE_", "KITTY_", "ALACRITTY_", "WEZTERM_", "GHOSTTY_", "ITERM_")


def user_shell() -> str:
    shell = os.environ.get("SHELL")
    if not shell:
        try:
            shell = pwd.getpwuid(os.getuid()).pw_shell
        except KeyError:
            shell = ""
    return shell if shell and os.access(shell, os.X_OK) else "/bin/sh"


def _probe(shell: str, flags: str, timeout: float) -> dict[str, str] | None:
    # CLIDESK_PROBE lets startup files skip slow or interactive parts.
    try:
        result = subprocess.run(
            [shell, flags, f"printf %s {_MARK.decode()}; command env -0"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={**os.environ, "CLIDESK_PROBE": "1"},
            start_new_session=True,  # keeps the shell away from a controlling tty
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    _, mark, tail = result.stdout.partition(_MARK)
    if not mark:
        return None
    env = {}
    for item in tail.split(b"\0"):
        key, sep, value = item.partition(b"=")
        if sep and key:
            env[os.fsdecode(key)] = os.fsdecode(value)
    return env if "PATH" in env else None


def login_environment(timeout: float = 4) -> dict[str, str]:
    """Environment of the user's shell, or our own if the shell gives none."""
    shell = user_shell()
    for flags in ("-ilc", "-lc"):
        env = _probe(shell, flags, timeout)
        if env:
            return env
    return dict(os.environ)


def child_environment(base: dict[str, str], extra: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in base.items()
           if k not in _DROP and not k.startswith(_DROP_PREFIXES)}
    env["COLORTERM"] = "truecolor"
    env["TERM_PROGRAM"] = "clidesk"
    env.update(extra)
    return env


def find_executable(command: str, env: dict[str, str], cwd: str) -> str | None:
    """Resolve a command against the child's PATH and working directory."""
    command = os.path.expanduser(command)
    if "/" in command:
        path = os.path.join(cwd, command)
        return path if os.path.isfile(path) and os.access(path, os.X_OK) else None
    return shutil.which(command, path=env.get("PATH", os.defpath))
