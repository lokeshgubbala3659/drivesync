import socket
import ssl
from datetime import datetime, timedelta, timezone

PROBE_HOST = "www.googleapis.com"
PROBE_TIMEOUT_SEC = 2.0


def is_online():
    """A quick TLS handshake — cheaper and more honest than a full API call."""
    try:
        tls_ctx = ssl.create_default_context()
        with socket.create_connection((PROBE_HOST, 443), timeout=PROBE_TIMEOUT_SEC) as tcp_sock:
            with tls_ctx.wrap_socket(tcp_sock, server_hostname=PROBE_HOST):
                return True
    except OSError:
        return False


def is_overdue(last_run_iso, interval_mins):
    """No recorded success means overdue — that's how a fresh or failed folder retries."""
    if not last_run_iso:
        return True
    try:
        last_run = datetime.fromisoformat(last_run_iso)
    except ValueError:
        return True
    return datetime.now(timezone.utc) - last_run >= timedelta(minutes=interval_mins)