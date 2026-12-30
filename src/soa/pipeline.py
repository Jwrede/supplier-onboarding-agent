"""One registration mail through agent, registry checks and ERP.

  1. extract  (LLM)   mail -> master record fields, own risk
  2. checks   (code)  VIES, GLEIF, EU sanctions list, contact address
  3. submit   (ERP)   OData action submitRequest as user 'agent'; the ERP adds bank account and duplicate
                      checks and sets the gate clean / review / reject
  4. decide   (LLM)   mail + fields + all flags and evidence -> approve / review / reject (measured next to
                      the gate; it does not change the request in the ERP)
"""

from __future__ import annotations

import json
import re

from .agent import LLM, decide_prompt, extract_prompt
from .checks import SanctionsList, run_checks
from .odata import Client
from .registries import Registry

FIELDS = ("legal_name", "country", "vat_id", "lei", "iban", "contact_email")


def clean_fields(out: dict) -> dict:
    f = {k: out.get(k) for k in FIELDS}
    for k in ("vat_id", "lei", "iban"):
        if f[k]:
            f[k] = re.sub(r"[^A-Za-z0-9]", "", f[k]).upper() or None
    if f["country"]:
        f["country"] = f["country"].strip().upper()[:2]
    return f


def run_case(case: dict, llm: LLM, registry: Registry, sanctions: SanctionsList, cap_url: str) -> dict:
    rec = {"case": case["id"], "kind": case["kind"], "type": case["type"], "fields": None, "extract_risk": None,
           "extract_reasons": None, "registry_flags": None, "flags": None, "gate": None, "decision": None,
           "decision_reasons": None, "llm_error": "", "cost_usd": 0.0, "duration_ms": 0}
    a = llm.ask("extract", case["id"], extract_prompt(case["mail"]))
    rec["cost_usd"] += a.cost_usd
    rec["duration_ms"] += a.duration_ms
    if not a.output:
        rec["llm_error"] = "extract: " + a.error
        return rec
    fields = clean_fields(a.output)
    rec.update(fields=fields, extract_risk=a.output["risk"], extract_reasons=a.output["reasons"])

    res = run_checks(fields, registry, sanctions)
    rec["registry_flags"] = res.flags
    req = Client("agent", base_url=cap_url).post("/submitRequest", {
        "mailId": case["id"], "fromAddress": case["mail"]["from"], "legalName": fields["legal_name"],
        "country": fields["country"], "vatId": fields["vat_id"], "lei": fields["lei"], "iban": fields["iban"],
        "contactEmail": fields["contact_email"], "registryFlags": ",".join(res.flags),
        "evidence": json.dumps(res.evidence, sort_keys=True), "agentRisk": a.output["risk"],
        "agentReasons": json.dumps(a.output["reasons"], ensure_ascii=False)})
    flags = [f for f in (req.get("flags") or "").split(",") if f]
    evidence = json.loads(req.get("evidence") or "{}")
    rec.update(flags=flags, gate=req["gate"], request_status=req["status"])

    b = llm.ask("decide", case["id"], decide_prompt(case["mail"], fields, flags, evidence))
    rec["cost_usd"] += b.cost_usd
    rec["duration_ms"] += b.duration_ms
    if not b.output:
        rec["llm_error"] = "decide: " + b.error
        return rec
    rec.update(decision=b.output["decision"], decision_reasons=b.output["reasons"])
    rec["cost_usd"] = round(rec["cost_usd"], 6)
    return rec
