from googleapiclient.errors import HttpError

from .. import oauth_client, gdrive_api


def run(cli_args):
    if cli_args.name is None:
        cli_args.name = input("Enter the Drive folder name: ").strip()
        if not cli_args.name:
            raise SystemExit("No folder name given.")

    api_client = oauth_client.get_service()
    try:
        matched_dirs = gdrive_api.find_folder_by_name(api_client, cli_args.name)
        if not matched_dirs:
            print(f"No Drive folder named '{cli_args.name}' found.")
            return
        if len(matched_dirs) > 1:
            print(f"Multiple folders named '{cli_args.name}' found.")
            for dir_item in matched_dirs:
                print(f" {dir_item['name']} (id: {dir_item['id']})")
            return

        entries = gdrive_api.list_children(api_client, matched_dirs[0]["id"])
        if not entries:
            print("(empty folder)")
            return
        sorted_entries = sorted(
            entries,
            key=lambda item: (item["mimeType"] != gdrive_api.DIR_MIME_TYPE, item["name"].lower()),
        )
        print(
            f"Found one folder with the name '{cli_args.name}', following are the contents in Google Drive of that folder: "
        )
        for item in sorted_entries:
            if item["mimeType"] == gdrive_api.DIR_MIME_TYPE:
                print(f"  {item['name']}/")
            else:
                size_in_kb = int(item.get("size", 0)) // 1024
                print(f"  {item['name']}  ({size_in_kb} KB)")
    except HttpError as api_err:
        raise SystemExit(f"Google Drive API error: {api_err.reason}")
    except OSError:
        raise SystemExit("Network error — are you connected to the internet?")