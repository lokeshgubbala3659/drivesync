"""Install the Google OAuth client file so `drivesync login` can work.

The Google Cloud clicking can't be automated, but the step people actually give up
on can: "save this download into a hidden app folder whose path differs per OS".
`drivesync setup <file>` does that move for them and says whether it worked.
"""

import json
from pathlib import Path

from .. import oauth_client, app_paths

SETUP_GUIDE = f"""drivesync needs a Google OAuth client file before you can log in.
This is a one-time setup, and it stays on your machine.

1. Go to https://console.cloud.google.com and create a project (any name).
2. APIs & Services -> Library -> search "Google Drive API" -> Enable.
3. APIs & Services -> OAuth consent screen -> User type "External"
     -> fill in an app name and your email -> Save -> PUBLISH APP.
     Don't skip publishing: while it is in "Testing", Google expires your
     login every 7 days.
4. APIs & Services -> Credentials -> Create credentials
     -> OAuth client ID -> Application type "Desktop app" -> Create
     -> Download JSON.
5. Run this, with the path to the file you just downloaded:

         drivesync setup ~/Downloads/client_secret_xxxx.json

     Or skip the download and paste the Client ID and Client secret instead:

         drivesync setup --manual

It will be installed at:
     {oauth_client.CLIENT_SECRET_FILE}

Then run: drivesync login
"""


def run(cli_args):
    if cli_args.manual:
        _ensure_not_installed(cli_args)
        _write_client_secret(_collect_manual_credentials())
        return

    if not cli_args.path:
        print(SETUP_GUIDE)
        return

    input_path = Path(cli_args.path).expanduser()
    if not input_path.exists():
        raise SystemExit(f"No such file: {input_path}")

    try:
        parsed_secret = json.loads(input_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as decode_err:
        raise SystemExit(
            f"{input_path} is not valid JSON ({decode_err}).\n"
            "Download the file again from Google Cloud Credentials."
        )
    except OSError as io_err:
        raise SystemExit(f"Could not read {input_path}: {io_err}")

    # Google writes the credentials under "installed" for Desktop apps and "web"
    # for Web applications. Picking the wrong application type is the single most
    # common setup mistake, and the resulting login error is unhelpful - so name it.
    if "web" in parsed_secret and "installed" not in parsed_secret:
        raise SystemExit(
            "This is a Web application client, which cannot sign in from a terminal.\n"
            "In Google Cloud Credentials, create a new OAuth client ID with\n"
            'Application type "Desktop app", then run drivesync setup again.'
        )

    installed_creds = parsed_secret.get("installed")
    if not installed_creds or not installed_creds.get("client_id"):
        raise SystemExit(
            f"{input_path} doesn't look like an OAuth client file "
            "(no installed.client_id).\n"
            "Download it from Google Cloud -> Credentials -> your OAuth client -> "
            "Download JSON."
        )

    _ensure_not_installed(cli_args)
    _write_client_secret(parsed_secret)


def _ensure_not_installed(cli_args):
    if oauth_client.CLIENT_SECRET_FILE.exists() and not cli_args.force:
        raise SystemExit(
            f"{oauth_client.CLIENT_SECRET_FILE} already exists.\n"
            "Re-run with --force to replace it (you will need to log in again)."
        )


def _collect_manual_credentials():
    """Build the same file Google's "Download JSON" gives, from two pasted values.

    Both are shown on the OAuth client's page in Google Cloud Credentials. For a
    Desktop app the secret is not confidential (Google says as much), so it is
    read with input() rather than getpass - a blind paste just confuses people.
    """
    print("Paste the values from Google Cloud -> Credentials -> your Desktop OAuth client.")
    try:
        client_id_val = input("Client ID: ").strip()
        client_secret_val = input("Client secret: ").strip()
    except EOFError:
        raise SystemExit("\nCancelled.")

    # The two fields sit next to each other and are easy to swap; the id always
    # has this suffix and the secret never does.
    if not client_id_val.endswith(".apps.googleusercontent.com"):
        raise SystemExit(
            "That Client ID doesn't look right - it should end in "
            ".apps.googleusercontent.com."
        )
    if not client_secret_val:
        raise SystemExit("The Client secret is required.")

    return {
        "installed": {
            "client_id": client_id_val,
            "client_secret": client_secret_val,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
            "redirect_uris": ["http://localhost"],
        }
    }


def _write_client_secret(secret_payload):
    app_paths.BASE_DATA_DIR.mkdir(parents=True, exist_ok=True)
    oauth_client.CLIENT_SECRET_FILE.write_text(
        json.dumps(secret_payload, indent=2), encoding="utf-8"
    )

    print(f"Installed: {oauth_client.CLIENT_SECRET_FILE}")
    print(f"Client id: {secret_payload['installed']['client_id']}")
    print("\nReady. Run: drivesync login")