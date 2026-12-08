"""A per-folder record of what drivesync actually did.

The sync log answers "did the tick run?"; this answers "what did it do to my
files?" - which matters because most runs happen while nobody is watching.

One JSON object per line (JSONL) so appending is a single write with no parsing,
and a truncated last line from a crash costs one record instead of the whole file.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from .snapshot import SNAPSHOT_DIR_NAME

JOURNAL_FILENAME = "history.jsonl"

# Roughly a few thousand entries. Old history is nice to have, not worth letting a
# hidden file grow without limit inside someone's synced folder.
MAX_JOURNAL_BYTES = 512 * 1024


def journal_path(root_dir):
    return Path(root_dir) / SNAPSHOT_DIR_NAME / JOURNAL_FILENAME


def record(root_dir, event_kind, rel_posix, remote_id=None):
    """Append one action. Never raises: losing a history line must not fail a sync."""
    log_record = {
        "at": datetime.now(timezone.utc).isoformat(),
        "kind": event_kind,
        "path": rel_posix,
    }
    if remote_id:
        log_record["drive_file_id"] = remote_id
    try:
        target_file = journal_path(root_dir)
        target_file.parent.mkdir(parents=True, exist_ok=True)
        with open(target_file, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(log_record) + "\n")
    except OSError:
        pass


def trim_if_large(root_dir):
    """Drop the oldest half once the file gets big. Called once per run, not per
    file, so the cost is a single stat in the common case."""
    target_file = journal_path(root_dir)
    try:
        if not target_file.exists() or target_file.stat().st_size <= MAX_JOURNAL_BYTES:
            return
        raw_lines = target_file.read_text(encoding="utf-8").splitlines()
        target_file.write_text("\n".join(raw_lines[len(raw_lines) // 2:]) + "\n", encoding="utf-8")
    except OSError:
        pass


def read(root_dir, max_entries=None):
    """Newest first. Skips malformed lines rather than failing - a half-written
    line from a killed process should not make the whole history unreadable."""
    target_file = journal_path(root_dir)
    if not target_file.exists():
        return []

    parsed_records = []
    try:
        for raw_line in target_file.read_text(encoding="utf-8").splitlines():
            if not raw_line.strip():
                continue
            try:
                parsed_records.append(json.loads(raw_line))
            except json.JSONDecodeError:
                continue
    except OSError:
        return []

    parsed_records.reverse()
    return parsed_records[:max_entries] if max_entries else parsed_records