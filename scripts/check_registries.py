"""Ask VIES and GLEIF live for every VAT number and LEI in the mails and compare with the stored responses.

Fails if a status changed (VAT number valid -> invalid, LEI found -> not found, entity status) or if more
than half of the lookups are unavailable. Run weekly in CI (job "registries"); after a failure, look at
the change, rerun `soa prefetch --live`, `soa measure --mode record` for the affected mails and commit.
"""

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from soa.measure import load_cases  # noqa: E402
from soa.registries import REGISTRY, Registry  # noqa: E402

stored = Registry("replay")
with tempfile.TemporaryDirectory() as tmp:
    live = Registry("live", root=Path(tmp))
    keys = sorted({("vies", c["expected"]["vat_id"]) for c in load_cases() if c["expected"]["vat_id"]} |
                  {("gleif", c["expected"]["lei"]) for c in load_cases() if c["expected"]["lei"]})
    changed, unavailable = [], 0
    for service, key in keys:
        a = stored.vies(key) if service == "vies" else stored.gleif(key)
        b = live.vies(key) if service == "vies" else live.gleif(key)
        time.sleep(1.5)
        if b.get("status") == "unavailable":
            unavailable += 1
            continue
        fields = ("status", "name") if service == "vies" else ("status", "legal_name", "entity_status")
        if any(a.get(f) != b.get(f) for f in fields):
            changed.append((service, key, {f: (a.get(f), b.get(f)) for f in fields if a.get(f) != b.get(f)}))
print(f"{len(keys)} lookups, {unavailable} unavailable, {len(changed)} changed")
for c in changed:
    print("changed:", json.dumps(c, ensure_ascii=False))
if changed or unavailable > len(keys) / 2:
    sys.exit(1)
