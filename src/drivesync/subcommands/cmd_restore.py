"""Bring one file back from Drive.

Needed because a file can be present in Drive and absent locally while drivesync
considers the matter settled - most obviously under delete_policy "never_delete",
where a local deletion is deliberately not propagated and so never comes back.
Without this, the only fix was hand-editing state.json.
"""

import difflib
from pathlib import Path

from googleapiclient.errors import HttpError

from .. import oauth_client, settings, gdrive_api, journal, snapshot


def run(cli_args):
    root_dir = settings.find_config_root(Path.cwd())
    if root_dir is None:
        raise SystemExit("Not a drivesync folder. Run: drivesync init")

    dir_settings = settings.load_config(root_dir)
    snap_state = snapshot.load_snapshot(root_dir)
    api_client = oauth_client.get_service()

    try:
        remote_map, _remote_dirs, _ignored = gdrive_api.list_tree(
            api_client, dir_settings["drive_folder_id"]
        )
    except HttpError as api_err:
        raise SystemExit(f"Google Drive API error: {api_err.reason}")
    except OSError:
        raise SystemExit("Network error - are you connected to the internet?")

    target_rel = cli_args.path.replace("\\", "/").lstrip("./")
    remote_meta = remote_map.get(target_rel)

    if remote_meta is None:
        # A wrong path is the likely mistake, so help rather than just refusing.
        # Substring match finds "notes/unit-3.pdf" from "unit-3"; close-match finds
        # the typo case ("histry-demo.txt"). Neither alone covers both.
        suggestions = [
            path_key for path_key in sorted(remote_map)
            if target_rel.lower() in path_key.lower()
        ][:10]
        if not suggestions:
            suggestions = difflib.get_close_matches(target_rel, sorted(remote_map), n=5, cutoff=0.6)
        err_msg = (
            f'"{target_rel}" is not in the Drive folder '
            f'"{dir_settings["drive_folder_name"]}".'
        )
        if suggestions:
            err_msg += "\n\nDid you mean:\n" + "\n".join(f"  {path_key}" for path_key in suggestions)
        else:
            err_msg += "\nRun `drivesync status` to see what Drive has."
        raise SystemExit(err_msg)

    disk_path = root_dir / target_rel
    if disk_path.exists() and not cli_args.force:
        raise SystemExit(
            f"{disk_path} already exists.\n"
            "Re-run with --force to overwrite it with Drive's copy."
        )

    disk_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"restoring {target_rel}")

    try:
        if remote_meta.get("is_google_native"):
            gdrive_api.download_native(
                api_client, remote_meta["id"], remote_meta["export_mime"], disk_path
            )
            stat_info = disk_path.stat()
            checksum = None
        else:
            gdrive_api.download(api_client, remote_meta["id"], disk_path)
            stat_info = disk_path.stat()
            checksum = remote_meta["md5"]
    except HttpError as api_err:
        raise SystemExit(f"Google Drive API error: {api_err.reason}")

    # Record it as synced, so the next run sees a settled file instead of deciding
    # it is a new local file to upload.
    snap_state["files"][target_rel] = {
        "size": stat_info.st_size,
        "mtime": stat_info.st_mtime,
        "md5": checksum,
        "drive_file_id": remote_meta["id"],
        "drive_modified": remote_meta.get("modified"),
    }
    snapshot.save_snapshot(root_dir, snap_state)
    journal.record(root_dir, "restore", target_rel, remote_meta["id"])

    print(f"Restored to {disk_path}")