from .. import oauth_client


def run(cli_args):
    api_client = oauth_client.get_service()
    account_info = api_client.about().get(fields="user").execute()
    print(f"Logged in as {account_info['user']['emailAddress']}")