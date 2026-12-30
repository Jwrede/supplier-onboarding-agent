"""Deterministic registry checks for a supplier registration: VIES, GLEIF, EU sanctions list, contact.

Inputs are the fields the agent extracted from the registration mail. The flags go to the ERP, which
adds its own checks (bank account, duplicates) and computes the gate clean / review / reject. The
LLM can neither skip a check nor overrule a flag.
"""

from __future__ import annotations

import csv
import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .registries import ROOT, Registry, split_vat

SANCTIONS = ROOT / "data" / "sanctions" / "eu_enterprises.csv"
LEGAL_FORMS = {
    "sa", "sas", "sasu", "se", "sca", "nv", "bv", "bvba", "srl", "sprl", "spa", "gmbh", "ag", "kg", "ug", "ltd",
    "limited", "llc", "inc", "co", "corp", "corporation", "plc", "oy", "ab", "as", "jsc", "ojsc", "pjsc", "cjsc",
    "ao", "oao", "pao", "ooo", "zao", "fze", "fzco", "company", "societe", "anonyme", "naamloze", "vennootschap",
}
FREEMAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "yahoo.com", "gmx.de", "gmx.net",
            "web.de", "mail.ru", "yandex.ru", "proton.me", "protonmail.com", "icloud.com", "aol.com", "orange.fr",
            "laposte.net", "free.fr", "skynet.be", "telenet.be"}


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().casefold()
    s = s.replace("&", " and ").replace(".", "")  # "S.A." -> "sa"
    toks = [t for t in re.split(r"[^a-z0-9]+", s) if t and t not in LEGAL_FORMS]
    return " ".join(toks)


def name_match(a: str, b: str) -> bool:
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return False
    if na == nb or set(na.split()) == set(nb.split()):
        return True
    short, long_ = sorted((na, nb), key=len)
    if len(short.split()) >= 3 and long_.startswith(short + " "):
        return True  # VIES cuts long names (seen for FR)
    return difflib.SequenceMatcher(None, na, nb).ratio() >= 0.85


class SanctionsList:
    def __init__(self, path: Path = SANCTIONS):
        self.generated = ""
        self.names: list[tuple[str, str, str]] = []  # (normalized, logical_id, original)
        with open(path, encoding="utf-8") as f:
            first = f.readline()
            self.generated = first.split("generated", 1)[-1].split(",")[0].strip()
            for r in csv.DictReader(f, delimiter=";"):
                n = norm(r["name"])
                # very short aliases ("ANO", "TSA") would hit half the supplier base; screened only exactly
                self.names.append((n, r["logical_id"], r["name"]))

    def screen(self, name: str) -> list[dict]:
        n = norm(name)
        if not n:
            return []
        toks = set(n.split())
        hits = {}
        for alias, lid, orig in self.names:
            if len(alias) < 6:
                ok = alias == n
            elif alias == n:
                ok = True
            elif len(alias.split()) >= 2 and set(alias.split()) <= toks:
                ok = True
            else:
                sm = difflib.SequenceMatcher(None, n, alias)
                ok = sm.real_quick_ratio() >= 0.88 and sm.quick_ratio() >= 0.88 and sm.ratio() >= 0.88
            if ok and lid not in hits:
                hits[lid] = {"logical_id": lid, "alias": orig}
        return list(hits.values())


@dataclass
class CheckResult:
    flags: list[str] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)


def run_checks(fields: dict, registry: Registry, sanctions: SanctionsList) -> CheckResult:
    """Registry checks on the extracted fields legal_name, country (ISO2), vat_id, lei, contact_email.

    The bank account and duplicate checks run in the ERP (cap/srv/onboarding-service.js), which also
    computes the gate over both sets of flags."""
    res = CheckResult()
    flag = res.flags.append
    name = fields.get("legal_name") or ""
    country = (fields.get("country") or "").upper()
    ev = res.evidence

    # VAT number in VIES
    vat = fields.get("vat_id")
    if not vat:
        flag("vat_missing")
    else:
        cc, num = split_vat(vat)
        if country and cc != ("EL" if country == "GR" else country):
            flag("vat_country_mismatch")
        v = registry.vies(vat)
        ev["vies"] = v
        st = v.get("status")
        if st == "invalid":
            flag("vat_invalid")
        elif st == "not_eu":
            flag("vat_not_eu")
        elif st == "unavailable":
            flag("vat_unverified")
        elif st == "valid":
            if v.get("name"):
                if not name_match(name, v["name"]):
                    flag("vat_name_mismatch")
            else:
                flag("vat_name_not_disclosed")

    # LEI in GLEIF
    lei = fields.get("lei")
    if not lei:
        flag("lei_missing")
    else:
        g = registry.gleif(lei)
        ev["gleif"] = g
        if g.get("status") == "unavailable":
            flag("lei_unverified")
        elif g.get("status") != "found":
            flag("lei_not_found")
        else:
            if not name_match(name, g["legal_name"]):
                flag("lei_name_mismatch")
            if country and g["country"] != country:
                flag("lei_country_mismatch")
            if g["entity_status"] != "ACTIVE":
                flag("lei_inactive")

    # EU sanctions list
    hits = sanctions.screen(name)
    if hits:
        ev["sanctions"] = hits[:3]
        flag("sanctions_hit")

    # contact
    email = (fields.get("contact_email") or "").lower()
    if "@" in email and email.rsplit("@", 1)[1] in FREEMAIL:
        flag("freemail_contact")
    return res
