import pytest

from drivesync import oauth_client


def test_login_without_client_file_points_to_setup(tmp_path, monkeypatch):
    # A fresh machine has neither a token nor the OAuth client file. That should be
    # a hint to run setup, not a FileNotFoundError traceback from google-auth.
    monkeypatch.setattr(oauth_client, "OAUTH_TOKEN_FILE", tmp_path / "token.json")
    monkeypatch.setattr(oauth_client, "CLIENT_SECRET_FILE", tmp_path / "client_secret.json")

    with pytest.raises(SystemExit) as exit_info:
        oauth_client.login()

    assert "drivesync setup" in str(exit_info.value)