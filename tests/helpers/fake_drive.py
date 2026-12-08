"""An in-memory stand-in for Google Drive.

Lets the full sync cycle run thousands of times with no network, which is what
makes randomized convergence testing practical. Implements the surface drivesync
actually uses; file contents are held as bytes in a dict.
"""

import hashlib
import itertools
from pathlib import Path, PurePosixPath

from drivesync import gdrive_api

# The extension each native type exports to, and the mimetypes list_tree reports.
# Mirrors gdrive_api.NATIVE_EXPORT_MAP, keyed the way the tests want to say it.
NATIVE_FILE_SPECS = {
    "docs": (
        "application/vnd.google-apps.document",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".docx",
    ),
    "sheets": (
        "application/vnd.google-apps.spreadsheet",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsx",
    ),
    "slides": (
        "application/vnd.google-apps.presentation",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".pptx",
    ),
}


class FakeDrive:
    def __init__(self):
        self.files = {}                  # relpath -> {id, content, modified}
        self.docs = {}                   # relpath (with export extension) -> doc entry
        self.folders = {"": "root"}
        self._id_seq = itertools.count(1)
        self._tick_seq = itertools.count(1)

    # --- helpers used by tests -------------------------------------------
    def _current_timestamp(self):
        return f"2026-08-12T00:00:{next(self._tick_seq):02}.000Z"

    def put(self, rel_posix, raw_bytes, modified=None):
        """Write a file as if someone edited it in the Drive web UI."""
        self.files[rel_posix] = {
            "id": self.files.get(rel_posix, {}).get("id") or f"fake-{next(self._id_seq):06}",
            "content": raw_bytes,
            "modified": modified or self._current_timestamp(),
        }

    def put_doc(self, doc_title, raw_bytes, native_type="docs", modified=None):
        """Create or edit a Google Doc/Sheet/Slides deck.

        `doc_title` is the Drive name with no extension, exactly as a Doc has none.
        The relpath drivesync sees is that name plus the export extension, which
        is how gdrive_api.list_tree presents it.
        """
        _doc_mime, _export_mime, file_ext = NATIVE_FILE_SPECS[native_type]
        rel_posix = doc_title + file_ext
        self.docs[rel_posix] = {
            "id": self.docs.get(rel_posix, {}).get("id") or f"doc-{next(self._id_seq):06}",
            "content": raw_bytes,
            "modified": modified or self._current_timestamp(),
            "native_type": native_type,
        }
        return rel_posix

    def contents(self):
        return {rel_key: meta["content"] for rel_key, meta in self.files.items()}

    # --- the gdrive_api.py surface ---------------------------------------
    def list_tree(self, api_client, root_remote_id):
        remote_files = {
            rel_posix: {
                "id": meta["id"],
                "size": len(meta["content"]),
                "md5": hashlib.md5(meta["content"]).hexdigest(),
                "modified": meta["modified"],
            }
            for rel_posix, meta in self.files.items()
        }
        for rel_posix, meta in self.docs.items():
            doc_mime, export_mime, _file_ext = NATIVE_FILE_SPECS[meta["native_type"]]
            remote_files[rel_posix] = {
                "id": meta["id"],
                "size": 0,
                "md5": None,               # natives have none; never compare on it
                "modified": meta["modified"],
                "is_google_native": True,
                "native_mime": doc_mime,
                "export_mime": export_mime,
                "native_type": meta["native_type"],
            }
        return remote_files, dict(self.folders), 0

    def download_native(self, api_client, remote_id, export_mime, dest_path):
        """Google calls this 'export'. Deliberately not byte-stable: a real Doc
        exports to different bytes every time, which is the whole reason Docs
        compare on modifiedTime instead of md5."""
        rel_posix = self._find_doc_path_by_id(remote_id)
        meta = self.docs[rel_posix]
        Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
        Path(dest_path).write_bytes(
            meta["content"] + f"\n<export {next(self._tick_seq)}>".encode()
        )

    def upload_doc(self, api_client, remote_id, disk_path, doc_mime):
        """A .docx sent back INTO the same Doc: same id, new modifiedTime."""
        rel_posix = self._find_doc_path_by_id(remote_id)
        meta = self.docs[rel_posix]
        meta["content"] = Path(disk_path).read_bytes()
        meta["modified"] = self._current_timestamp()
        return {"id": meta["id"], "modifiedTime": meta["modified"]}

    def upload(self, api_client, disk_path, parent_remote_id, target_name):
        rel_posix = self._resolve_child_relpath(parent_remote_id, target_name)
        self.put(rel_posix, Path(disk_path).read_bytes())
        return self._format_file_response(rel_posix)

    def update(self, api_client, remote_id, disk_path):
        rel_posix = self._find_file_path_by_id(remote_id)
        self.put(rel_posix, Path(disk_path).read_bytes())
        return self._format_file_response(rel_posix)

    def download(self, api_client, remote_id, dest_path):
        rel_posix = self._find_file_path_by_id(remote_id)
        Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
        Path(dest_path).write_bytes(self.files[rel_posix]["content"])

    def trash(self, api_client, remote_id):
        del self.files[self._find_file_path_by_id(remote_id)]

    def create_folder(self, api_client, dir_name, parent_remote_id=None):
        """Drive is told a leaf name and a parent id, never a path - so the fake
        has to rebuild the relpath from the parent, exactly as list_tree would.
        Keying this by the leaf name alone puts `a/b/c.txt` at `b/c.txt`."""
        created_id = f"fake-{next(self._id_seq):06}"
        parent_rel_posix = self._find_folder_path_by_id(parent_remote_id)
        self.folders[
            f"{parent_rel_posix}/{dir_name}" if parent_rel_posix else dir_name
        ] = created_id
        return created_id

    def rename(self, api_client, remote_id, updated_name):
        rel_posix = self._find_file_path_by_id(remote_id)
        meta = self.files.pop(rel_posix)
        parent_dir = str(PurePosixPath(rel_posix).parent)
        meta["modified"] = self._current_timestamp()
        self.files[f"{parent_dir}/{updated_name}" if parent_dir != "." else updated_name] = meta

    # --- internals -------------------------------------------------------
    def _format_file_response(self, rel_posix):
        meta = self.files[rel_posix]
        return {
            "id": meta["id"],
            "modifiedTime": meta["modified"],
            "md5Checksum": hashlib.md5(meta["content"]).hexdigest(),
            "size": len(meta["content"]),
        }

    def _find_file_path_by_id(self, remote_id):
        for rel_posix, meta in self.files.items():
            if meta["id"] == remote_id:
                return rel_posix
        raise KeyError(f"no fake file with id {remote_id}")

    def _find_folder_path_by_id(self, remote_id):
        for folder_rel_posix, existing_id in self.folders.items():
            if existing_id == remote_id:
                return folder_rel_posix
        raise KeyError(f"no fake folder with id {remote_id}")

    def _find_doc_path_by_id(self, remote_id):
        for rel_posix, meta in self.docs.items():
            if meta["id"] == remote_id:
                return rel_posix
        raise KeyError(f"no fake Doc with id {remote_id}")

    def _resolve_child_relpath(self, parent_remote_id, child_name):
        for folder_rel_posix, remote_id in self.folders.items():
            if remote_id == parent_remote_id and folder_rel_posix:
                return f"{folder_rel_posix}/{child_name}"
        return child_name


def install(mock_drive, monkeypatch):
    """Point gdrive_api.* at the fake for the duration of one test."""
    for fn_name in (
        "list_tree", "upload", "update", "download", "trash",
        "create_folder", "rename", "download_native", "upload_doc",
    ):
        monkeypatch.setattr(gdrive_api, fn_name, getattr(mock_drive, fn_name))