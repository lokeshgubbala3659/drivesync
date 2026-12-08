import copy
import json
import os
from pathlib import Path


SNAPSHOT_DIR_NAME = ".drivesync"
SNAPSHOT_FILE_NAME = "state.json"

INITIAL_SNAPSHOT = {
    "files": {},
    "folders": {},
    "changes_page_token": None,
    "last_pull_ok": None,
    "last_push_ok": None,
}


def snapshot_path(target_dir):
    return Path(target_dir) / SNAPSHOT_DIR_NAME / SNAPSHOT_FILE_NAME


def load_snapshot(target_dir):
    snap_file = snapshot_path(target_dir)
    if not snap_file.exists():
        return copy.deepcopy(INITIAL_SNAPSHOT)

    try:
        parsed_snap = json.loads(snap_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as decode_err:
        raise SystemExit(
            f"{snap_file} is corrupt ({decode_err}).\n"
            f"Delete the {SNAPSHOT_DIR_NAME} folder and run `drivesync sync` - "
            "the first sync re-links both sides without deleting anything."
        )

    hydrated_snap = copy.deepcopy(INITIAL_SNAPSHOT)
    hydrated_snap.update(parsed_snap)
    return hydrated_snap


def save_snapshot(target_dir, snap_data):
    snap_file = snapshot_path(target_dir)
    snap_file.parent.mkdir(exist_ok=True)
    temp_file = snap_file.with_name(SNAPSHOT_FILE_NAME + ".tmp")
    temp_file.write_text(json.dumps(snap_data, indent=2), encoding="utf-8")
    os.replace(temp_file, snap_file)