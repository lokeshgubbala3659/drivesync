from pathlib import Path

from googleapiclient.errors import HttpError

from .. import oauth_client, settings, gdrive_api, sync_engine, crawler, snapshot

STATUS_LABELS = {
    "upload_new": "new locally      -> upload",
    "upload_changed": "changed locally  -> upload",
    "download_new": "new in Drive     -> download",
    "download_changed": "changed in Drive -> download",
    "trash_remote": "deleted locally  -> trash in Drive",
    "recycle_local": "deleted in Drive -> Recycle Bin",
    "conflict": "CONFLICT         -> both sides changed",
    "link": "identical        -> just remember it",
    "forget": "gone from both   -> forget",
    "download_new_doc": "new in Drive (Doc)    -> download as .docx",
    "download_changed_doc": "changed in Drive (Doc) -> download again",
    "download_changed_doc_keep_local": "changed both sides    -> download, local kept as a copy",
    "upload_changed_doc": "changed locally       -> upload back into the Doc",
    "upload_changed_doc_keep_drive": "changed both sides    -> upload, Drive kept as a copy",
    "conflict_doc": "CONFLICT (Doc)        -> both sides changed",
}


def run(cli_args):
    root_dir = settings.find_config_root(Path.cwd())
    if root_dir is None:
        raise SystemExit("Not a drivesync folder. Run: drivesync init")

    dir_settings = settings.load_config(root_dir)
    snap_state = snapshot.load_snapshot(root_dir)
    api_client = oauth_client.get_service()

    try:
        local_map = crawler.scan(root_dir, dir_settings["ignore"], snap_state["files"])
        remote_map, _remote_dirs, ignored_native_count = gdrive_api.list_tree(
            api_client, dir_settings["drive_folder_id"]
        )
    except HttpError as api_err:
        raise SystemExit(f"Google Drive API error: {api_err.reason}")
    except OSError:
        raise SystemExit("Network error — are you connected to the internet?")

    initial_sync = not snap_state["files"]

    action_list = sync_engine.compute_sync_plan(local_map, remote_map, snap_state["files"])
    action_list, native_notes = sync_engine.filter_native_docs(
        action_list, remote_map, dir_settings["google_native"]
    )
    action_list, delete_notes = sync_engine.enforce_delete_policy(
        action_list, dir_settings["delete_policy"]
    )
    if initial_sync:
        action_list = sync_engine.make_initial_sync_safe(action_list)

    print(f"Folder : {root_dir}")
    print(f"Drive  : {dir_settings['drive_folder_name']}")
    print(f"Local  : {len(local_map)} files    Drive: {len(remote_map)} files")
    if initial_sync:
        print("This folder has never been synced — the first sync merges both sides.")
    print()

    if not action_list:
        print("Everything is in sync.")
    else:
        kind_totals = {}
        for sync_action in action_list:
            kind_totals[sync_action.kind] = kind_totals.get(sync_action.kind, 0) + 1
        for action_kind, item_count in sorted(kind_totals.items()):
            print(f"  {STATUS_LABELS.get(action_kind, action_kind)}   {item_count} file(s)")
        print()

        max_display = 40 if not cli_args.all else len(action_list)
        for sync_action in action_list[:max_display]:
            display_label = STATUS_LABELS.get(sync_action.kind, sync_action.kind)
            if sync_action.kind == "conflict":
                if sync_action.winner:
                    display_label = f"CONFLICT         -> {sync_action.winner} is newer, keeps the name"
                else:
                    display_label = "CONFLICT         -> same age, keeping both copies"
            print(f"  {display_label}   {sync_action.relpath}")
        if len(action_list) > max_display:
            print(f"  ... and {len(action_list) - max_display} more (use --all to list every file)")

        print()
        print(f"{len(action_list)} change(s) pending. Run `drivesync sync` to apply.")

    for footnote in native_notes + delete_notes:
        print(f"\n({footnote})")

    if ignored_native_count:
        print(f"\n({ignored_native_count} Google Forms/Drawings/Sites skipped - they have no downloadable form.)")