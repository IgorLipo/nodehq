"""SSH targets come from local configuration, and readings never block or invent values."""

from dataclasses import replace
import json
import subprocess
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from nodehq.main import create_app
from nodehq.services import remote

TAILNET = "example.ts.net"
MAC = """@os
Darwin
@cpu
CPU usage: 10.0% user, 5.5% sys, 84.5% idle
@total
17179869184
@vm
Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages active:                               262144.
Pages wired down:                           131072.
Pages occupied by compressor:                    0.
@disk
/dev/disk3s5 971350180 700000000 200000000    78%    /System/Volumes/Data
"""
LINUX = """@os
Linux
@cpu
cpu  100 0 100 800 0 0 0 0 0 0
cpu  150 0 150 900 0 0 0 0 0 0
@mem
MemTotal:       16777216 kB
MemAvailable:   12582912 kB
@disk
/dev/sda1 100 40 60 40% /
"""


@pytest.fixture()
def devices_file(tmp_path, monkeypatch):
    path = tmp_path / "devices.local.json"
    monkeypatch.setenv("NODEHQ_DEVICES_FILE", str(path))

    def write(ssh):
        path.write_text(json.dumps({"ssh": ssh}), encoding="utf-8")
    write({"build-node": {"user": "demo"}})
    return write


def peer(host="build-node." + TAILNET, **extra):
    return {"id": "n1", "hostname": host, "status": "online", "is_self": False, "footer": "ip", **extra}


def test_target_matches_only_configured_hosts_in_this_tailnet(devices_file):
    assert remote.ssh_target(peer(), TAILNET) == {"host": "build-node." + TAILNET, "user": "demo", "port": 22}
    assert remote.ssh_target(peer("build-node.other.ts.net"), TAILNET) is None
    assert remote.ssh_target(peer("another." + TAILNET), TAILNET) is None
    assert remote.ssh_target(peer(is_self=True), TAILNET) is None


@pytest.mark.parametrize("entry", [
    {"user": "-oProxyCommand=x"}, {"user": "a b"}, {}, "demo", {"user": "demo", "port": 0}, {"user": "demo", "port": "22"},
])
def test_unsafe_logins_are_ignored(devices_file, entry):
    devices_file({"build-node": entry})
    assert remote.ssh_target(peer(), TAILNET) is None


def test_parses_mac_and_linux():
    assert remote.parse_readings(MAC) == {
        "cpu_pct": 15.5, "ram_used_gb": 6.0, "ram_total_gb": 16.0, "disk_percent": 78}
    assert remote.parse_readings(LINUX) == {
        "cpu_pct": 50.0, "ram_used_gb": 4.0, "ram_total_gb": 16.0, "disk_percent": 40}
    assert remote.parse_readings("@os\nLinux\n@cpu\n@mem\n@disk\n")["cpu_pct"] is None
    with pytest.raises(ValueError):
        remote.parse_readings("Welcome!")


def test_collect_never_accepts_a_host_key_or_prompts(monkeypatch):
    calls = []
    monkeypatch.setattr(remote.subprocess, "run",
                        lambda argv, **kw: calls.append(argv) or SimpleNamespace(stdout=LINUX))
    remote.collect({"host": "h.ts.net", "user": "demo", "port": 2222})
    argv = calls[0]
    assert {"BatchMode=yes", "StrictHostKeyChecking=yes"} <= set(argv)
    assert argv[-7:] == ["-p", "2222", "-l", "demo", "--", "h.ts.net", "sh -s"]


@pytest.mark.parametrize("result", ["ok", "failed"])
def test_readings_are_cached_and_failures_are_visible(devices_file, monkeypatch, result):
    calls = []

    def collect(target):
        calls.append(target)
        if result == "failed":
            raise subprocess.CalledProcessError(255, "ssh")
        return remote.parse_readings(LINUX)
    monkeypatch.setattr(remote, "collect", collect)
    readings = remote.RemoteReadings()
    readings._pool.submit = lambda work, *args: work(*args)

    def fleet():
        return {"tailnet": TAILNET, "devices": [peer()]}
    readings.decorate(fleet(), terminal=True)
    device = readings.decorate(fleet(), terminal=True)["devices"][0]
    assert len(calls) == 1
    assert device["ssh"] is True and device["readings"] == result
    assert device.get("cpu_pct") == (50.0 if result == "ok" else None)


def test_ssh_session_route_uses_the_server_side_target(settings, devices_file, monkeypatch):
    fleet = {"tailnet": TAILNET, "devices": [peer(), peer("other." + TAILNET, id="n2")]}
    monkeypatch.setattr("nodehq.main.get_fleet_status", lambda **kw: fleet)
    app = create_app(replace(settings, terminal_mode="tmux", tailscale_allowed_users=("me@example.com",)))
    calls = []
    monkeypatch.setattr("nodehq.services.terminal.subprocess.run",
                        lambda argv, **kw: calls.append(argv[1:]) or SimpleNamespace(returncode=0, stdout=""))
    client = TestClient(app, base_url="http://localhost", headers={"X-API-Token": settings.api_token})
    reply = client.post("/api/terminal/sessions", json={"device_id": "n1", "host": "evil"})
    assert reply.json()["session"]["name"] == "ssh-build-node"
    created = next(c for c in calls if c[0] == "new-session")
    assert created[4:11] == ["ssh", "-p", "22", "-l", "demo", "--", "build-node." + TAILNET]
    assert client.post("/api/terminal/sessions", json={"device_id": "n2"}).status_code == 400


def test_sandbox_mode_refuses_ssh(client, devices_file, monkeypatch):
    monkeypatch.setattr("nodehq.main.get_fleet_status", lambda **kw: {"tailnet": TAILNET, "devices": [peer()]})
    assert client.post("/api/terminal/sessions", json={"device_id": "n1"}).status_code == 400
