import json
from pathlib import Path

from .app_paths import FOLDER_REGISTRY_FILE

CONFIG_FILENAME = ".googledrive.json"


DEFAULT_SETTINGS = {
    "drive_folder_id": "",
    "drive_folder_name": "",
    "schedule": {
        "pull_every_minutes": 30,
        "push_every_minutes": 50,
    },
    "ignore": [
        # drivesync's own files
        ".drivesync/",
        ".googledrive.json",
        # editor / OS clutter
        "~$*",
        "*.tmp",
        "desktop.ini",
        "Thumbs.db",
        ".DS_Store",
        # developer junk: rebuildable, huge, and pointless in Drive
        ".venv/",
        "venv/",
        "env/",
        "__pycache__/",
        "*.pyc",
        "node_modules/",
        ".git/",
        ".idea/",
        ".vscode/",
        "build/",
        "dist/",
        "*.egg-info/",
    ],
    # "ask" prompts per conflict in a terminal; "keep_both" never prompts.
    # Scheduled runs (drivesync tick) always behave as "keep_both".
    "conflict_policy": "ask",
    # Per-file standing answers, e.g. {"notes/scratch.txt": "local"}.
    # Checked before prompting; values: keep_both | local | drive | skip.
    "conflict_overrides": {},
    # Per side, naming the side a file is deleted FROM. See _normalize_delete_policy.
    "delete_policy": {"local": "trash", "drive": "trash"},
    # Safety net against bugs that make one side look empty. A run is refused when
    # it would delete at least max_delete_minimum files AND at least
    # max_delete_percent of that side. Set max_delete_percent to 0 to disable.
    "max_delete_percent": 25,
    "max_delete_minimum": 10,
    # Google Docs/Sheets/Slides, per type. See _normalize_google_native below.
    "google_native": {"docs": "download_only", "sheets": "skip", "slides": "download_only"},
}

ALLOWED_DELETE_POLICIES = {
    "trash",         # deletions propagate, recoverably (Recycle Bin / Drive trash)
    "never_delete",  # deletions never propagate; the other side keeps the file
}
# The key names the side a file is deleted FROM: "drive" governs trashing files in
# Drive, "local" governs recycling local files. Getting this backwards would
# silently invert the guarantee, so it is spelled out here and unit-tested.
SYNC_SIDES = ("local", "drive")
DEFAULT_DELETE_BEHAVIOR = {"local": "trash", "drive": "trash"}


def _normalize_delete_policy(raw_policy_val, cfg_file_path):
    """Accepts one policy name for both sides, or a per-side object.
    Always returns the per-side dict, so no caller handles two shapes."""
    if raw_policy_val is None:
        return dict(DEFAULT_DELETE_BEHAVIOR)

    if isinstance(raw_policy_val, str):
        if raw_policy_val not in ALLOWED_DELETE_POLICIES:
            raise SystemExit(
                f'{cfg_file_path}: unknown delete_policy "{raw_policy_val}". '
                f'Valid policies: {", ".join(sorted(ALLOWED_DELETE_POLICIES))}.'
            )
        return {side: raw_policy_val for side in SYNC_SIDES}

    if not isinstance(raw_policy_val, dict):
        raise SystemExit(
            f'{cfg_file_path}: "delete_policy" must be a policy name or an object '
            f'with the keys {", ".join(SYNC_SIDES)}.'
        )

    resolved_policies = dict(DEFAULT_DELETE_BEHAVIOR)
    for target_side, chosen_policy in raw_policy_val.items():
        if target_side not in SYNC_SIDES:
            raise SystemExit(
                f'{cfg_file_path}: unknown delete_policy side "{target_side}". '
                f'Valid sides: {", ".join(SYNC_SIDES)}.'
            )
        if chosen_policy not in ALLOWED_DELETE_POLICIES:
            raise SystemExit(
                f'{cfg_file_path}: unknown delete_policy "{chosen_policy}" for {target_side}. '
                f'Valid policies: {", ".join(sorted(ALLOWED_DELETE_POLICIES))}.'
            )
        resolved_policies[target_side] = chosen_policy
    return resolved_policies


ALLOWED_NATIVE_MODES = {"skip", "download_only", "upload_only", "two_way"}
GOOGLE_DOC_TYPES = ("docs", "sheets", "slides")

# Sheets default to skip: .xlsx cannot carry cross-sheet formulas, charts or
# filter views, so a round trip can quietly break a working spreadsheet.
DEFAULT_NATIVE_MODES = {"docs": "download_only", "sheets": "skip", "slides": "download_only"}


def _normalize_google_native(raw_native_val, cfg_file_path):
    """Accepts a single mode name for all three types, or a per-type object.
    Always returns the per-type dict, so no caller handles two shapes."""
    if raw_native_val is None:
        return dict(DEFAULT_NATIVE_MODES)

    if isinstance(raw_native_val, str):
        if raw_native_val not in ALLOWED_NATIVE_MODES:
            raise SystemExit(
                f'{cfg_file_path}: unknown google_native mode "{raw_native_val}". '
                f'Valid modes: {", ".join(sorted(ALLOWED_NATIVE_MODES))}.'
            )
        return {doc_type: raw_native_val for doc_type in GOOGLE_DOC_TYPES}

    if not isinstance(raw_native_val, dict):
        raise SystemExit(
            f'{cfg_file_path}: "google_native" must be a mode name or an object with '
            f'the keys {", ".join(GOOGLE_DOC_TYPES)}.'
        )

    resolved_modes = dict(DEFAULT_NATIVE_MODES)
    for doc_type, chosen_mode in raw_native_val.items():
        if doc_type not in GOOGLE_DOC_TYPES:
            raise SystemExit(
                f'{cfg_file_path}: unknown google_native type "{doc_type}". '
                f'Valid types: {", ".join(GOOGLE_DOC_TYPES)}.'
            )
        if chosen_mode not in ALLOWED_NATIVE_MODES:
            raise SystemExit(
                f'{cfg_file_path}: unknown google_native mode "{chosen_mode}" for {doc_type}. '
                f'Valid modes: {", ".join(sorted(ALLOWED_NATIVE_MODES))}.'
            )
        resolved_modes[doc_type] = chosen_mode
    return resolved_modes


def load_config(target_dir):
    cfg_file_path = Path(target_dir) / CONFIG_FILENAME
    if not cfg_file_path.exists():
        raise SystemExit(f"Not a drivesync folder ({CONFIG_FILENAME} missing). Run: drivesync init")
    try:
        parsed_data = json.loads(cfg_file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as decode_err:
        raise SystemExit(
            f"{cfg_file_path} is not valid JSON ({decode_err}). Fix it or delete it and re-run init"
        )

    final_settings = {**DEFAULT_SETTINGS, **parsed_data}
    final_settings["schedule"] = {
        **DEFAULT_SETTINGS["schedule"],
        **parsed_data.get("schedule", {}),
    }

    final_settings["google_native"] = _normalize_google_native(
        parsed_data.get("google_native"), cfg_file_path
    )
    final_settings["delete_policy"] = _normalize_delete_policy(
        parsed_data.get("delete_policy"), cfg_file_path
    )

    if not final_settings["drive_folder_id"]:
        raise SystemExit(f"{cfg_file_path} has no drive_folder_id. Re-run: drivesync init")
    return final_settings


def save_config(target_dir, settings_data):
    cfg_file_path = Path(target_dir) / CONFIG_FILENAME
    cfg_file_path.write_text(json.dumps(settings_data, indent=2), encoding="utf-8")


def find_config_root(origin_path):
    """Return the nearest folder (here or above) containing a config, else None."""
    for dir_candidate in [Path(origin_path)] + list(Path(origin_path).parents):
        if (dir_candidate / CONFIG_FILENAME).exists():
            return dir_candidate
    return None


def register_folder(target_dir):
    FOLDER_REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tracked_dirs = []
    if FOLDER_REGISTRY_FILE.exists():
        tracked_dirs = json.loads(FOLDER_REGISTRY_FILE.read_text(encoding="utf-8"))
    resolved_dir_str = str(Path(target_dir).resolve())
    if resolved_dir_str not in tracked_dirs:
        tracked_dirs.append(resolved_dir_str)
        FOLDER_REGISTRY_FILE.write_text(json.dumps(tracked_dirs, indent=2), encoding="utf-8")


def registered_folders():
    """All registered folders that still exist on disk."""
    if not FOLDER_REGISTRY_FILE.exists():
        return []
    tracked_dirs = json.loads(FOLDER_REGISTRY_FILE.read_text(encoding="utf-8"))
    return [Path(dir_entry) for dir_entry in tracked_dirs if Path(dir_entry).exists()]