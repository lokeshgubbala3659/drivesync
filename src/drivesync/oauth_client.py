from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from .app_paths import BASE_DATA_DIR, OAUTH_TOKEN_FILE

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
CLIENT_SECRET_FILE = BASE_DATA_DIR / "client_secret.json"


def _persist_credentials(oauth_creds):
    BASE_DATA_DIR.mkdir(parents=True, exist_ok=True)
    OAUTH_TOKEN_FILE.write_text(oauth_creds.to_json(), encoding="utf-8")


def get_credentials():
    if not OAUTH_TOKEN_FILE.exists():
        return None
    oauth_creds = Credentials.from_authorized_user_file(str(OAUTH_TOKEN_FILE), DRIVE_SCOPES)
    if oauth_creds.valid:
        return oauth_creds
    if oauth_creds.expired and oauth_creds.refresh_token:
        try:
            oauth_creds.refresh(Request())
        except RefreshError:
            OAUTH_TOKEN_FILE.unlink()
            return None
        _persist_credentials(oauth_creds)
        return oauth_creds
    return None


def login():
    oauth_creds = get_credentials()
    if oauth_creds:
        return oauth_creds
    if not CLIENT_SECRET_FILE.exists():
        raise SystemExit(
            f"No OAuth client file at {CLIENT_SECRET_FILE}.\n"
            "Run `drivesync setup` for instructions, then: drivesync login"
        )
    auth_flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET_FILE), DRIVE_SCOPES)
    oauth_creds = auth_flow.run_local_server(port=0)
    _persist_credentials(oauth_creds)
    return oauth_creds


def logout():
    if OAUTH_TOKEN_FILE.exists():
        OAUTH_TOKEN_FILE.unlink()
        return True
    return False


def get_service():
    """Build a Drive client, or exit with a hint if not logged in."""
    from googleapiclient.discovery import build

    credentials = get_credentials()
    if credentials is None:
        raise SystemExit("Not logged in. Run: drivesync login")
    return build("drive", "v3", credentials=credentials)