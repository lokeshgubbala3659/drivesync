"""Where drivesync keeps its own files, on whichever OS it is running.

One module so the answer is defined once. Previously auth/config/logs each read
os.environ["APPDATA"] at import time, which raises KeyError off Windows - so
`drivesync --version` would traceback on Linux before main() ever ran.

    Windows  C:\\Users\\<you>\\AppData\\Roaming\\drivesync
    macOS    ~/Library/Application Support/drivesync
    Linux    ~/.local/share/drivesync   (or $XDG_DATA_HOME/drivesync)
"""

from pathlib import Path

from platformdirs import user_data_dir

# roaming=True keeps Windows on %APPDATA%. The platformdirs default is
# LOCALAPPDATA, which would silently orphan every existing install's token.json
# and folders.json - the user would appear logged out with no folders registered.
BASE_DATA_DIR = Path(user_data_dir("drivesync", appauthor=False, roaming=True))

OAUTH_TOKEN_FILE = BASE_DATA_DIR / "token.json"
FOLDER_REGISTRY_FILE = BASE_DATA_DIR / "folders.json"

# Deliberately not platformdirs' user_log_dir: on Windows that resolves to
# LOCALAPPDATA\drivesync\Logs, moving logs away from where they already are.
LOGS_FOLDER = BASE_DATA_DIR / "logs"
MAIN_LOG_FILE = LOGS_FOLDER / "drivesync.log"