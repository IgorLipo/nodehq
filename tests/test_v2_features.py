from __future__ import annotations

import errno
import hashlib
import httpx
import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient


def test_constellation_topology_and_wol_allowlist(client: TestClient) -> None:
    topo = client.get("/api/fleet/topology?demo=1")
    assert topo.status_code == 200
    td = topo.json()
    assert len(td["nodes"]) == 6
    assert any(l["transport"] == "DIRECT" for l in td["links"])
    assert any(l["transport"] == "DERP" for l in td["links"])

    # Allowlisted WoL succeeds in demo dry-run
    wol_ok = client.post("/api/fleet/wol?demo=1", json={"device_id": "windows-pc"})
    assert wol_ok.status_code == 200
    assert wol_ok.json()["packet_bytes"] == 102

    # Unknown device rejected
    wol_bad = client.post("/api/fleet/wol?demo=1", json={"device_id": "unknown-box"})
    assert wol_bad.status_code == 400


def test_model_switcher_allowlist_and_demo_speedtest(client: TestClient) -> None:
    m = client.get("/api/local-ai/models?demo=1")
    assert m.status_code == 200
    assert len(m.json()["models"]) >= 2

    sw = client.post("/api/local-ai/switch?demo=1", json={"model_id": "demo-model-b"})
    assert sw.status_code == 200
    assert sw.json()["active_model"]["id"] == "demo-model-b"

    bad = client.post("/api/local-ai/switch?demo=1", json={"model_id": "../../etc/passwd"})
    assert bad.status_code == 400

    st = client.post("/api/local-ai/speedtest?demo=1")
    assert st.status_code == 200
    sd = st.json()
    assert sd["duration_sec"] == 10
    assert len(sd["samples"]) == 10
    assert sd["peak_tps"] >= sd["avg_tps"]


def test_allowlisted_services_and_blender_monitor(client: TestClient) -> None:
    r = client.get("/api/services?demo=1")
    assert r.status_code == 200
    data = r.json()
    assert data["blender"]["project"] == "Demo Scene"
    assert data["blender"]["frames_total"] == 120

    ok_act = client.post("/api/services/local-ai/action?demo=1", json={"action": "restart"})
    assert ok_act.status_code == 200

    # Blender restart and unknown service both rejected
    assert client.post("/api/services/blender-render/action?demo=1", json={"action": "restart"}).status_code == 400
    assert client.post("/api/services/evil-svc/action?demo=1", json={"action": "restart"}).status_code == 400


def test_nodehq_chunked_upload_sha256_and_hardening(client: TestClient, tmp_root: Path, tmp_path_factory) -> None:
    payload = b"NodeHQ v2 chunked payload test! " * 64
    full_hash = hashlib.sha256(payload).hexdigest()

    # Reject dotfile/secret upload
    assert client.post("/api/files/upload/init", json={"filename": ".env", "total_size": 10}).status_code == 403
    assert client.post("/api/files/upload/init", json={"filename": "secret.pem", "total_size": 10}).status_code == 403

    init = client.post("/api/files/upload/init", json={"filename": "demo-note.txt", "total_size": len(payload), "chunk_size": 512})
    assert init.status_code == 200
    uid = init.json()["upload_id"]
    csize = init.json()["chunk_size"]

    idx = 0
    for off in range(0, len(payload), csize):
        chunk = payload[off : off + csize]
        ch_hash = hashlib.sha256(chunk).hexdigest()
        cr = client.post(f"/api/files/upload/chunk?upload_id={uid}&index={idx}&sha256={ch_hash}", content=chunk)
        assert cr.status_code == 200
        idx += 1

    done = client.post("/api/files/upload/complete", json={"upload_id": uid, "sha256": full_hash})
    assert done.status_code == 200
    assert (tmp_root / done.json()["filename"]).read_bytes() == payload

    # A symlinked staging directory cannot receive uploads.
    outside = tmp_path_factory.mktemp("outside_stage")
    staging_path = tmp_root / ".nodehq_staging"
    if staging_path.exists():
        import shutil
        shutil.rmtree(staging_path)
    os.symlink(outside, staging_path)
    assert client.post("/api/files/upload/init", json={"filename": "ok.txt", "total_size": 5}).status_code == 403


def test_clipboard_sync_and_screen_trackpad_validation(client: TestClient) -> None:
    r_push = client.post("/api/clipboard", json={"text": "tailscale serve status", "source_device": "iPhone"})
    assert r_push.status_code == 200
    r_get = client.get("/api/clipboard")
    assert r_get.status_code == 200
    assert r_get.json()["latest"]["text"] == "tailscale serve status"

    # Size cap (> 100 KB) rejected
    assert client.post("/api/clipboard", json={"text": "x" * 105_000}).status_code == 400

    # Valid trackpad events pass; out-of-enum rejected
    assert client.post("/api/screen/input?demo=1", json={"type": "move", "dx": 14, "dy": -8}).status_code == 200
    assert client.post("/api/screen/input?demo=1", json={"type": "click"}).status_code == 200
    assert client.post("/api/screen/input?demo=1", json={"type": "exec_shell"}).status_code == 400


@pytest.mark.anyio
async def test_upload_rejects_oversized_stream_without_content_length(client: TestClient, tmp_root: Path) -> None:
    init = client.post("/api/files/upload/init", json={"filename": "item.txt", "total_size": 4, "chunk_size": 4})
    init.raise_for_status()
    upload_id = init.json()["upload_id"]

    async def blocks():
        yield b"abc"
        yield b"de"

    transport = httpx.ASGITransport(app=client.app, client=("127.0.0.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url=client.base_url, headers=client.headers) as stream:
        result = await stream.post("/api/files/upload/chunk", params={"upload_id": upload_id, "index": 0},
                                   content=blocks())
    assert "content-length" not in result.request.headers
    assert result.status_code == 413
    assert not list((tmp_root / ".nodehq_staging" / upload_id).glob("*.part"))


def test_full_size_admission_and_quota_exhaustion(client: TestClient) -> None:
    size = 256 * 1024**2
    init = "/api/files/upload/init"
    assert client.post(init, json={"filename": "a.bin", "total_size": size + 1}).status_code == 400
    assert client.post(init, json={"filename": "a.bin", "total_size": size}).status_code == 200
    blocked = client.post(init, json={"filename": "b.bin", "total_size": size})
    assert blocked.status_code == 400
    assert "quota" in blocked.json()["detail"].lower()


@pytest.mark.parametrize("error", [errno.EXDEV, errno.EPERM, errno.ENOTSUP])
def test_publish_fallback_preserves_racing_file(client: TestClient, tmp_root: Path, monkeypatch, error: int) -> None:
    payload = b"new file"
    init = client.post("/api/files/upload/init", json={"filename": "document.txt", "total_size": len(payload)})
    init.raise_for_status()
    uid = init.json()["upload_id"]
    client.post("/api/files/upload/chunk", params={"upload_id": uid, "index": 0}, content=payload).raise_for_status()

    def unavailable(source, destination):
        if Path(destination).name == "document.txt":
            Path(destination).write_bytes(b"concurrent upload")
        raise OSError(error, "Hard links unavailable")

    monkeypatch.setattr(os, "link", unavailable)
    result = client.post("/api/files/upload/complete", json={"upload_id": uid, "sha256": hashlib.sha256(payload).hexdigest()})
    result.raise_for_status()
    assert result.json()["filename"] == "document (2).txt"
    assert (tmp_root / "document.txt").read_bytes() == b"concurrent upload"
    assert (tmp_root / result.json()["filename"]).read_bytes() == payload


def test_upload_manager_checks_names_at_admission_and_publication(tmp_root: Path) -> None:
    import json

    from nodehq.services.v2_services import ChunkedUploadManager, InvalidFilenameError

    uploads = ChunkedUploadManager(tmp_root)
    with pytest.raises(InvalidFilenameError):
        uploads.init_upload("private.env", 0)

    uid = uploads.init_upload("report.txt", 0)
    metadata_file = Path(uploads.staging_dir, uid, "meta.json")
    metadata = json.loads(metadata_file.read_text())
    metadata["filename"] = "private.env"
    metadata_file.write_text(json.dumps(metadata))
    with pytest.raises(InvalidFilenameError):
        uploads.complete(uid, hashlib.sha256(b"").hexdigest())
    assert not (tmp_root / "private.env").exists()
