import copy
from pathlib import Path

from googleapiclient.errors import HttpError

from .. import oauth_client, settings, gdrive_api


def run(cli_args):
    current_dir = Path.cwd()

    if (current_dir / settings.CONFIG_FILENAME).exists():
        raise SystemExit("Already initialized. Edit .googledrive.json to change settings.")

    parent_sync_root = settings.find_config_root(current_dir.parent)
    if parent_sync_root is not None:
        raise SystemExit(f"This folder is inside '{parent_sync_root}', which is already synced.")

    api_client = oauth_client.get_service()
    try:
        matched_dirs = gdrive_api.find_folder_by_name(api_client, current_dir.name)

        if len(matched_dirs) > 1:
            print(f"Multiple Drive folders are named '{current_dir.name}':")
            for dir_item in matched_dirs:
                print(f"  {dir_item['name']}  (id: {dir_item['id']})")
            raise SystemExit(
                "drivesync can't tell them apart yet. Rename the extras in Drive, then re-run init."
            )

        elif len(matched_dirs) == 1:
            remote_dir_id = matched_dirs[0]["id"]
            confirm = input(
                f"Found Drive folder '{current_dir.name}'. Link this local folder to it? [y/N] "
            )
            if confirm.strip().lower() != "y":
                raise SystemExit("Cancelled. Nothing was created or linked.")

        else:
            confirm = input(
                f"No Drive folder named '{current_dir.name}' found. Create it in My Drive? [y/N] "
            )
            if confirm.strip().lower() != "y":
                raise SystemExit("Cancelled. Nothing was created or linked.")
            remote_dir_id = gdrive_api.create_folder(api_client, current_dir.name)
            print(f"Created Drive folder '{current_dir.name}'.")

        initial_cfg = copy.deepcopy(settings.DEFAULT_SETTINGS)
        initial_cfg["drive_folder_id"] = remote_dir_id
        initial_cfg["drive_folder_name"] = current_dir.name
        settings.save_config(current_dir, initial_cfg)
        settings.register_folder(current_dir)

        print(f"Linked '{current_dir}'  <->  Drive folder '{current_dir.name}'.")
        print("Settings saved in .googledrive.json — edit schedules/ignores there.")
        print("Next: run `drivesync status` to see what a first sync would do.")

    except HttpError as api_err:
        raise SystemExit(f"Google Drive API error: {api_err.reason}")
    except OSError:
        raise SystemExit("Network error — are you connected to the internet?")