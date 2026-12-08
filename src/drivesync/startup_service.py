"""Registers `drivesync tick` to run in the background.

Windows uses Task Scheduler; everything else uses cron. The public install/
uninstall/status functions dispatch on platform, so each backend below can assume
it is only ever called on its own OS.
"""

import shutil
import subprocess
import sys
from pathlib import Path

SCHEDULED_TASK_NAME = "drivesync-tick"
POLL_INTERVAL_MINUTES = 5

# schtasks' defaults are wrong for a laptop sync tool: it refuses to start on
# battery and kills a running task the moment you unplug. Those flags can't be set
# from the schtasks command line, and registering from XML needs elevation, so the
# task is created the plain way and then patched through the PowerShell API.
WIN_POWER_OVERRIDE_PS = f"""
$task = Get-ScheduledTask -TaskName '{SCHEDULED_TASK_NAME}'
$task.Settings.DisallowStartIfOnBatteries = $false
$task.Settings.StopIfGoingOnBatteries = $false
$task.Settings.MultipleInstances = 'IgnoreNew'
$task.Settings.StartWhenAvailable = $true
$task | Set-ScheduledTask | Out-Null
"""


def _resolve_drivesync_cmd():
    """The command Task Scheduler should run, however drivesync was installed.

    Always an absolute path: the task runs with a different environment and
    working directory, so a bare `drivesync` may not resolve.

    Prefers pythonw.exe: it belongs to the GUI subsystem, so Windows never
    allocates a console for it. Running drivesync.exe (a console script) would
    flash a command prompt on screen at every scheduled tick.
    """
    if getattr(sys, "frozen", False):
        # Standalone drivesync.exe (PyInstaller build; needs --noconsole to be quiet).
        return f'"{sys.executable}" tick'

    gui_python = Path(sys.executable).with_name("pythonw.exe")
    if gui_python.exists():
        return f'"{gui_python}" -m drivesync.cli_main tick'

    bin_path = shutil.which("drivesync")
    if bin_path:
        return f'"{bin_path}" tick'

    # Installed but not on PATH - call this same interpreter's module directly.
    return f'"{sys.executable}" -m drivesync.cli_main tick'


def _relax_win_battery_rules():
    """Returns True if the power settings were relaxed.

    Best-effort: if it fails, the task still syncs whenever the machine is plugged
    in, which is worth keeping rather than failing the whole install over.
    """
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", WIN_POWER_OVERRIDE_PS],
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0


def install():
    if sys.platform == "win32":
        return _install_win_task()
    return _install_unix_cron()


def uninstall():
    if sys.platform == "win32":
        return _uninstall_win_task()
    return _uninstall_unix_cron()


def status():
    if sys.platform == "win32":
        return _query_win_task()
    return _query_unix_cron()


def _install_win_task():
    subprocess.run(
        [
            "schtasks", "/create", "/tn", SCHEDULED_TASK_NAME,
            "/tr", _resolve_drivesync_cmd(),
            "/sc", "minute", "/mo", str(POLL_INTERVAL_MINUTES),
            "/f",
        ],
        check=True,
    )
    return _relax_win_battery_rules()


def _uninstall_win_task():
    subprocess.run(["schtasks", "/delete", "/tn", SCHEDULED_TASK_NAME, "/f"], check=True)


def _query_win_task():
    proc = subprocess.run(
        ["schtasks", "/query", "/tn", SCHEDULED_TASK_NAME], capture_output=True, text=True
    )
    return proc.stdout.strip() if proc.returncode == 0 else "not registered"


CRON_TAG = "# drivesync-tick"


def _load_crontab():
    """Empty string when there is no crontab yet.

    `crontab -l` exits 1 with "no crontab for <user>" in that case - a normal
    first-run state, not a failure, so this must not use check=True.

    Any OTHER failure must raise rather than return "": the caller rewrites the
    whole crontab from what this returns, so mistaking an unreadable crontab for
    an empty one would delete every job the user has.
    """
    proc = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    if proc.returncode == 0:
        return proc.stdout
    if "no crontab" in proc.stderr.lower():
        return ""
    raise SystemExit(f"Could not read the crontab: {proc.stderr.strip()}")


def _save_crontab(entry_lines):
    """cron has no 'append' - the whole crontab is replaced every time. That is
    exactly why every drivesync line carries CRON_TAG: so we can strip ours and
    put everyone else's back untouched."""
    payload = "\n".join(entry_lines).strip() + "\n"
    proc = subprocess.run(["crontab", "-"], input=payload, text=True, capture_output=True)
    if proc.returncode != 0:
        raise SystemExit(f"Could not update crontab: {proc.stderr.strip()}")


def _strip_drivesync_entries(raw_crontab):
    return [line for line in raw_crontab.splitlines() if CRON_TAG not in line]


def _resolve_cron_cmd():
    """Absolute path: cron runs with a minimal PATH (usually /usr/bin:/bin), so a
    bare `drivesync` may not resolve even though it works in your shell."""
    bin_path = shutil.which("drivesync")
    if bin_path:
        return f"{bin_path} tick"
    return f"{sys.executable} -m drivesync.cli_main tick"


def _install_unix_cron():
    if shutil.which("crontab") is None:
        raise SystemExit(
            "No `crontab` command found. Install cron, or run `drivesync sync` manually."
        )
    entry_lines = _strip_drivesync_entries(_load_crontab())
    # >/dev/null: cron mails the user any output a job produces, and drivesync
    # already writes everything worth keeping to its log file.
    entry_lines.append(
        f"*/{POLL_INTERVAL_MINUTES} * * * * {_resolve_cron_cmd()} >/dev/null 2>&1 {CRON_TAG}"
    )
    _save_crontab(entry_lines)
    return True  # cron has no battery restriction to relax


def _uninstall_unix_cron():
    current_cron = _load_crontab()
    filtered_lines = _strip_drivesync_entries(current_cron)
    if len(filtered_lines) == len(current_cron.splitlines()):
        raise SystemExit("Background sync was not enabled.")
    _save_crontab(filtered_lines)


def _query_unix_cron():
    for line in _load_crontab().splitlines():
        if CRON_TAG in line:
            return line.strip()
    return "not registered"