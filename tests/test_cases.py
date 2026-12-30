"""The generated mails and master data are deterministic and consistent."""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def iban_ok(s):
    num = "".join(str(int(c, 36)) for c in s[4:] + s[:4])
    return int(num) % 97 == 1


def test_cases_regenerate_identically(tmp_path):
    before = (ROOT / "data" / "cases.jsonl").read_bytes(), (ROOT / "cap/db/data/soa-Suppliers.csv").read_bytes()
    subprocess.run([sys.executable, str(ROOT / "eval" / "make_cases.py")], check=True, capture_output=True)
    after = (ROOT / "data" / "cases.jsonl").read_bytes(), (ROOT / "cap/db/data/soa-Suppliers.csv").read_bytes()
    assert before == after


def test_case_content():
    cases = [json.loads(line) for line in (ROOT / "data" / "cases.jsonl").read_text().splitlines()]
    assert len(cases) == 68 and len({c["id"] for c in cases}) == 68
    for c in cases:
        e = c["expected"]
        assert iban_ok(e["iban"]), c["id"]
        body = c["mail"]["body"].replace(" ", "")
        assert e["iban"] in body, c["id"]
        assert e["legal_name"] in c["mail"]["body"]
        if e["vat_id"]:
            assert e["vat_id"] in re.sub(r"[ .]", "", c["mail"]["body"])
        # synthetic contact addresses only
        dom = e["contact_email"].rsplit("@", 1)[1]
        assert dom.endswith(".example") or dom in {"gmail.com", "outlook.com", "proton.me", "gmx.net"}
