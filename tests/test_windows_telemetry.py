from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from nodehq.services.windows_telemetry import Providers, collect_telemetry


def test_missing_process_provider_warns_at_most_once() -> None:
    """Regression test: fix duplicate 'top_processes: provider unavailable' warning."""
    providers = Providers(
        hostname=lambda: "Win-Test",
        os_version=lambda: "Windows 11 Pro",
        uptime_seconds=lambda: 3600,
        cpu_percent=lambda: 15.2,
        cpu_count=lambda: 16,
        memory=lambda: (8.0, 32.0),
        disk=lambda: (400.0, 1000.0),
        processes=None,
    )
    snap = collect_telemetry(providers)
    assert snap["status"] == "online"
    assert snap["top_processes"] == []
    dup_count = sum(1 for w in snap["warnings"] if w == "top_processes: provider unavailable")
    assert dup_count == 1, f"Expected exactly 1 warning, got {dup_count}: {snap['warnings']}"


def test_windows_telemetry_status_degraded_and_offline_and_process_errors() -> None:
    def _bad_proc():
        raise PermissionError("AccessDenied")

    degraded = collect_telemetry(
        Providers(
            hostname=lambda: "Win-Heavy",
            os_version=lambda: "Windows 11",
            uptime_seconds=lambda: 100,
            cpu_percent=lambda: 94.5,
            cpu_count=lambda: 16,
            memory=lambda: (16.0, 32.0),
            disk=lambda: (200.0, 1000.0),
            processes=lambda: [
                _bad_proc,
                {"pid": 101, "name": "python.exe", "cpu_percent": 12.0, "memory_mb": 200.0},
                {"pid": 202, "name": "blender.exe", "cpu_percent": 82.0, "memory_mb": 4096.0},
            ],
        )
    )
    assert degraded["status"] == "degraded"
    assert [p["name"] for p in degraded["top_processes"]] == ["blender.exe", "python.exe"]
    assert any("PermissionError" in w for w in degraded["warnings"])

    offline = collect_telemetry(Providers())
    assert offline["status"] == "offline"
    assert sum(1 for w in offline["warnings"] if w == "top_processes: provider unavailable") == 1


def test_windows_telemetry_api_and_fleet_integration(client: TestClient) -> None:
    r = client.get("/api/telemetry/windows?demo=1")
    assert r.status_code == 200
    data = r.json()
    assert data["mode"] == "demo"
    assert data["telemetry_label"] == "Demo"
    assert data["status"] == "online"
    assert len(data["top_processes"]) >= 3

    f = client.get("/api/fleet?demo=1")
    assert f.status_code == 200
    win = next(d for d in f.json()["devices"] if d["id"] == "windows-pc")
    assert win["disk_percent"] == pytest.approx(58.2)
    assert len(win["top_processes"]) == 3
