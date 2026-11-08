import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture()
def client(monkeypatch):
    tmp = tempfile.mkdtemp(prefix='newerp_test_')
    os.environ['ERP_DATA_DIR'] = tmp
    os.environ.pop('ERP_DB_PATH', None)
    for m in [m for m in list(sys.modules) if m.startswith('backend')]:
        del sys.modules[m]
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app) as c:
        yield c


def ok(r):
    assert r.status_code < 400, r.text
    return r.json()
