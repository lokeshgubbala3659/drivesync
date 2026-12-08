from .. import oauth_client


def run(cli_args):
    if oauth_client.logout():
        print("Logged out.")
    else:
        print("Not logged in.")