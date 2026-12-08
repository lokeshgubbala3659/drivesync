import sys
from pathlib import Path
from datetime import datetime, timezone
from googleapiclient.errors import HttpError

from .. import (
    oauth_client,
    settings,
    gdrive_api,
    sync_engine,
    crawler,
    snapshot,
    task_runner,
    console_io,
)


def run(cli_args):
    root_dir = settings.find_config_root(Path.cwd())
    if root_dir is None:
        raise SystemExit("Not a drivesync folder. Run: drivesync init")

    dir_settings = settings.load_config(root_dir)
    snap_state = snapshot.load_snapshot(root_dir)
    api_client = oauth_client.get_service()

    try:
        local_map = crawler.scan(root_dir, dir_settings["ignore"], snap_state["files"])
        remote_map, remote_dirs, _ignored = gdrive_api.list_tree(
            api_client, dir_settings["drive_folder_id"]
        )
    except HttpError as api_err:
        raise SystemExit(f"Google Drive API error: {api_err.reason}")
    except OSError:
        raise SystemExit("Network error — are you connected to the internet?")

    snap_state["folders"].update(remote_dirs)

    initial_sync = not snap_state["files"]
    action_list = sync_engine.compute_sync_plan(local_map, remote_map, snap_state["files"])
    action_list, _native_notes = sync_engine.filter_native_docs(
        action_list, remote_map, dir_settings["google_native"]
    )

    if initial_sync:
        action_list = sync_engine.make_initial_sync_safe(action_list)

    # Before the guard: deletions dropped here must not count toward its threshold.
    action_list, _delete_notes = sync_engine.enforce_delete_policy(
        action_list, dir_settings["delete_policy"]
    )
    block_msg = sync_engine.verify_deletion_threshold(
        action_list, len(local_map), len(remote_map),
        dir_settings["max_delete_percent"], dir_settings["max_delete_minimum"],
    )
    if block_msg and not getattr(cli_args, "allow_mass_delete", False):
        raise SystemExit(block_msg)

    outbound_actions = [
        item for item in action_list
        if item.kind in sync_engine.PUSH_ACTION_KINDS or item.kind in ("link", "forget")
    ]
    conflict_list = [item for item in action_list if item.kind in ("conflict", "conflict_doc")]

    if not outbound_actions and not conflict_list:
        # Nothing to do still counts as a successful check — otherwise the folder
        # stays "overdue" forever and every tick rescans it for nothing.
        snap_state["last_push_ok"] = datetime.now(timezone.utc).isoformat()
        snapshot.save_snapshot(root_dir, snap_state)
        print("Nothing to push.")
        return

    byte_transfers = [item for item in outbound_actions if item.kind not in ("link", "forget")]
    if outbound_actions:
        print(f"{len(byte_transfers)} file(s) to send, {len(outbound_actions) - len(byte_transfers)} to link.")
    if conflict_list:
        print(f"{len(conflict_list)} conflict(s) to resolve.")

    if initial_sync and byte_transfers and sys.stdin.isatty() and not cli_args.yes:
        for sync_action in byte_transfers[:20]:
            print(f"  {sync_action.kind}   {sync_action.relpath}")
        if len(byte_transfers) > 20:
            print(f"  ... and {len(byte_transfers) - 20} more")
        if input("First sync for this folder. Proceed? [y/N] ").strip().lower() != "y":
            raise SystemExit("Cancelled. Nothing was uploaded.")

    # Every question is asked before the first transfer, so the run needs no babysitting.
    decisions = []
    if conflict_list:
        decisions = task_runner.collect_conflict_choices(
            conflict_list, local_map, remote_map,
            is_interactive=console_io.should_prompt(cli_args, dir_settings),
            override_rules=dir_settings.get("conflict_overrides", {}),
        )

    outcome_notes = []
    try:
        stats = task_runner.push(
            api_client, root_dir, dir_settings["drive_folder_id"],
            snap_state, outbound_actions, local_map, remote_map,
        )
        if decisions:
            outcome_notes = task_runner.apply_conflict_choices(
                api_client, root_dir, dir_settings["drive_folder_id"], snap_state,
                decisions, local_map, remote_map,
            )
        snap_state["last_push_ok"] = datetime.now(timezone.utc).isoformat()
    finally:
        # Saved even on Ctrl-C: whatever succeeded stays remembered.
        snapshot.save_snapshot(root_dir, snap_state)

    print(
        f"uploaded {stats['uploaded']}, updated {stats['updated']}, "
        f"trashed {stats['trashed']}, linked {stats['linked']}, failed {stats['failed']}"
    )
    for note in outcome_notes:
        print(f"  {note}")