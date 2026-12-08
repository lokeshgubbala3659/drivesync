import fnmatch
import hashlib
import os
import sys
from pathlib import Path

BLOCK_READ_BYTES = 1024 * 1024  # 1 MiB


def _matches_any_rule(target_name, glob_rules):
    return any(fnmatch.fnmatch(target_name, rule) for rule in glob_rules)


def _partition_ignore_rules(ignore_rules):
    dir_rules = []
    file_rules = []
    for rule in ignore_rules:
        if rule.endswith("/"):
            dir_rules.append(rule.rstrip("/"))
        else:
            file_rules.append(rule)
    return dir_rules, file_rules


def calculate_md5(target_path):
    md5_digest = hashlib.md5()
    with open(target_path, "rb") as binary_stream:
        while data_block := binary_stream.read(BLOCK_READ_BYTES):
            md5_digest.update(data_block)
    return md5_digest.hexdigest()


def scan(root_dir, ignore_rules, cached_files):
    """Return {relpath: {"size", "mtime", "md5"}} for every non-ignored file.

    cached_files is the snapshot's files dict; when a file's size and mtime
    are unchanged we trust its stored md5 instead of re-reading the bytes.
    """
    root_dir = Path(root_dir)
    dir_rules, file_rules = _partition_ignore_rules(ignore_rules)
    discovered_files = {}

    def handle_walk_error(walk_err):
        """os.walk ignores unreadable directories by default: they simply vanish
        from the results, which is indistinguishable from "those files were
        deleted" - so drivesync would trash them in Drive. Refuse instead of
        guessing, and name the directory that could not be read.
        """
        err_msg = f"Cannot read {walk_err.filename}: {walk_err.strerror}"
        if sys.platform == "darwin":
            err_msg += (
                "\n\nOn macOS, background tools need Full Disk Access to read "
                "~/Desktop, ~/Documents\nand ~/Downloads. Grant it to whatever runs "
                "drivesync:\n"
                "  System Settings -> Privacy & Security -> Full Disk Access -> +\n"
                "  -> Cmd-Shift-G -> /usr/sbin/cron   (and your terminal app, for "
                "manual runs)"
            )
        raise SystemExit(err_msg)

    for active_dir, child_dirs, child_files in os.walk(root_dir, onerror=handle_walk_error):
        child_dirs[:] = [
            dir_name for dir_name in child_dirs
            if not _matches_any_rule(dir_name, dir_rules)
        ]

        for item_name in child_files:
            full_path = Path(active_dir) / item_name
            rel_posix = full_path.relative_to(root_dir).as_posix()

            if _matches_any_rule(item_name, file_rules):
                continue
            if _matches_any_rule(rel_posix, file_rules):
                continue

            try:
                stat_info = full_path.stat()
            except OSError:
                continue  # vanished or unreadable between walk and stat

            byte_size = stat_info.st_size
            mod_time = stat_info.st_mtime

            cached_meta = cached_files.get(rel_posix)
            if (
                cached_meta is not None
                and cached_meta.get("size") == byte_size
                and cached_meta.get("mtime") == mod_time
            ):
                checksum = cached_meta["md5"]
            else:
                try:
                    checksum = calculate_md5(full_path)
                except OSError:
                    continue

            discovered_files[rel_posix] = {"size": byte_size, "mtime": mod_time, "md5": checksum}
    return discovered_files