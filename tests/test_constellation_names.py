import json

from nodehq.services.fleet import friendly_peer_name, parse_tailscale_status


def test_generic_defaults_keep_raw_hostnames() -> None:
    assert friendly_peer_name("device-of-shared-to-user", "linux") == "Shared Device"
    assert friendly_peer_name("build-server-2", "linux") == "build-server-2"
    assert friendly_peer_name("office-mini", "linux") == "office-mini"
    assert friendly_peer_name("workshop-desktop", "windows") == "workshop-desktop"


def test_local_aliases_file_and_env(tmp_path, monkeypatch) -> None:
    path = tmp_path / "devices.local.json"
    path.write_text(json.dumps({"aliases": {"build-server-2": "Build Server"}}), encoding="utf-8")
    monkeypatch.setenv("NODEHQ_DEVICES_FILE", str(path))
    assert friendly_peer_name("build-server-2", "linux") == "Build Server"
    monkeypatch.setenv("NODEHQ_ALIASES", '{"office-mini": "Media Mini"}')
    assert friendly_peer_name("office-mini", "linux") == "Media Mini"
    assert friendly_peer_name("build-server-2", "linux") == "Build Server"


def test_live_devices_carry_generic_icons_and_names(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NODEHQ_DEVICES_FILE", str(tmp_path / "missing.json"))
    monkeypatch.delenv("NODEHQ_ALIASES", raising=False)
    sample = {
        "Self": {"ID": "self-1", "HostName": "Studio Mac", "TailscaleIPs": ["100.64.0.11"], "OS": "macOS", "Online": True},
        "Peer": {
            "p1": {"ID": "p1", "HostName": "device-of-shared-to-user", "TailscaleIPs": ["100.64.0.21"], "OS": "linux", "Online": True},
            "p2": {"ID": "p2", "HostName": "office-mini", "TailscaleIPs": ["100.64.0.40"], "OS": "linux", "Online": False},
            "p3": {"ID": "p3", "HostName": "build-server-2", "TailscaleIPs": ["100.64.0.41"], "OS": "linux", "Online": True},
            "p4": {"ID": "p4", "HostName": "workshop-desktop", "TailscaleIPs": ["100.64.0.42"], "OS": "windows", "Online": True},
            "p5": {"ID": "p5", "HostName": "localhost", "TailscaleIPs": ["100.64.0.43"], "OS": "iOS", "Online": True},
        },
    }
    devices = {d["name"]: d for d in parse_tailscale_status(sample)["devices"]}
    assert "Shared Device" in devices and devices["Shared Device"]["image"].endswith("shared-device.svg")
    assert devices["office-mini"]["image"].endswith("mini-pc.png")
    assert devices["build-server-2"]["image"].endswith("mini-pc.png")
    assert devices["workshop-desktop"]["image"].endswith("windows-pc.png")
    assert devices["Studio Mac"]["image"].endswith("mac-studio.png")
    assert devices["iPhone"]["image"].endswith("iphone.png")
    assert "device-of-shared-to-user" not in devices


def test_custom_icon_from_local_config(tmp_path, monkeypatch) -> None:
    path = tmp_path / "devices.local.json"
    path.write_text(json.dumps({"icons": {"office-mini": "ai"}}), encoding="utf-8")
    monkeypatch.setenv("NODEHQ_DEVICES_FILE", str(path))
    sample = {
        "Self": {"ID": "self-1", "HostName": "studio-mac", "TailscaleIPs": ["100.64.0.11"], "OS": "macOS", "Online": True},
        "Peer": {"p2": {"ID": "p2", "HostName": "office-mini", "TailscaleIPs": ["100.64.0.40"], "OS": "linux", "Online": True}},
    }
    devices = {d["name"]: d for d in parse_tailscale_status(sample)["devices"]}
    assert devices["office-mini"]["image"].endswith("ai-node.svg")
