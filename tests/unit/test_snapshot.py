"""The snapshot: loading it, filling it in, and never writing half of it."""

import json
import os

import pytest

from drivesync import snapshot
from drivesync.snapshot import (
    INITIAL_SNAPSHOT,
    SNAPSHOT_DIR_NAME,
    SNAPSHOT_FILE_NAME,
    load_snapshot,
    save_snapshot,
    snapshot_path,
)


def write_state(folder, body):
    path = snapshot_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


# --- loading -----------------------------------------------------------------

def test_a_missing_state_file_loads_the_empty_skeleton(tmp_path):
    assert load_snapshot(tmp_path) == INITIAL_SNAPSHOT


def test_the_empty_skeleton_is_a_copy_not_the_shared_constant(tmp_path):
    """Callers mutate the state they are handed; the module constant must not
    pick those mutations up and leak them into the next folder."""
    loaded = load_snapshot(tmp_path)
    loaded["files"]["a.txt"] = {"md5": "x"}
    assert INITIAL_SNAPSHOT["files"] == {}
    assert load_snapshot(tmp_path)["files"] == {}


def test_a_saved_state_round_trips(tmp_path):
    saved = {**INITIAL_SNAPSHOT, "files": {"a.txt": {"size": 1, "mtime": 2.0, "md5": "x"}}}
    save_snapshot(tmp_path, saved)
    assert load_snapshot(tmp_path) == saved


def test_missing_keys_are_filled_in_from_the_skeleton(tmp_path):
    """An older state.json, or a hand-edited one, must not KeyError everything."""
    write_state(tmp_path, json.dumps({"files": {"a.txt": {"md5": "x"}}}))
    loaded = load_snapshot(tmp_path)
    assert loaded["folders"] == {}
    assert loaded["last_pull_ok"] is None
    assert loaded["last_push_ok"] is None
    assert loaded["changes_page_token"] is None
    assert loaded["files"] == {"a.txt": {"md5": "x"}}


def test_stored_values_win_over_the_skeleton(tmp_path):
    write_state(tmp_path, json.dumps({"last_push_ok": "2026-08-12T00:00:00+00:00"}))
    assert load_snapshot(tmp_path)["last_push_ok"] == "2026-08-12T00:00:00+00:00"


def test_corrupt_json_exits_with_the_recovery_instructions(tmp_path):
    """Refuses to guess. Deleting .drivesync/ is safe because the next sync is a
    first sync, which re-links both sides without deleting anything."""
    write_state(tmp_path, "{half a fi")
    with pytest.raises(SystemExit) as stop:
        load_snapshot(tmp_path)
    message = str(stop.value)
    assert "is corrupt" in message
    assert SNAPSHOT_DIR_NAME in message
    assert "drivesync sync" in message


# --- saving ------------------------------------------------------------------

def test_save_creates_the_state_directory(tmp_path):
    save_snapshot(tmp_path, INITIAL_SNAPSHOT)
    assert (tmp_path / SNAPSHOT_DIR_NAME / SNAPSHOT_FILE_NAME).exists()


def test_save_writes_a_temp_file_and_renames_it(tmp_path, monkeypatch):
    """Atomicity: the reader either sees the old snapshot or the new one."""
    seen = {}
    real_replace = os.replace

    def spy(source, destination):
        seen["source"] = str(source)
        seen["destination"] = str(destination)
        return real_replace(source, destination)

    monkeypatch.setattr(snapshot.os, "replace", spy)
    save_snapshot(tmp_path, INITIAL_SNAPSHOT)

    assert seen["source"].endswith(SNAPSHOT_FILE_NAME + ".tmp")
    assert seen["destination"].endswith(SNAPSHOT_FILE_NAME)


def test_a_failed_rename_leaves_the_previous_snapshot_intact(tmp_path, monkeypatch):
    """The point of the temp file: a crash mid-save must not corrupt what was
    already there. The old state is still readable afterwards."""
    good = {**INITIAL_SNAPSHOT, "files": {"kept.txt": {"md5": "original"}}}
    save_snapshot(tmp_path, good)

    def replace_that_fails(source, destination):
        raise OSError(13, "Permission denied")

    monkeypatch.setattr(snapshot.os, "replace", replace_that_fails)
    with pytest.raises(OSError):
        save_snapshot(tmp_path, {**INITIAL_SNAPSHOT, "files": {"new.txt": {"md5": "later"}}})

    assert load_snapshot(tmp_path)["files"] == {"kept.txt": {"md5": "original"}}


def test_saving_twice_overwrites_rather_than_appending(tmp_path):
    save_snapshot(tmp_path, {**INITIAL_SNAPSHOT, "files": {"a.txt": {"md5": "1"}}})
    save_snapshot(tmp_path, {**INITIAL_SNAPSHOT, "files": {"b.txt": {"md5": "2"}}})
    assert set(load_snapshot(tmp_path)["files"]) == {"b.txt"}


def test_the_temp_file_does_not_survive_a_successful_save(tmp_path):
    save_snapshot(tmp_path, INITIAL_SNAPSHOT)
    assert not (tmp_path / SNAPSHOT_DIR_NAME / (SNAPSHOT_FILE_NAME + ".tmp")).exists()