"""Build data/companies.json: real, listed French and Belgian companies as legitimate suppliers.

For each name below: GLEIF full-text search in the country, take the ACTIVE/ISSUED record whose
registration authority is the national company register (FR: SIRENE RA000189, BE: KBO RA000025) and
whose name starts with the search term, derive the VAT number from the register number (FR: key +
SIREN, BE: enterprise number) and confirm it in VIES. Only companies for which VIES says "valid" and
returns a name are kept. All responses are stored under data/registry/ (mode record).

    python scripts/build_companies.py            # uses stored responses where present
    python scripts/build_companies.py --live     # asks GLEIF and VIES again
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from soa.registries import ROOT, Registry  # noqa: E402

NAMES = {
    "FR": ["SCHNEIDER ELECTRIC", "LEGRAND", "NEXANS", "REXEL", "ARKEMA", "IMERYS", "VALLOUREC",
           "COMPAGNIE DE SAINT-GOBAIN", "ALSTOM", "SPIE", "BUREAU VERITAS", "SOPRA STERIA", "VALEO", "AIR LIQUIDE",
           "MERSEN", "LISI", "MANITOU BF", "SEB", "THERMADOR GROUPE", "EXAIL TECHNOLOGIES", "TRIGANO", "VIRBAC",
           "SAVENCIA", "BIC"],
    "BE": ["UMICORE", "SOLVAY", "BARCO", "AGFA-GEVAERT", "MELEXIS", "DECEUNINCK", "TESSENDERLO GROUP",
           "RECTICEL", "EVS BROADCAST EQUIPMENT", "SIPEF", "ACKERMANS & VAN HAAREN", "KINEPOLIS GROUP", "LOTUS BAKERIES",
           "ONTEX GROUP", "VAN DE VELDE"],
}
RA = {"FR": "RA000189", "BE": "RA000025"}


def vat_for(country: str, registered_as: str) -> str | None:
    digits = re.sub(r"\D", "", registered_as or "")
    if country == "FR" and len(digits) >= 9:
        siren = digits[:9]
        return f"FR{(12 + 3 * (int(siren) % 97)) % 97:02d}{siren}"
    if country == "BE" and len(digits) == 10:
        return "BE" + digits
    return None


def main() -> None:
    reg = Registry("live" if "--live" in sys.argv else "record")
    out = []
    for country, names in NAMES.items():
        for name in names:
            cands = []
            for exact in (False, True):
                res = reg.gleif_search(name, country, exact=exact)
                cands = [r for r in res.get("records", []) if r["registered_at"] == RA[country]
                         and r["entity_status"] == "ACTIVE"
                         and r["registration_status"] in ("ISSUED", "PENDING_TRANSFER", "LAPSED")
                         and r["legal_name"].upper().replace(".", "").startswith(name.replace(".", ""))]
                if cands:
                    break
            if not cands:
                print(f"skip {country} {name}: no matching GLEIF record", file=sys.stderr)
                continue
            rec = min(cands, key=lambda r: len(r["legal_name"]))
            vat = vat_for(country, rec["registered_as"])
            v = reg.vies(vat) if vat else {"status": "no_vat"}
            if v.get("status") != "valid" or not v.get("name"):
                print(f"skip {country} {name}: VIES {v.get('status')}", file=sys.stderr)
                continue
            out.append({**rec, "vat": vat, "vies_name": v["name"], "vies_address": v["address"]})
            if reg.calls:
                time.sleep(3)
    path = ROOT / "data" / "companies.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(out)} companies -> {path} ({reg.calls} live calls)")


if __name__ == "__main__":
    main()
