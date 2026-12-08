from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath

# Local mtime and Drive's modifiedTime come from different clocks; anything
# closer than this counts as "same time" -> no winner, keep both.
CLOCK_SKEW_TOLERANCE_SEC = 5

# Actions that carry a change FROM local TO Drive.
# `drivesync push` executes exactly these; `pull` ignores them.
PUSH_ACTION_KINDS = {
    "upload_new",       # file exists locally, not in Drive        -> create it in Drive
    "upload_changed",   # local copy edited since last sync        -> overwrite Drive's copy
    "trash_remote",     # file deleted locally                     -> move Drive's copy to trash
}

# Actions that carry a change FROM Drive TO local.
# `drivesync pull` executes exactly these; `push` ignores them.
PULL_ACTION_KINDS = {
    "download_new",     # file exists in Drive, not locally        -> create it on disk
    "download_changed", # Drive's copy edited since last sync      -> overwrite the local file
    "recycle_local",    # file deleted in Drive                    -> send local copy to Recycle Bin
}

# Google Docs/Sheets/Slides. Separate kinds because they transfer through a format
# conversion and compare by modification time instead of md5.
NATIVE_PULL_KINDS = {
    "download_new_doc",                # Doc in Drive with no local file yet
    "download_changed_doc",            # Doc edited in Drive
    "download_changed_doc_keep_local", # both sides edited; local saved aside first
}
NATIVE_PUSH_KINDS = {
    "upload_changed_doc",              # local .docx edited -> back into the same Doc
    "upload_changed_doc_keep_drive",   # both sides edited; Drive's saved aside first
}

# There is deliberately no "upload_new_doc": a local .docx with no counterpart in
# Drive is an ordinary file and uploads as a plain .docx. Docs are born in Drive;
# drivesync can only carry edits back into one that already exists.
PULL_ACTION_KINDS |= NATIVE_PULL_KINDS
PUSH_ACTION_KINDS |= NATIVE_PUSH_KINDS


@dataclass
class SyncAction:
    kind: str
    relpath: str
    reason: str
    winner: str = ""  # conflicts only: "local", "drive", or "" for a tie


def parse_drive_timestamp(rfc3339_str):
    """Drive sends RFC-3339 text ('2026-07-31T10:00:00.000Z'); mtimes are floats."""
    if not rfc3339_str:
        return None
    return datetime.fromisoformat(
        rfc3339_str.replace("Z", "+00:00")
    ).timestamp()


def resolve_conflict_winner(local_meta, remote_meta):
    """Newest wins; too close to call means no winner and both copies are kept."""
    remote_ts = parse_drive_timestamp(remote_meta.get("modified"))
    local_ts = local_meta.get("mtime")
    if remote_ts is None or local_ts is None:
        return ""
    if abs(local_ts - remote_ts) <= CLOCK_SKEW_TOLERANCE_SEC:
        return ""
    return "local" if local_ts > remote_ts else "drive"


def build_conflict_copy_path(rel_posix, origin_side, existing_paths=()):
    """'notes.docx' + 'local' -> 'notes (local copy).docx', numbered if taken."""
    posix_path = PurePosixPath(rel_posix)
    dir_prefix = str(posix_path.parent) if str(posix_path.parent) != "." else ""

    def format_name(tag):
        candidate_file = f"{posix_path.stem} ({tag}){posix_path.suffix}"
        return f"{dir_prefix}/{candidate_file}" if dir_prefix else candidate_file

    proposed_path = format_name(f"{origin_side} copy")
    suffix_num = 2
    while proposed_path in existing_paths:
        proposed_path = format_name(f"{origin_side} copy {suffix_num}")
        suffix_num += 1
    return proposed_path


def compute_sync_plan(local_map, remote_map, snapshot_map):
    planned_actions = []
    unified_paths = sorted(
        set(local_map) | set(remote_map) | set(snapshot_map)
    )

    for rel_posix in unified_paths:
        local_meta = local_map.get(rel_posix)
        remote_meta = remote_map.get(rel_posix)
        snap_meta = snapshot_map.get(rel_posix)

        exists_locally = local_meta is not None
        exists_remotely = remote_meta is not None
        exists_in_snap = snap_meta is not None
        is_google_doc = bool(remote_meta and remote_meta.get("is_google_native"))

        modified_locally = (
            exists_locally and exists_in_snap and local_meta["md5"] != snap_meta.get("md5")
        )
        if is_google_doc:
            # Exports are not byte-stable: the same untouched Doc exports to different
            # bytes every time, so an md5 comparison would report "changed" forever
            # and re-download on every run. Drive's modifiedTime is the only signal.
            modified_remotely = exists_in_snap and (
                remote_meta.get("modified") != snap_meta.get("drive_modified")
            )
        else:
            modified_remotely = (
                exists_remotely and exists_in_snap and remote_meta["md5"] != snap_meta.get("md5")
            )

        if not exists_in_snap:
            if exists_locally and not exists_remotely:
                planned_actions.append(SyncAction("upload_new", rel_posix, "new local file"))
            elif exists_remotely and not exists_locally:
                planned_actions.append(SyncAction(
                    "download_new_doc" if is_google_doc else "download_new",
                    rel_posix,
                    "new Doc in Drive" if is_google_doc else "new file in Drive",
                ))
            elif is_google_doc:
                # A Doc and a local file of the same name: no md5 to compare them by,
                # so treat it as a conflict rather than guessing they match.
                planned_actions.append(SyncAction(
                    "conflict_doc", rel_posix,
                    "a Doc and a local file share this name",
                    resolve_conflict_winner(local_meta, remote_meta),
                ))
            elif local_meta["md5"] == remote_meta["md5"]:
                planned_actions.append(SyncAction("link", rel_posix, "identical on both sides"))
            else:
                planned_actions.append(SyncAction(
                    "conflict", rel_posix,
                    "exists on both sides with different content",
                    resolve_conflict_winner(local_meta, remote_meta),
                ))
        elif exists_locally and exists_remotely:
            if modified_locally and modified_remotely:
                planned_actions.append(SyncAction(
                    "conflict_doc" if is_google_doc else "conflict",
                    rel_posix,
                    "changed locally and in Drive",
                    resolve_conflict_winner(local_meta, remote_meta),
                ))
            elif modified_locally:
                planned_actions.append(SyncAction(
                    "upload_changed_doc" if is_google_doc else "upload_changed",
                    rel_posix, "changed locally",
                ))
            elif modified_remotely:
                planned_actions.append(SyncAction(
                    "download_changed_doc" if is_google_doc else "download_changed",
                    rel_posix, "changed in Drive",
                ))
        elif exists_remotely and not exists_locally:
            if modified_remotely:
                planned_actions.append(SyncAction(
                    "download_new_doc" if is_google_doc else "download_new",
                    rel_posix, "deleted locally but changed in Drive",
                ))
            else:
                planned_actions.append(SyncAction("trash_remote", rel_posix, "deleted locally"))
        elif exists_locally and not exists_remotely:
            if modified_locally:
                planned_actions.append(
                    SyncAction("upload_new", rel_posix, "deleted in Drive but changed locally")
                )
            else:
                planned_actions.append(SyncAction("recycle_local", rel_posix, "deleted in Drive"))
        else:
            planned_actions.append(SyncAction("forget", rel_posix, "gone from both sides"))

    return planned_actions


# Which side each deletion removes a file FROM. Reads backwards at a glance:
# trash_remote deletes from Drive, recycle_local deletes from the local disk.
# Inverting this would silently reverse the delete_policy guarantee.
ACTION_DELETE_TARGET = {
    "recycle_local": "local",
    "trash_remote": "drive",
}


def enforce_delete_policy(action_list, policy_map):
    """Drop deletions on any side set to never_delete. Returns (actions, notes).

    The snapshot entry is deliberately left in place, so the file simply stays on
    the other side rather than coming back on the next sync. Notes are footnotes,
    not pending changes: the situation is permanent by design, so counting it
    would mean `status` could never print "Everything is in sync." again.
    """
    retained = []
    skipped = {"local": [], "drive": []}

    for item in action_list:
        target_side = ACTION_DELETE_TARGET.get(item.kind)
        if target_side and policy_map.get(target_side) == "never_delete":
            skipped[target_side].append(item.relpath)
        else:
            retained.append(item)

    footnotes = []
    if skipped["drive"]:
        footnotes.append(
            f'{len(skipped["drive"])} file(s) deleted locally are kept in Drive '
            f'(delete_policy for drive is "never_delete").'
        )
    if skipped["local"]:
        footnotes.append(
            f'{len(skipped["local"])} file(s) deleted in Drive are kept locally '
            f'(delete_policy for local is "never_delete").'
        )
    return retained, footnotes


def verify_deletion_threshold(action_list, total_local, total_remote, pct_limit, min_files):
    """Refuse runs that would delete an implausible share of a folder.

    A bug that makes one side look empty turns into silent mass deletion: every
    file "vanished remotely", so every local copy goes to the Recycle Bin and the
    run reports success. Deleting most of a folder at once is rare enough that
    asking for confirmation costs nothing and converts that class of bug into a
    message. Returns the message, or None if the run looks ordinary.

    Two thresholds, because either alone misfires: a percentage would trip on
    deleting 3 of 4 files in a tiny folder, and a bare count would trip on a
    routine cleanup of 20 files out of 4000.
    """
    if pct_limit <= 0:
        return None

    for action_kind, side_desc, target_bin, item_total in (
        ("recycle_local", "local files", "the Recycle Bin", total_local),
        ("trash_remote", "Drive files", "Drive's trash", total_remote),
    ):
        delete_count = sum(1 for item in action_list if item.kind == action_kind)
        if item_total == 0 or delete_count < min_files:
            continue
        delete_pct = 100 * delete_count / item_total
        if delete_pct < pct_limit:
            continue
        return (
            f"Refusing to continue: this would move {delete_count} of {item_total} {side_desc} "
            f"({delete_pct:.0f}%) to {target_bin}.\n"
            f"That usually means the other side looked empty when it should not have "
            f"- a network, permissions or configuration problem.\n"
            f"Run `drivesync status` to see what changed. If this really is what you "
            f"want, re-run with --allow-mass-delete."
        )
    return None


def filter_native_docs(action_list, remote_map, mode_map):
    """Filter Doc actions by each file's own mode. Returns (actions, notes).

    Notes are footnotes for `status`: things the mode will never do. They are
    deliberately NOT pending actions - a locally edited Doc under download_only
    has nothing to transfer, so counting it would mean `status` could never print
    "Everything is in sync." again, nagging about something the user cannot clear.
    """
    retained = []
    footnotes = []

    for item in action_list:
        remote_meta = remote_map.get(item.relpath) or {}
        doc_category = remote_meta.get("native_type")

        if doc_category is None:
            retained.append(item)
            continue

        active_mode = mode_map.get(doc_category, "skip")

        if active_mode == "skip":
            continue

        if active_mode == "two_way":
            retained.append(item)
            continue

        if active_mode == "download_only":
            if item.kind in NATIVE_PUSH_KINDS:
                footnotes.append(
                    f'"{item.relpath}" has local edits that will never be uploaded '
                    f'({doc_category} mode is "download_only").'
                )
            elif item.kind == "conflict_doc":
                retained.append(SyncAction(
                    "download_changed_doc_keep_local", item.relpath,
                    "changed both sides; the local file is kept as a copy",
                ))
            else:
                retained.append(item)

        elif active_mode == "upload_only":
            if item.kind in NATIVE_PULL_KINDS:
                footnotes.append(
                    f'"{item.relpath}" changed in Drive but will never be downloaded '
                    f'({doc_category} mode is "upload_only").'
                )
            elif item.kind == "conflict_doc":
                retained.append(SyncAction(
                    "upload_changed_doc_keep_drive", item.relpath,
                    "changed both sides; Drive's version is kept as a copy",
                ))
            else:
                retained.append(item)

    return retained, footnotes


def make_initial_sync_safe(action_list):
    """First sync must never delete: turn deletions into links/noops."""
    safe_list = []
    for item in action_list:
        if item.kind == "trash_remote":
            safe_list.append(SyncAction("upload_new", item.relpath, "first sync: keeping local file"))
        elif item.kind == "recycle_local":
            safe_list.append(
                SyncAction("download_new", item.relpath, "first sync: keeping Drive file")
            )
        elif item.kind == "forget":
            continue
        else:
            safe_list.append(item)
    return safe_list