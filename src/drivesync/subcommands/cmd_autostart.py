from .. import startup_service, logger


def run(cli_args):
    if cli_args.remove:
        startup_service.uninstall()
        print("Background Sync Disabled")
        return
    if cli_args.status:
        print(startup_service.status())
        return
    runs_on_battery = startup_service.install()
    print(
        f"Background sync enabled - drivesync tick runs every {startup_service.POLL_INTERVAL_MINUTES} minutes"
    )
    if not runs_on_battery:
        print("Note: could not allow syncing on battery power - Windows will only")
        print("      run the background sync while this machine is plugged in.")
    print(f"Log: {logger.MAIN_LOG_FILE}")