"""Interactive prompts. Kept apart so executors stay non-interactive."""

import sys
from datetime import datetime, timezone

from . import sync_engine

# letter -> (choice, apply_to_all).  Uppercase = apply to every remaining conflict.
KEY_DECISION_MAP = {
    "k": ("keep_both", False),
    "l": ("local", False),
    "d": ("drive", False),
    "s": ("skip", False),
    "K": ("keep_both", True),
    "L": ("local", True),
    "D": ("drive", True),
    "S": ("skip", True),
}


def should_prompt(cli_args, dir_settings):
    if getattr(cli_args, "yes", False):
        return False
    if dir_settings.get("conflict_policy") == "keep_both":
        return False
    return sys.stdin.isatty()


def _format_utc_time(epoch_ts):
    if epoch_ts is None:
        return "unknown"
    return datetime.fromtimestamp(epoch_ts, timezone.utc).strftime("%Y-%m-%d %H:%M")


def ask_conflict(sync_action, local_meta, remote_meta):
    """Returns (choice, apply_to_all). Uppercase answers apply to all remaining."""
    remote_ts = sync_engine.parse_drive_timestamp(remote_meta.get("modified"))
    print(f"\nCONFLICT: {sync_action.relpath}")
    print(f"   local : {local_meta['size']:>10,} B   {_format_utc_time(local_meta.get('mtime'))}")
    print(f"   Drive : {remote_meta['size']:>10,} B   {_format_utc_time(remote_ts)}")
    if sync_action.winner:
        print(f"   ({sync_action.winner} is newer)")

    while True:
        try:
            user_key = _prompt_selection()
        except EOFError:
            # No one is there to answer (scheduled run, piped input) -> safe default.
            print("   no input available; keeping both copies")
            return ("keep_both", True)

        if user_key in KEY_DECISION_MAP:
            return KEY_DECISION_MAP[user_key]
        print(f"   '{user_key}' isn't one of the options.")
        print("   k = keep both        l = local wins        d = Drive wins        s = skip this one")
        print("   K = keep both for all remaining    L = local wins for all remaining")
        print("   D = Drive wins for all remaining   S = skip all remaining")


def _prompt_selection():
    return input(
        "   k = keep both        l = local wins        d = Drive wins        s = skip this one\n"
        "   K = keep both for all remaining    L = local wins for all remaining\n"
        "   D = Drive wins for all remaining   S = skip all remaining\n"
        "   choice: "
    ).strip()