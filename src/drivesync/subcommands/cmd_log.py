"""Show what drivesync did to this folder, most recent first."""

from datetime import datetime
from pathlib import Path

from .. import settings, journal

# Past tense: this is a record of what happened, not a plan.
EVENT_LABELS = {
    "upload_new": "uploaded",
    "upload_changed": "updated in Drive",
    "download_new": "downloaded",
    "download_changed": "updated locally",
    "trash_remote": "trashed in Drive",
    "recycle_local": "moved to Recycle Bin",
    "link": "linked",
    "download_new_doc": "downloaded Doc",
    "download_changed_doc": "downloaded Doc again",
    "download_changed_doc_keep_local": "downloaded Doc, kept local copy",
    "upload_changed_doc": "uploaded into Doc",
    "upload_changed_doc_keep_drive": "uploaded into Doc, kept Drive copy",
    "restore": "restored from Drive",
}

# A gap this long means a different run - blank line between runs so the history
# reads as sessions rather than one undifferentiated stream.
SESSION_GAP_SEC = 120


def _to_local_dt(iso_str):
    try:
        return datetime.fromisoformat(iso_str).astimezone()
    except (ValueError, TypeError):
        return None


def run(cli_args):
    root_dir = settings.find_config_root(Path.cwd())
    if root_dir is None:
        raise SystemExit("Not a drivesync folder. Run: drivesync init")

    max_entries = None if cli_args.all else cli_args.number
    records = journal.read(root_dir, max_entries)

    if not records:
        print("No history yet for this folder.")
        print("It is written as drivesync syncs; run `drivesync sync` first.")
        return

    print(f"Folder : {root_dir}")
    print(f"History: {journal.journal_path(root_dir)}\n")

    prev_dt = None
    for item in records:
        event_dt = _to_local_dt(item.get("at"))
        if (prev_dt and event_dt
                and (prev_dt - event_dt).total_seconds() > SESSION_GAP_SEC):
            print()
        prev_dt = event_dt

        formatted_ts = event_dt.strftime("%Y-%m-%d %H:%M:%S") if event_dt else "unknown time"
        event_label = EVENT_LABELS.get(item.get("kind"), item.get("kind", "?"))
        print(f"  {formatted_ts}  {event_label:<28} {item.get('path', '')}")

    if not cli_args.all:
        print(f"\nShowing the last {len(records)}. Use --all for everything, "
              f"-n N for a different count.")