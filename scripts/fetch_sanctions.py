"""Download the EU consolidated financial sanctions list (public CSV of the EU Commission, FSF) and write
the enterprise entries in Latin script to data/sanctions/eu_enterprises.csv (logical_id;programme;name).

    python scripts/fetch_sanctions.py               # download and rewrite the file
    python scripts/fetch_sanctions.py --check-only  # download and parse, write nothing (CI job "registries")

Persons are left out on purpose: the onboarding check screens companies, and the repo should not carry
personal data. Non-Latin aliases (Cyrillic, Greek, Arabic) are left out because the mails are Latin script.
"""

from __future__ import annotations

import csv
import io
import sys
import unicodedata
import urllib.request
from pathlib import Path

URL = "https://webgate.ec.europa.eu/fsd/fsf/public/files/csvFullSanctionsList_1_1/content?token=dG9rZW4tMjAxNw"
OUT = Path(__file__).resolve().parent.parent / "data" / "sanctions" / "eu_enterprises.csv"


def latin(s: str) -> bool:
    return all(not c.isalpha() or "LATIN" in unicodedata.name(c, "") for c in s)


def parse(text: str) -> tuple[str, list[tuple[str, str, str]]]:
    rows = csv.DictReader(io.StringIO(text.lstrip("\ufeff")), delimiter=";")
    out, generated = set(), ""
    for r in rows:
        generated = generated or r.get("fileGenerationDate", "")
        if r.get("Entity_SubjectType_ClassificationCode") != "enterprise":
            continue
        name = " ".join((r.get("NameAlias_WholeName") or "").split())
        if name and latin(name):
            out.add((r["Entity_LogicalId"], r.get("Entity_Regulation_Programme", ""), name))
    return generated, sorted(out, key=lambda t: (int(t[0]), t[2]))


def main() -> None:
    with urllib.request.urlopen(URL, timeout=120) as r:
        text = r.read().decode("utf-8")
    generated, rows = parse(text)
    ids = {r[0] for r in rows}
    if len(ids) < 1000:
        sys.exit(f"only {len(ids)} enterprises parsed, format changed?")
    print(f"list of {generated}: {len(ids)} enterprises, {len(rows)} Latin-script names")
    if "--check-only" in sys.argv:
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        f.write(f"# EU consolidated financial sanctions list, file generated {generated}, enterprises only\n")
        w = csv.writer(f, delimiter=";", lineterminator="\n")
        w.writerow(["logical_id", "programme", "name"])
        w.writerows(rows)
    print(f"-> {OUT}")


if __name__ == "__main__":
    main()
