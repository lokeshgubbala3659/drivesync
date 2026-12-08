"""Per-file progress lines for long transfers.

print() only, never sys.stdout.write(): the scheduled task runs pythonw.exe, where
sys.stdout is None. print() handles that (CPython returns early); a direct .write()
would raise AttributeError only under the scheduler and never when tested by hand.

No carriage-return progress bar for the same reason - these lines end up in a log
file as often as on a screen, and \r renders as garbage there. One line per unit of
work reads correctly in both places.
"""

LABEL_MAX_CHARS = 60
SUBSTEP_PREFIX = " " * 8

# Kinds that move bytes and take real time. "link" and "forget" only touch the
# snapshot in memory, so counting them would inflate the total and make the
# numbers lie about how much work is left.
ACTIVE_TRANSFER_KINDS = {
    "upload_new", "upload_changed",
    "download_new", "download_changed",
    "trash_remote", "recycle_local",
    "download_new_doc", "download_changed_doc", "download_changed_doc_keep_local",
    "upload_changed_doc", "upload_changed_doc_keep_drive",
}

ACTION_LABELS = {
    "upload_new": "uploading",
    "upload_changed": "updating on Drive",
    "download_new": "downloading",
    "download_changed": "updating locally",
    "trash_remote": "trashing on Drive",
    "recycle_local": "recycling locally",
    "download_new_doc": "downloading Doc",
    "download_changed_doc": "downloading Doc again",
    "download_changed_doc_keep_local": "downloading Doc (local kept)",
    "upload_changed_doc": "uploading into the Doc",
    "upload_changed_doc_keep_drive": "uploading into the Doc (Drive kept)",
}

RESOLUTION_TEXT = {
    "keep_both": "keeping both:",
    "local": "local wins:",
    "drive": "Drive wins:",
}


def _truncate_path(display_name):
    """Keep the tail: the filename matters more than the leading directories."""
    if len(display_name) <= LABEL_MAX_CHARS:
        return display_name
    return "..." + display_name[-(LABEL_MAX_CHARS - 3):]


class ProgressTracker:
    """Numbers each unit of work as it starts, with optional sub-steps beneath it."""

    def __init__(self, total_items):
        self.total = total_items
        self.completed = 0
        self._digit_width = len(str(total_items)) if total_items else 1

    @classmethod
    def for_actions(cls, action_list):
        return cls(sum(1 for item in action_list if item.kind in ACTIVE_TRANSFER_KINDS))

    @classmethod
    def for_conflicts(cls, resolutions):
        return cls(sum(1 for _, decision in resolutions if decision != "skip"))

    def item(self, verb_label, display_name):
        """Print before the work, not after: if a file hangs, its name is the last
        thing on screen, which is exactly what you need to know."""
        self.completed += 1
        print(f"  [{self.completed:>{self._digit_width}}/{self.total}] "
              f"{verb_label} {_truncate_path(display_name)}")

    def detail(self, note_text):
        """A sub-step of the current item - one conflict can be three transfers."""
        print(f"{SUBSTEP_PREFIX}-> {note_text}")

    def starting(self, sync_action):
        if sync_action.kind not in ACTIVE_TRANSFER_KINDS:
            return
        self.item(ACTION_LABELS.get(sync_action.kind, sync_action.kind), sync_action.relpath)


class NullTracker(ProgressTracker):
    """For callers that don't want output. Saves every call site an `if tracker:`."""

    def __init__(self):
        super().__init__(0)

    def item(self, verb_label, display_name):
        pass

    def detail(self, note_text):
        pass

    def starting(self, sync_action):
        pass


QUIET_TRACKER = NullTracker()