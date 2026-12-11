"""Install and exercise the real LiteRT SFX engine on the Windows CI runner."""

import io
import os
import platform
import tempfile
import time
import wave
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.sfx import CPU_MODEL


def wait_for(read, running, expected, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = read()
        if status["state"] == expected:
            return status
        if status["state"] not in running:
            raise RuntimeError(f"SFX operation failed: {status}")
        time.sleep(2)
    raise TimeoutError(f"SFX operation timed out. Last state: {status}")


def verify(client):
    prefix = "/api/v1/sfx"
    token = client.get("/api/status").json()["token"]
    headers = {"x-studio-token": token}

    def model():
        return next(item for item in client.get(f"{prefix}/models").json() if item["id"] == CPU_MODEL)

    def start(route, body=None):
        response = client.post(f"{prefix}/{route}", headers=headers, json=body)
        response.raise_for_status()
        return response.json()

    assert model()["supported"] and not model()["engine_installed"]
    route = f"models/{CPU_MODEL}"
    print("Installing LiteRT CPU on Windows", flush=True)
    # Lifespan also runs an initial local validation before provisioning.
    wait_for(lambda: model()["job"], {"idle", "validate"}, "done", 30)
    start(f"{route}/runtime")
    wait_for(lambda: model()["job"], {"runtime", "install"}, "done", 1200)
    assert model()["engine_installed"] and not model()["ready"]

    print("Installing pinned Stable Audio 3 Small SFX weights", flush=True)
    start(f"{route}/install", {"license_accepted": True})
    wait_for(lambda: model()["job"], {"install"}, "done", 1200)
    assert model()["ready"]

    print("Generating a three-second sound effect", flush=True)
    key = start("jobs", {"model_id": CPU_MODEL, "duration": 3, "seed": 42,
                         "prompt": "Steady rain hitting a rain-soaked window, close and continuous."})["id"]
    wait_for(lambda: client.get(f"{prefix}/jobs/{key}").json(), {"running"}, "completed", 310)
    response = client.get(f"{prefix}/outputs/{key}/audio")
    response.raise_for_status()
    with wave.open(io.BytesIO(response.content)) as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getnframes()) == (2, 44100, 132300)
        assert any(wav.readframes(wav.getnframes()))
    assert client.get("/api/status").json()["sfx"]["latest_output"]["id"] == key
    assert client.get(f"{prefix}/outputs").json()[0]["id"] == key
    print("Verified installation, real WAV generation, studio output and history.", flush=True)


if __name__ == "__main__":
    if platform.system() != "Windows" or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise SystemExit("Run this SFX smoke test on Windows x64.")
    with tempfile.TemporaryDirectory(prefix="vajin-windows-sfx-") as data:
        with patch.dict(os.environ, {"PVS_DATA_DIR": data}):
            with TestClient(create_app(), base_url="http://127.0.0.1:8000") as client:
                verify(client)
