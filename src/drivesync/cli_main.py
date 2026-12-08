"""drivesync CLI: argument parsing and dispatch. Command logic lives in subcommands/."""

import argparse

from . import __version__
from .subcommands import (
    cmd_autostart,
    cmd_init,
    cmd_list,
    cmd_log,
    cmd_login,
    cmd_logout,
    cmd_pull,
    cmd_push,
    cmd_restore,
    cmd_setup,
    cmd_status,
    cmd_sync,
    cmd_tick,
    cmd_whoami,
)


def main():
    cli_parser = argparse.ArgumentParser(
        prog="drivesync",
        description="Pair a local folder with a Google Drive folder.",
    )

    cli_parser.add_argument(
        "--version",
        action="version",
        version=f"drivesync {__version__}",
    )

    subparsers = cli_parser.add_subparsers(
        dest="command",
        required=True,
    )

    cmd_parser = subparsers.add_parser(
        "setup",
        help="One-time Google setup: install your OAuth client file",
    )
    cmd_parser.add_argument(
        "path",
        nargs="?",
        default=None,
        help="Path to the client JSON downloaded from Google Cloud "
             "(omit to print the setup steps)",
    )
    cmd_parser.add_argument(
        "--force",
        action="store_true",
        help="Replace an already-installed client file",
    )
    cmd_parser.add_argument(
        "--manual",
        action="store_true",
        help="Type the Client ID and secret instead of giving the JSON file",
    )
    cmd_parser.set_defaults(func=cmd_setup.run)

    cmd_parser = subparsers.add_parser(
        "login",
        help="Sign in with your Google account",
    )
    cmd_parser.set_defaults(func=cmd_login.run)

    cmd_parser = subparsers.add_parser(
        "whoami",
        help="Show the currently signed-in Google account",
    )
    cmd_parser.set_defaults(func=cmd_whoami.run)

    cmd_parser = subparsers.add_parser(
        "logout",
        help="Sign out and forget the saved Google token",
    )
    cmd_parser.set_defaults(func=cmd_logout.run)

    cmd_parser = subparsers.add_parser(
        "ls",
        help="List the contents of a Drive folder by name",
    )
    cmd_parser.add_argument(
        "name",
        nargs="?",
        default=None,
        help="Drive folder name to look up (you'll be asked if omitted)",
    )
    cmd_parser.set_defaults(func=cmd_list.run)

    cmd_parser = subparsers.add_parser(
        "init",
        help="Initialize the current folder for drivesync syncing",
    )
    cmd_parser.set_defaults(func=cmd_init.run)

    cmd_parser = subparsers.add_parser(
        "status",
        help="Show local and remote sync status",
    )
    cmd_parser.add_argument(
        "--all",
        action="store_true",
        help="List every pending file instead of the first 40",
    )
    cmd_parser.set_defaults(func=cmd_status.run)

    cmd_parser = subparsers.add_parser(
        "push",
        help="Upload local changes to Google Drive",
    )
    cmd_parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the first-sync confirmation prompt",
    )
    cmd_parser.add_argument(
        "--allow-mass-delete",
        action="store_true",
        help="Permit a run that would delete most of the folder",
    )
    cmd_parser.set_defaults(func=cmd_push.run)

    cmd_parser = subparsers.add_parser(
        "pull",
        help="Download remote changes from Google Drive",
    )
    cmd_parser.add_argument(
        "--yes",
        action="store_true",
        help="Never prompt; use safe defaults",
    )
    cmd_parser.add_argument(
        "--allow-mass-delete",
        action="store_true",
        help="Permit a run that would delete most of the folder",
    )
    cmd_parser.set_defaults(func=cmd_pull.run)

    cmd_parser = subparsers.add_parser(
        "sync",
        help="Synchronize local and Google Drive changes",
    )
    cmd_parser.add_argument(
        "--yes",
        action="store_true",
        help="Never prompt; use safe defaults",
    )
    cmd_parser.add_argument(
        "--allow-mass-delete",
        action="store_true",
        help="Permit a run that would delete most of the folder",
    )
    cmd_parser.set_defaults(func=cmd_sync.run)

    cmd_parser = subparsers.add_parser(
        "log",
        help="Show what drivesync has done to this folder",
    )
    cmd_parser.add_argument(
        "-n", "--number",
        type=int,
        default=20,
        help="How many entries to show (default 20)",
    )
    cmd_parser.add_argument(
        "--all",
        action="store_true",
        help="Show the entire history",
    )
    cmd_parser.set_defaults(func=cmd_log.run)

    cmd_parser = subparsers.add_parser(
        "restore",
        help="Bring one file back from Drive",
    )
    cmd_parser.add_argument(
        "path",
        help="Path of the file inside this folder, e.g. notes/unit-3.pdf",
    )
    cmd_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite the local file if it already exists",
    )
    cmd_parser.set_defaults(func=cmd_restore.run)

    cmd_parser = subparsers.add_parser(
        "tick",
        help="Run any scheduled syncs that are due (used by the background task)",
    )
    cmd_parser.set_defaults(func=cmd_tick.run)

    cmd_parser = subparsers.add_parser(
        "autostart",
        help="Enable drivesync to start automatically when you log in",
    )
    cmd_parser.add_argument("--remove", action="store_true", help="Disable background sync")
    cmd_parser.add_argument("--status", action="store_true", help="Show whether it's registered")
    cmd_parser.set_defaults(func=cmd_autostart.run)

    parsed_args = cli_parser.parse_args()
    try:
        parsed_args.func(parsed_args)
    except KeyboardInterrupt:
        # Ctrl-C is a normal way to stop a long sync, not a crash. Each command
        # saves its snapshot in a `finally`, so whatever finished is already
        # recorded and the next run picks up from there.
        raise SystemExit("\nInterrupted. Finished files are saved - re-run to continue.")


if __name__ == "__main__":
    main()