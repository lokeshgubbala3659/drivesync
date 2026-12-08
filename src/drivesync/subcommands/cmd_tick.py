"""Runs whatever is due. Never prompts, never blocks — a scheduled task runs this."""

import os
from argparse import Namespace
from googleapiclient.errors import HttpError
from .. import oauth_client, settings, logger, cron_manager, snapshot
from . import cmd_pull, cmd_push


def run(cli_args):
    """Outermost guard. Nothing here may fail silently: this runs unattended, so an
    unlogged crash means the user's folders quietly stop syncing with no clue why -
    Task Scheduler records only "Last Result: 1", which nobody is watching."""
    app_logger = logger.get_logger()
    try:
        _process_all_folders(app_logger)
    except (Exception, SystemExit) as err:
        app_logger.exception(f"tick aborted: {err}")
        raise


def _process_all_folders(app_logger):
    if not cron_manager.is_online():
        app_logger.info("offline-nothing attempted")
        return

    if oauth_client.get_credentials() is None:
        # Permanent until a human acts; say it once, not once per folder.
        app_logger.error("not logged in - run: drivesync login")
        return

    tracked_dirs = settings.registered_folders()
    if not tracked_dirs:
        app_logger.info("no registered folders")
        return

    for root_dir in tracked_dirs:
        try:
            _process_single_folder(root_dir, app_logger)
        except (Exception, SystemExit) as err:
            # SystemExit is a BaseException, so a bare `except Exception` would let
            # one corrupt config file kill the tick for every remaining folder.
            app_logger.exception(f"[{root_dir.name}] unexpected failure: {err}")


def _process_single_folder(root_dir, app_logger):
    dir_settings = settings.load_config(root_dir)
    snap_state = snapshot.load_snapshot(root_dir)
    schedule_cfg = dir_settings["schedule"]

    needs_pull = cron_manager.is_overdue(
        snap_state.get("last_pull_ok"), schedule_cfg["pull_every_minutes"]
    )
    needs_push = cron_manager.is_overdue(
        snap_state.get("last_push_ok"), schedule_cfg["push_every_minutes"]
    )

    if not needs_pull and not needs_push:
        return

    if not snap_state["files"]:
        # A first sync merges two unknown trees; a human should watch that happen.
        app_logger.warning(f"[{root_dir.name}] never synced - run `drivesync sync` once by hand")
        return

    # yes=True: no prompts. Conflicts fall back to keeping both copies.
    unattended_args = Namespace(yes=True, all=False)
    prev_cwd = os.getcwd()
    try:
        os.chdir(root_dir)
        if needs_pull:
            _execute_direction(cmd_pull.run, unattended_args, root_dir, "pull", app_logger)
        if needs_push:
            _execute_direction(cmd_push.run, unattended_args, root_dir, "push", app_logger)
    finally:
        os.chdir(prev_cwd)


def _execute_direction(cmd_fn, unattended_args, root_dir, direction_label, app_logger):
    try:
        cmd_fn(unattended_args)
        app_logger.info(f"[{root_dir.name}] {direction_label} ok")
    except HttpError as api_err:
        http_code = api_err.resp.status
        if http_code in (403, 429) or http_code >= 500:
            # Transient: the timestamp stays stale, so the next tick retries.
            app_logger.warning(
                f"[{root_dir.name}] {direction_label} rate-limited/server error ({http_code}) - will retry"
            )
        elif http_code == 404:
            app_logger.error(
                f"[{root_dir.name}] {direction_label} failed: Drive folder is gone - re-run `drivesync init`"
            )
        else:
            app_logger.error(
                f"[{root_dir.name}] {direction_label} failed: {http_code} {api_err.reason}"
            )
    except OSError:
        app_logger.warning(f"[{root_dir.name}] {direction_label} lost the network — will retry")
    except SystemExit as halt_err:
        app_logger.error(f"[{root_dir.name}] {direction_label} stopped: {halt_err}")