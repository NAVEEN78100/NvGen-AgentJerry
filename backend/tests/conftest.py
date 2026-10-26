import os
import shutil
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="agentjerry-test-")
os.environ["AGENTJERRY_DATA_DIR"] = _tmp
os.environ["AGENTJERRY_SCHEDULER"] = "0"
os.environ["AGENTJERRY_SYNC_EXECUTION"] = "1"
os.environ["AGENTJERRY_STEP_PACING_MS"] = "0"
os.environ["AGENTJERRY_RATE_LIMIT_PER_MIN"] = "0"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""  # tests never call a real AI service
os.environ["AGENTJERRY_IGNORE_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def client():
    from app.main import app
    with TestClient(app) as c:
        yield c
    shutil.rmtree(_tmp, ignore_errors=True)


@pytest.fixture(scope="session")
def auth(client):
    r = client.post("/api/auth/login", json={"email": "naveen@brightpath.example", "password": "demo1234"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}
