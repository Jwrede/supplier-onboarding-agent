import os
from pathlib import Path

import pytest

from soa.capserver import CAP_DIR, CapServer


@pytest.fixture
def cap():
    if not (CAP_DIR / "node_modules" / ".bin" / "cds-serve").exists():
        if os.environ.get("SOA_REQUIRE_CAP"):
            pytest.fail("CAP node_modules missing (SOA_REQUIRE_CAP=1)")
        pytest.skip("run npm ci in cap/ for the ERP tests")
    with CapServer() as c:
        yield c
