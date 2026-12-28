from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from nodehq.services.local_ai import friendly_model_name

ROOT = Path(__file__).resolve().parents[1]


def test_live_speedtest_unreachable_is_honest_error(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr("nodehq.services.v2_hub.NodeHQV2Manager._live_speedtest", lambda self: (_ for _ in ()).throw(__import__("nodehq.services.v2_hub", fromlist=["x"]).SpeedtestUnavailableError("llama-server unreachable")))
    r = client.post("/api/local-ai/speedtest?demo=0")
    assert r.status_code == 503
    assert "unreachable" in r.json()["detail"]


def test_demo_speedtest_still_simulated(client: TestClient) -> None:
    r = client.post("/api/local-ai/speedtest?demo=1")
    assert r.status_code == 200
    assert r.json()["mode"] == "demo"
    assert len(r.json()["samples"]) == 10


def test_live_topology_has_no_simulated_links(client: TestClient) -> None:
    topo = client.get("/api/fleet/topology?demo=0").json()
    assert topo["mode"] == "live"
    for link in topo["links"]:
        assert link.get("latency_ms") is None or isinstance(link.get("latency_ms"), (int, float))
    demo = client.get("/api/fleet/topology?demo=1").json()
    assert demo["mode"] == "demo"
    assert len(demo["nodes"]) == 6


def test_live_blender_without_render_dir_is_idle(client: TestClient) -> None:
    b = client.get("/api/services?demo=0").json()["blender"]
    assert b["mode"] == "live"
    assert "Demo Scene" not in b["project"]
    assert b["status"] == "idle"


def test_live_fleet_wol_only_when_allowlisted(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("NODEHQ_DEVICES_FILE", "/nonexistent/devices.local.json")
    fleet = client.get("/api/fleet?demo=0").json()
    for d in fleet["devices"]:
        if d.get("wol_eligible"):
            assert d.get("wol_id")


def test_sha256_model_name_is_friendly() -> None:
    assert friendly_model_name("/blobs/sha256-" + "d" * 64) == "Local model"
    assert not friendly_model_name("/blobs/sha256-" + "a" * 64).startswith("sha256-")


def test_device_menu_is_per_device_in_static_js() -> None:
    js = (ROOT / "nodehq" / "static" / "app.js").read_text(encoding="utf-8")
    assert "openDeviceMenu(btn.dataset.menuDevice)" in js
    assert "openDeviceMenu(card.dataset.deviceId)" in js
    assert "Wake Windows PC (Wake-on-LAN)" not in js
    assert 'preserveAspectRatio="none"' not in (ROOT / "nodehq" / "static" / "index.html").read_text(encoding="utf-8")


def test_optional_service_cards(client):
    assert client.get("/api/meta").json()["blender_configured"] is False
    for demo in (False, True):
        services = client.get("/api/services", params={"demo": demo}).json()["services"]
        ids = {service["id"] for service in services}
        assert ("blender-render" in ids) is demo
        assert ("web-app" in ids) is demo
    assert client.post("/api/services/web-app/action", json={"action": "health"}).status_code == 400
