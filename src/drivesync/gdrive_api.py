from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
import os

DIR_MIME_TYPE = "application/vnd.google-apps.folder"
MAX_API_RETRIES = 5
NATIVE_EXPORT_MAP = {
    "application/vnd.google-apps.document": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".docx",
    ),
    "application/vnd.google-apps.spreadsheet": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsx",
    ),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".pptx",
    ),
}

# Each native type gets its own mode: .xlsx cannot carry cross-sheet formulas,
# charts or filter views, so Sheets are far riskier to round-trip than Docs.
NATIVE_CATEGORY_MAP = {
    "application/vnd.google-apps.document": "docs",
    "application/vnd.google-apps.spreadsheet": "sheets",
    "application/vnd.google-apps.presentation": "slides",
}


def find_folder_by_name(api_client, dir_name):
    sanitized_name = dir_name.replace("'", "\\'")
    api_resp = api_client.files().list(
        q=f"name = '{sanitized_name}' and mimeType = '{DIR_MIME_TYPE}' and trashed = false",
        fields="files(id,name,parents)",
    ).execute(num_retries=MAX_API_RETRIES)
    return api_resp["files"]


def list_children(api_client, parent_remote_id):
    child_items = []
    next_token = None
    while True:
        api_resp = api_client.files().list(
            q=f"'{parent_remote_id}' in parents and trashed = false",
            fields="nextPageToken, files(id, name, mimeType, size, md5Checksum, modifiedTime)",
            pageSize=1000,
            pageToken=next_token,
        ).execute(num_retries=MAX_API_RETRIES)
        child_items.extend(api_resp["files"])
        next_token = api_resp.get("nextPageToken")
        if next_token is None:
            return child_items


def create_folder(api_client, dir_name, parent_remote_id=None):
    """Create a Drive folder (in My Drive root unless parent_remote_id given); return its id."""
    dir_payload = {"name": dir_name, "mimeType": DIR_MIME_TYPE}
    if parent_remote_id is not None:
        dir_payload["parents"] = [parent_remote_id]
    created_dir = api_client.files().create(
        body=dir_payload, fields="id"
    ).execute(num_retries=MAX_API_RETRIES)
    return created_dir["id"]


def list_tree(api_client, root_remote_id):
    """Walk a Drive folder recursively"""
    remote_files = {}
    remote_dirs = {}
    ignored_native_count = 0

    dir_queue = [(root_remote_id, "")]

    while dir_queue:
        active_remote_id, active_rel_posix = dir_queue.pop()

        for entry in list_children(api_client, active_remote_id):
            entry_rel_posix = (
                f"{active_rel_posix}/{entry['name']}" if active_rel_posix else entry["name"]
            )

            if entry["mimeType"] == DIR_MIME_TYPE:
                remote_dirs[entry_rel_posix] = entry["id"]
                dir_queue.append((entry["id"], entry_rel_posix))
                continue

            export_spec = NATIVE_EXPORT_MAP.get(entry["mimeType"])
            if export_spec:
                target_mime, file_ext = export_spec
                exported_rel_posix = entry_rel_posix + file_ext
                remote_files[exported_rel_posix] = {
                    "id": entry["id"],
                    "size": 0,
                    "md5": None,  # natives have none; never compare on it
                    "modified": entry.get("modifiedTime"),
                    "is_google_native": True,
                    "native_mime": entry["mimeType"],
                    "export_mime": target_mime,
                    "native_type": NATIVE_CATEGORY_MAP[entry["mimeType"]],
                }
                continue

            if entry["mimeType"].startswith("application/vnd.google-apps"):
                ignored_native_count += 1
                continue

            remote_files[entry_rel_posix] = {
                "id": entry["id"],
                "size": int(entry.get("size", 0)),
                "md5": entry.get("md5Checksum"),
                "modified": entry.get("modifiedTime"),
            }

    return remote_files, remote_dirs, ignored_native_count


def upload(api_client, disk_path, parent_remote_id, target_name):
    upload_media = MediaFileUpload(str(disk_path), resumable=True)
    return api_client.files().create(
        body={"name": target_name, "parents": [parent_remote_id]},
        media_body=upload_media,
        fields="id, md5Checksum, modifiedTime, size",
    ).execute(num_retries=MAX_API_RETRIES)


def update(api_client, remote_id, disk_path):
    upload_media = MediaFileUpload(str(disk_path), resumable=True)
    return api_client.files().update(
        fileId=remote_id,
        media_body=upload_media,
        fields="id, md5Checksum, modifiedTime, size",
    ).execute(num_retries=MAX_API_RETRIES)


def trash(api_client, remote_id):
    api_client.files().update(
        fileId=remote_id, body={"trashed": True}
    ).execute(num_retries=MAX_API_RETRIES)


def download(api_client, remote_id, dest_path):
    staging_path = dest_path.with_name(dest_path.name + ".part")
    media_req = api_client.files().get_media(fileId=remote_id)
    with open(staging_path, "wb") as out_stream:
        chunk_downloader = MediaIoBaseDownload(out_stream, media_req)
        is_complete = False
        while not is_complete:
            _progress, is_complete = chunk_downloader.next_chunk(num_retries=MAX_API_RETRIES)
    os.replace(staging_path, dest_path)


def rename(api_client, remote_id, updated_name):
    return api_client.files().update(
        fileId=remote_id, body={"name": updated_name}, fields="id, modifiedTime"
    ).execute(num_retries=MAX_API_RETRIES)


def download_native(api_client, remote_id, target_mime, dest_path):
    """Google's own API calls this 'export'; to the user it is just a download."""
    staging_path = dest_path.with_name(dest_path.name + ".part")
    export_req = api_client.files().export_media(fileId=remote_id, mimeType=target_mime)
    with open(staging_path, "wb") as out_stream:
        chunk_downloader = MediaIoBaseDownload(out_stream, export_req)
        is_complete = False
        while not is_complete:
            _progress, is_complete = chunk_downloader.next_chunk(num_retries=MAX_API_RETRIES)
    os.replace(staging_path, dest_path)


def upload_doc(api_client, remote_id, disk_path, doc_mime):
    """Send a .docx back INTO the same Doc: same id, same share links, same history.
    Updating by id is what makes this safe - it can never create a second file."""
    upload_media = MediaFileUpload(str(disk_path), resumable=True)
    return api_client.files().update(
        fileId=remote_id,
        media_body=upload_media,
        body={"mimeType": doc_mime},
        fields="id, modifiedTime",
    ).execute(num_retries=MAX_API_RETRIES)