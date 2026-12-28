"""Locate the host CLI and read a running tailnet's status."""

import json
import os
import shutil
import subprocess

MAC_APP_CLI = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"


def tailscale_cli() -> str:
    cli = shutil.which("tailscale")
    if cli:
        return cli
    return MAC_APP_CLI if os.access(MAC_APP_CLI, os.X_OK) else "tailscale"


def read_status() -> dict | None:
    try:
        result = subprocess.run([tailscale_cli(), "status", "--json"], capture_output=True,
                                text=True, timeout=3, check=True)
        status = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if (not isinstance(status, dict) or status.get("BackendState") != "Running"
            or not isinstance(status.get("Self"), dict)):
        return None
    return status
