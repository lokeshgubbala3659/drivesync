from . import cmd_pull, cmd_push


def run(cli_args):
    print("---pull---")
    cmd_pull.run(cli_args)
    # Whatever the user confirmed in the pull half applies to the push half too.
    cli_args.yes = True
    print("\n--push---")
    cmd_push.run(cli_args)