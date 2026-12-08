from pathlib import PurePosixPath
from send2trash import send2trash
from . import gdrive_api, sync_engine, journal, tracker, console_io, snapshot

# How many transfers between snapshot writes. Low enough that a hard kill costs
# little re-work, high enough that the write itself stays negligible.
CHECKPOINT_INTERVAL = 25


def _checkpoint_snapshot(root_dir, snap_state, completed_count):
    """Persist mid-run so a killed process doesn't lose everything it just did.

    Safe at any point: each file's entry is recorded the moment its own transfer
    succeeds, so the snapshot always describes exactly the work that is finished.
    save_snapshot writes a temp file and os.replace()s it, so a crash during the save
    leaves either the old snapshot or the new one - never a half-written one.
    """
    if completed_count and completed_count % CHECKPOINT_INTERVAL == 0:
        snapshot.save_snapshot(root_dir, snap_state)


def ensure_drive_folder(api_client, folder_rel_posix, root_remote_id, dir_id_cache):
    """Return the drive id for a relative folder path, creating level as needed"""
    if not folder_rel_posix:
        return root_remote_id
    if folder_rel_posix in dir_id_cache:
        return dir_id_cache[folder_rel_posix]

    posix_path = PurePosixPath(folder_rel_posix)
    parent_rel_posix = str(posix_path.parent) if str(posix_path.parent) != "." else ""
    parent_remote_id = ensure_drive_folder(
        api_client, parent_rel_posix, root_remote_id, dir_id_cache
    )

    created_id = gdrive_api.create_folder(api_client, posix_path.name, parent_remote_id)
    dir_id_cache[folder_rel_posix] = created_id
    return created_id


def push(api_client, root_dir, root_remote_id, snap_state, action_list, local_map, remote_map):
    stats = {"uploaded": 0, "updated": 0, "trashed": 0, "linked": 0, "failed": 0}
    dir_id_cache = snap_state["folders"]
    progress_ui = tracker.ProgressTracker.for_actions(action_list)
    journal.trim_if_large(root_dir)

    for sync_action in action_list:
        rel_posix = sync_action.relpath
        progress_ui.starting(sync_action)
        try:
            if sync_action.kind in ("upload_new", "upload_changed"):
                disk_path = root_dir / rel_posix
                remote_meta = remote_map.get(rel_posix)

                if sync_action.kind == "upload_changed" and remote_meta:
                    remote_resp = gdrive_api.update(api_client, remote_meta["id"], disk_path)
                    stats["updated"] += 1
                else:
                    parent_rel_posix = str(PurePosixPath(rel_posix).parent)
                    parent_rel_posix = "" if parent_rel_posix == "." else parent_rel_posix
                    parent_remote_id = ensure_drive_folder(
                        api_client, parent_rel_posix, root_remote_id, dir_id_cache
                    )
                    remote_resp = gdrive_api.upload(
                        api_client, disk_path, parent_remote_id, PurePosixPath(rel_posix).name
                    )
                    stats["uploaded"] += 1

                local_meta = local_map[rel_posix]

                snap_state["files"][rel_posix] = {
                    "size": local_meta["size"],
                    "mtime": local_meta["mtime"],
                    "md5": local_meta["md5"],
                    "drive_file_id": remote_resp["id"],
                    "drive_modified": remote_resp.get("modifiedTime"),
                }
            elif sync_action.kind in ("upload_changed_doc", "upload_changed_doc_keep_drive"):
                disk_path = root_dir / rel_posix
                remote_meta = remote_map[rel_posix]

                if sync_action.kind == "upload_changed_doc_keep_drive":
                    backup_rel = sync_engine.build_conflict_copy_path(
                        rel_posix, "drive", set(local_map) | set(remote_map)
                    )
                    progress_ui.detail(f"keeping Drive's version as {backup_rel}")
                    gdrive_api.download_native(
                        api_client, remote_meta["id"], remote_meta["export_mime"],
                        root_dir / backup_rel,
                    )

                remote_resp = gdrive_api.upload_doc(
                    api_client, remote_meta["id"], disk_path, remote_meta["native_mime"]
                )
                local_meta = local_map[rel_posix]
                _write_snapshot_entry(
                    snap_state, rel_posix, local_meta["size"], local_meta["mtime"],
                    None, remote_resp["id"], remote_resp.get("modifiedTime"),
                )
                stats["updated"] += 1

            elif sync_action.kind == "trash_remote":
                remote_meta = remote_map.get(rel_posix)
                if remote_meta:
                    gdrive_api.trash(api_client, remote_meta["id"])
                snap_state["files"].pop(rel_posix, None)
                stats["trashed"] += 1

            elif sync_action.kind == "link":
                local_meta = local_map[rel_posix]
                remote_meta = remote_map[rel_posix]
                snap_state["files"][rel_posix] = {
                    "size": local_meta["size"],
                    "mtime": local_meta["mtime"],
                    "md5": local_meta["md5"],
                    "drive_file_id": remote_meta["id"],
                    "drive_modified": remote_meta.get("modified"),
                }
                stats["linked"] += 1

            elif sync_action.kind == "forget":
                snap_state["files"].pop(rel_posix, None)

            # Recorded only after the action succeeded, so history never claims
            # work that did not happen.
            if sync_action.kind != "forget":
                journal.record(
                    root_dir, sync_action.kind, rel_posix,
                    snap_state["files"].get(rel_posix, {}).get("drive_file_id")
                    or (remote_map.get(rel_posix) or {}).get("id"),
                )
            _checkpoint_snapshot(root_dir, snap_state, progress_ui.completed)

        except Exception as err:
            # One bad file (locked, vanished, API hiccup) must not stop the rest.
            stats["failed"] += 1
            print(f"  failed: {rel_posix} ({err})")

    return stats


def pull(api_client, root_dir, snap_state, action_list, local_map, remote_map):
    stats = {"downloaded": 0, "updated": 0, "recycled": 0, "linked": 0, "failed": 0}
    progress_ui = tracker.ProgressTracker.for_actions(action_list)
    journal.trim_if_large(root_dir)

    for sync_action in action_list:
        rel_posix = sync_action.relpath
        progress_ui.starting(sync_action)
        try:
            if sync_action.kind in ("download_new", "download_changed"):
                disk_path = root_dir / rel_posix
                disk_path.parent.mkdir(parents=True, exist_ok=True)
                remote_meta = remote_map[rel_posix]
                gdrive_api.download(api_client, remote_meta["id"], disk_path)

                stat_info = disk_path.stat()
                snap_state["files"][rel_posix] = {
                    "size": stat_info.st_size,
                    "mtime": stat_info.st_mtime,
                    "md5": remote_meta["md5"],
                    "drive_file_id": remote_meta["id"],
                    "drive_modified": remote_meta.get("modified"),
                }
                if sync_action.kind == "download_new":
                    stats["downloaded"] += 1
                else:
                    stats["updated"] += 1

            elif sync_action.kind in (
                "download_new_doc", "download_changed_doc", "download_changed_doc_keep_local"
            ):
                disk_path = root_dir / rel_posix
                disk_path.parent.mkdir(parents=True, exist_ok=True)
                remote_meta = remote_map[rel_posix]

                if sync_action.kind == "download_changed_doc_keep_local" and disk_path.exists():
                    # Nothing is ever silently destroyed: the local edit is renamed
                    # aside before the fresh download lands on top of it.
                    backup_rel = sync_engine.build_conflict_copy_path(
                        rel_posix, "local", set(local_map) | set(remote_map)
                    )
                    progress_ui.detail(f"keeping the local edit as {backup_rel}")
                    disk_path.rename(root_dir / backup_rel)

                gdrive_api.download_native(
                    api_client, remote_meta["id"], remote_meta["export_mime"], disk_path
                )
                stat_info = disk_path.stat()
                # md5 stays None: the snapshot compares Docs by drive_modified only.
                _write_snapshot_entry(
                    snap_state, rel_posix, stat_info.st_size, stat_info.st_mtime,
                    None, remote_meta["id"], remote_meta.get("modified"),
                )
                stats["downloaded"] += 1

            elif sync_action.kind == "recycle_local":
                disk_path = root_dir / rel_posix
                if disk_path.exists():
                    send2trash(str(disk_path))
                snap_state["files"].pop(rel_posix, None)
                stats["recycled"] += 1

            elif sync_action.kind == "link":
                local_meta = local_map[rel_posix]
                remote_meta = remote_map[rel_posix]
                snap_state["files"][rel_posix] = {
                    "size": local_meta["size"],
                    "mtime": local_meta["mtime"],
                    "md5": local_meta["md5"],
                    "drive_file_id": remote_meta["id"],
                    "drive_modified": remote_meta.get("modified"),
                }
                stats["linked"] += 1

            elif sync_action.kind == "forget":
                snap_state["files"].pop(rel_posix, None)

            # Recorded only after the action succeeded, so history never claims
            # work that did not happen.
            if sync_action.kind != "forget":
                journal.record(
                    root_dir, sync_action.kind, rel_posix,
                    snap_state["files"].get(rel_posix, {}).get("drive_file_id")
                    or (remote_map.get(rel_posix) or {}).get("id"),
                )
            _checkpoint_snapshot(root_dir, snap_state, progress_ui.completed)

        except Exception as err:
            stats["failed"] += 1
            print(f"  failed: {rel_posix} ({err})")

    return stats


def _write_snapshot_entry(
    snap_state, rel_posix, byte_size, mod_time, checksum, remote_id, remote_modified
):
    """Write one file's snapshot entry — the single place that shape is defined.

    Holds both fingerprints (local size/mtime/md5 + Drive id/modifiedTime) since
    the next run diffs each side against them. Call it right after each success,
    so an interrupted run resumes from the last completed file.
    """
    snap_state["files"][rel_posix] = {
        "size": byte_size,
        "mtime": mod_time,
        "md5": checksum,
        "drive_file_id": remote_id,
        "drive_modified": remote_modified,
    }


def _upload_new_local_file(api_client, root_dir, root_remote_id, dir_id_cache, rel_posix):
    """Upload a local file that has no counterpart in Drive yet."""
    parent_rel_posix = str(PurePosixPath(rel_posix).parent)
    parent_rel_posix = "" if parent_rel_posix == "." else parent_rel_posix
    parent_remote_id = ensure_drive_folder(
        api_client, parent_rel_posix, root_remote_id, dir_id_cache
    )
    return gdrive_api.upload(
        api_client, root_dir / rel_posix, parent_remote_id, PurePosixPath(rel_posix).name
    )


def resolve_conflict(
    api_client, root_dir, root_remote_id, snap_state, sync_action,
    local_map, remote_map, selected_choice, progress_ui=tracker.QUIET_TRACKER
):
    """choice: 'keep_both' | 'local' | 'drive' | 'skip'. Returns a note for the summary.

    One conflict can be three transfers, so each step reports itself - otherwise a
    single line sits on screen for a minute with nothing to say what it's doing.
    """
    rel_posix = sync_action.relpath
    disk_path = root_dir / rel_posix
    local_meta = local_map[rel_posix]
    remote_meta = remote_map[rel_posix]
    dir_id_cache = snap_state["folders"]

    if selected_choice == "skip":
        return f"skipped {rel_posix}"

    if selected_choice == "local":
        progress_ui.detail("uploading the local version over Drive's")
        remote_resp = gdrive_api.update(api_client, remote_meta["id"], disk_path)
        _write_snapshot_entry(
            snap_state, rel_posix, local_meta["size"], local_meta["mtime"],
            local_meta["md5"], remote_resp["id"], remote_resp.get("modifiedTime"),
        )
        return f"local kept for {rel_posix}"

    if selected_choice == "drive":
        progress_ui.detail("downloading Drive's version over the local one")
        gdrive_api.download(api_client, remote_meta["id"], disk_path)
        stat_info = disk_path.stat()
        _write_snapshot_entry(
            snap_state, rel_posix, stat_info.st_size, stat_info.st_mtime,
            remote_meta["md5"], remote_meta["id"], remote_meta.get("modified"),
        )
        return f"Drive kept for {rel_posix}"

    # keep_both
    occupied_paths = set(local_map) | set(remote_map)

    if sync_action.winner == "local":
        # Drive's version is preserved under a new name; local keeps the real one.
        remote_copy_rel = sync_engine.build_conflict_copy_path(rel_posix, "drive", occupied_paths)
        progress_ui.detail(f"downloading Drive's version as {remote_copy_rel}")
        gdrive_api.download(api_client, remote_meta["id"], root_dir / remote_copy_rel)
        progress_ui.detail(f"uploading {remote_copy_rel}")
        copy_resp = _upload_new_local_file(
            api_client, root_dir, root_remote_id, dir_id_cache, remote_copy_rel
        )
        copy_stat = (root_dir / remote_copy_rel).stat()
        _write_snapshot_entry(
            snap_state, remote_copy_rel, copy_stat.st_size, copy_stat.st_mtime,
            remote_meta["md5"], copy_resp["id"], copy_resp.get("modifiedTime"),
        )

        progress_ui.detail(f"uploading the local version as {rel_posix}")
        winner_resp = gdrive_api.update(api_client, remote_meta["id"], disk_path)
        _write_snapshot_entry(
            snap_state, rel_posix, local_meta["size"], local_meta["mtime"],
            local_meta["md5"], winner_resp["id"], winner_resp.get("modifiedTime"),
        )
        return f"kept both: {rel_posix} (local) + {remote_copy_rel}"

    if sync_action.winner == "drive":
        # Local version is renamed aside; Drive's version takes the real name.
        local_copy_rel = sync_engine.build_conflict_copy_path(rel_posix, "local", occupied_paths)
        progress_ui.detail(f"renaming the local version aside as {local_copy_rel}")
        (root_dir / rel_posix).rename(root_dir / local_copy_rel)
        progress_ui.detail(f"uploading {local_copy_rel}")
        copy_resp = _upload_new_local_file(
            api_client, root_dir, root_remote_id, dir_id_cache, local_copy_rel
        )
        _write_snapshot_entry(
            snap_state, local_copy_rel, local_meta["size"], local_meta["mtime"],
            local_meta["md5"], copy_resp["id"], copy_resp.get("modifiedTime"),
        )

        progress_ui.detail(f"downloading Drive's version as {rel_posix}")
        gdrive_api.download(api_client, remote_meta["id"], disk_path)
        stat_info = disk_path.stat()
        _write_snapshot_entry(
            snap_state, rel_posix, stat_info.st_size, stat_info.st_mtime,
            remote_meta["md5"], remote_meta["id"], remote_meta.get("modified"),
        )
        return f"kept both: {rel_posix} (Drive) + {local_copy_rel}"

    # tie: nobody keeps the original name
    local_copy_rel = sync_engine.build_conflict_copy_path(rel_posix, "local", occupied_paths)
    remote_copy_rel = sync_engine.build_conflict_copy_path(
        rel_posix, "drive", occupied_paths | {local_copy_rel}
    )

    progress_ui.detail(f"renaming the local version aside as {local_copy_rel}")
    (root_dir / rel_posix).rename(root_dir / local_copy_rel)
    progress_ui.detail(f"uploading {local_copy_rel}")
    local_resp = _upload_new_local_file(
        api_client, root_dir, root_remote_id, dir_id_cache, local_copy_rel
    )
    _write_snapshot_entry(
        snap_state, local_copy_rel, local_meta["size"], local_meta["mtime"],
        local_meta["md5"], local_resp["id"], local_resp.get("modifiedTime"),
    )

    progress_ui.detail(f"renaming Drive's version to {remote_copy_rel}")
    gdrive_api.rename(api_client, remote_meta["id"], PurePosixPath(remote_copy_rel).name)
    progress_ui.detail(f"downloading {remote_copy_rel}")
    gdrive_api.download(api_client, remote_meta["id"], root_dir / remote_copy_rel)
    copy_stat = (root_dir / remote_copy_rel).stat()
    _write_snapshot_entry(
        snap_state, remote_copy_rel, copy_stat.st_size, copy_stat.st_mtime,
        remote_meta["md5"], remote_meta["id"], remote_meta.get("modified"),
    )
    snap_state["files"].pop(rel_posix, None)
    return f"tie: kept {local_copy_rel} + {remote_copy_rel}"


def collect_conflict_choices(
    conflict_list, local_map, remote_map, is_interactive,
    override_rules=None, fallback_choice="keep_both"
):
    """Decide every conflict up front, before any transfer starts.

    Asking first means the user answers in the first few seconds and the rest of
    the run needs nobody watching it. Pure decisions — no Drive or disk writes.
    """
    override_rules = override_rules or {}
    decisions = []
    sticky_choice = None

    for sync_action in conflict_list:
        rule_choice = override_rules.get(sync_action.relpath)
        if rule_choice:
            print(f"   {sync_action.relpath}: '{rule_choice}' (from conflict_overrides)")
            decisions.append((sync_action, rule_choice))
            continue
        if sticky_choice:
            decisions.append((sync_action, sticky_choice))
            continue
        if is_interactive:
            chosen_opt, apply_all = console_io.ask_conflict(
                sync_action, local_map[sync_action.relpath], remote_map[sync_action.relpath]
            )
            if apply_all:
                sticky_choice = chosen_opt
        else:
            chosen_opt = fallback_choice
        decisions.append((sync_action, chosen_opt))

    return decisions


def apply_conflict_choices(
    api_client, root_dir, root_remote_id, snap_state, decisions, local_map, remote_map
):
    """Execute decisions already made. Never prompts."""
    outcome_notes = []
    progress_ui = tracker.ProgressTracker.for_conflicts(decisions)
    for sync_action, chosen_opt in decisions:
        if chosen_opt != "skip":
            progress_ui.item(tracker.RESOLUTION_TEXT.get(chosen_opt, chosen_opt), sync_action.relpath)
        try:
            outcome_notes.append(
                resolve_conflict(
                    api_client, root_dir, root_remote_id, snap_state,
                    sync_action, local_map, remote_map, chosen_opt, progress_ui
                )
            )
            # Saved after every conflict, not every CHECKPOINT_INTERVAL: one conflict is
            # three or four transfers, so the write costs nothing next to redoing it.
            snapshot.save_snapshot(root_dir, snap_state)
        except Exception as err:
            outcome_notes.append(f"failed {sync_action.relpath} ({err})")
    return outcome_notes