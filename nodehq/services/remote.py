"""SSH targets for tailnet peers, and readings collected from them over SSH."""

from __future__ import annotations

import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from typing import Any

from nodehq.devices import local_devices
from nodehq.services.telemetry import parse_top_cpu, parse_vm_stat

REFRESH_SECONDS = 30
STALE_SECONDS = 120
MAX_REPLY_BYTES = 64 * 1024
USER = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}")

# Read-only and unprivileged. Each section starts with an @name line.
SCRIPT = """
export LC_ALL=C
echo @os; uname -s
if [ "$(uname -s)" = Darwin ]; then
  echo @cpu; top -l 2 -n 0 -s 1 | grep '^CPU usage' | tail -n 1
  echo @total; sysctl -n hw.memsize
  echo @vm; vm_stat
  disk=/System/Volumes/Data
else
  echo @cpu; head -n 1 /proc/stat 2>/dev/null; sleep 1; head -n 1 /proc/stat 2>/dev/null
  echo @mem; grep -E '^(MemTotal|MemAvailable):' /proc/meminfo
  disk=/
fi
echo @disk; df -Pk "$disk" | tail -n 1
"""


def ssh_target(device: dict[str, Any], tailnet: str) -> dict[str, Any] | None:
    """The configured login for a peer.

    Keys in devices.local.json "ssh" are MagicDNS names. A short name only matches
    this tailnet, so a device shared in from elsewhere cannot claim a login.
    """
    configured = local_devices().get("ssh")
    host = str(device.get("hostname") or "").lower()
    if not isinstance(configured, dict) or device.get("is_self") or not HOST.fullmatch(host):
        return None
    for key, entry in configured.items():
        name = str(key).strip().lower().rstrip(".")
        if host not in {name, f"{name}.{tailnet.lower()}"} or "." not in host:
            continue
        if not isinstance(entry, dict):
            return None
        user, port = entry.get("user"), entry.get("port", 22)
        if not isinstance(user, str) or not USER.fullmatch(user):
            return None
        if type(port) is not int or not 1 <= port <= 65535:
            return None
        return {"host": host, "user": user, "port": port}
    return None


def ssh_argv(target: dict[str, Any], *options: str) -> list[str]:
    return ["ssh", *options, "-p", str(target["port"]), "-l", target["user"], "--", target["host"]]


def _cpu_from_proc(lines: list[str]) -> float | None:
    samples = [[int(n) for n in line.split()[1:9]] for line in lines if line.startswith("cpu ")]
    if len(samples) != 2:
        return None
    total = sum(samples[1]) - sum(samples[0])
    idle = sum(samples[1][3:5]) - sum(samples[0][3:5])
    return round(100 * (1 - idle / total), 1) if total > 0 else None


def parse_readings(text: str) -> dict[str, Any]:
    sections: dict[str, list[str]] = {}
    current: list[str] = []
    for line in text.splitlines():
        if line.startswith("@"):
            current = sections.setdefault(line[1:].strip(), [])
        else:
            current.append(line)
    if not sections.get("os"):
        raise ValueError("Unexpected reply")

    cpu_lines = sections.get("cpu", [])
    used = total = None
    if sections["os"][0].strip() == "Darwin":
        cpu = parse_top_cpu("\n".join(cpu_lines))["used_pct"]
        size = "".join(sections.get("total", [])).strip()
        if size.isdigit():
            total = round(int(size) / 1024**3, 1)
            used = parse_vm_stat("\n".join(sections.get("vm", [])))["used_gb"]
    else:
        cpu = _cpu_from_proc(cpu_lines)
        memory = {line.split(":")[0]: int(line.split()[1]) for line in sections.get("mem", []) if ":" in line}
        if {"MemTotal", "MemAvailable"} <= memory.keys():
            total = round(memory["MemTotal"] / 1024**2, 1)
            used = round((memory["MemTotal"] - memory["MemAvailable"]) / 1024**2, 1)
    disk = re.search(r"\s(\d+)%\s", " ".join(sections.get("disk", [])))
    percent = int(disk[1]) if disk else None
    if any(value is not None and not 0 <= value <= 100 for value in (cpu, percent)):
        raise ValueError("Reading out of range")
    if used is not None and total is not None and not 0 <= used <= total < 1024**2:
        raise ValueError("Reading out of range")
    return {"cpu_pct": cpu, "ram_used_gb": used, "ram_total_gb": total, "disk_percent": percent}


def collect(target: dict[str, Any] | None) -> dict[str, Any]:
    """Read this host when target is None, otherwise the peer over SSH.

    BatchMode never prompts and strict checking refuses an unknown or changed host key,
    so the person accepts a fingerprint once in a terminal session.
    """
    argv = ["sh", "-s"] if target is None else [
        *ssh_argv(target, "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                  "-o", "ConnectTimeout=5", "-o", "ClearAllForwardings=yes"), "sh -s"]
    process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    deadline = threading.Timer(20, process.kill)
    deadline.start()
    try:
        with suppress(BrokenPipeError):
            process.stdin.write(SCRIPT.encode())
            process.stdin.close()
        reply = process.stdout.read(MAX_REPLY_BYTES + 1)
        if len(reply) > MAX_REPLY_BYTES:
            raise ValueError("Reply too large")
        if process.wait():
            raise ValueError("SSH failed")
    finally:
        deadline.cancel()
        process.kill()
        process.wait()
        process.stdout.close()
    return parse_readings(reply.decode("utf-8", errors="replace"))


class RemoteReadings:
    """Serves cached readings and refreshes stale ones in the background."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, dict[str, Any] | None]] = {}
        self._pending: set[str] = set()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="readings")

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _refresh(self, key: str, target: dict[str, Any] | None) -> None:
        reading = None
        try:
            reading = collect(target)
        except (OSError, ValueError, IndexError, ArithmeticError):
            pass
        finally:
            with self._lock:
                self._cache[key] = (time.monotonic(), reading)
                self._pending.discard(key)

    def decorate(self, fleet: dict[str, Any], *, terminal: bool) -> dict[str, Any]:
        for device in fleet["devices"]:
            target = ssh_target(device, fleet["tailnet"])
            if target is None and not device.get("is_self"):
                continue
            device["ssh"] = target is not None and terminal
            if device["status"] != "online":
                continue
            # The login is part of the key, so an edited configuration is read afresh.
            key = "self" if target is None else "{user}@{host}:{port}".format(**target)
            now = time.monotonic()
            with self._lock:
                read_at, reading = self._cache.get(key, (None, None))
                due = key not in self._pending and (read_at is None or now - read_at > REFRESH_SECONDS)
                if due:
                    self._pending.add(key)
            if due:
                self._pool.submit(self._refresh, key, target)
            if read_at is None or now - read_at > STALE_SECONDS:
                continue
            device["readings"] = "ok" if reading else "failed"
            if reading:
                device.update(reading)
                if reading["cpu_pct"] is not None:
                    device["footer"] += f" · CPU {round(reading['cpu_pct'])}%"
        return fleet
