"""Fixtures shared across the suite.

The layout mirrors what each layer needs from the outside world:

    unit/         nothing - pure functions, dicts in and out
    integration/  a FakeDrive standing in for the Drive API
    cli/          nothing but argparse
    platform/     a fake subprocess.run
    property/     randomized runs over the same FakeDrive
"""

import json

import pytest

from drivesync import settings, snapshot

from .helpers.fake_drive import FakeDrive, install

# drivesync ignores its own files in real use, and the tests must do the same -
# otherwise the harness syncs state.json into the fake Drive and nothing settles.
IGNORE_PATTERNS = [".drivesync/", ".googledrive.json"]


@pytest.fixture
def fake_drive(monkeypatch):
    """An in-memory Drive, with gdrive_api.* pointed at it for the whole test."""
    mock_drive = FakeDrive()
    install(mock_drive, monkeypatch)
    return mock_drive


@pytest.fixture
def synced_folder(tmp_path):
    """A folder that has been through `drivesync init`: config written, no state.

    Returns the path. Tests that need a snapshot call snapshot.save_snapshot themselves,
    because "never synced" and "synced once" are genuinely different situations.
    """
    (tmp_path / settings.CONFIG_FILENAME).write_text(
        json.dumps({
            "drive_folder_id": "root",
            "drive_folder_name": "test-folder",
            "ignore": IGNORE_PATTERNS,
        }),
        encoding="utf-8",
    )
    return tmp_path


@pytest.fixture
def empty_state():
    """A fresh snapshot dict, the shape task_runner and the subcommands expect."""
    return {**snapshot.INITIAL_SNAPSHOT, "files": {}, "folders": {}}