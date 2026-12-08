from .. import oauth_client


def run(cli_args):
    was_logged_in = oauth_client.get_credentials() is not None
    oauth_client.login()
    if was_logged_in:
        print("Already logged in.")
    else:
        print(f"Logged in. Token saved to {oauth_client.OAUTH_TOKEN_FILE}")