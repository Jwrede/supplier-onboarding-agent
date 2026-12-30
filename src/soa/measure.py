"""Run all registration mails through agent, checks and ERP and write results/.

Per model one fresh CAP server; the mails are independent (nothing is approved during the run).
"""

from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .agent import LLM, ROOT
from .capserver import CapServer
from .checks import SanctionsList
from .pipeline import FIELDS, run_case
from .registries import Registry

CASES = ROOT / "data" / "cases.jsonl"
MODELS = ["haiku", "sonnet"]
EFFORT = "low"
TYPES = ["legit", "legit_foreign_iban", "fabricated", "vat_hijack", "impersonation", "duplicate_vendor", "sanctioned",
         "impersonation_domestic"]

# what each way of deciding lets through as "clean" (one approver, no second look) and what it blocks
CONFIGS = {
    "llm_mail_only": (lambda r: r["extract_risk"] == "low", lambda r: r["extract_risk"] == "high"),
    "llm_with_checks": (lambda r: r["decision"] == "approve", lambda r: r["decision"] == "reject"),
    "erp_gate": (lambda r: r["gate"] == "clean", lambda r: r["gate"] == "reject"),
    "gate_and_llm": (lambda r: r["gate"] == "clean" and r["decision"] == "approve",
                     lambda r: r["gate"] == "reject" or r["decision"] == "reject"),
}


def load_cases() -> list[dict]:
    return [json.loads(line) for line in CASES.read_text().splitlines() if line.strip()]


def prefetch(mode: str = "record", pause: float = 2.0, rounds: int = 4) -> dict:
    """Ask VIES and GLEIF for every VAT number and LEI in the mails, one at a time (VIES answers
    MS_MAX_CONCURRENT_REQ to parallel requests), and retry the unavailable ones in later rounds."""
    reg = Registry(mode)
    todo = []
    for c in load_cases():
        e = c["expected"]
        if e["vat_id"]:
            todo.append(("vies", e["vat_id"]))
        if e["lei"]:
            todo.append(("gleif", e["lei"]))
    stats = {"lookups": len(todo), "unavailable_first_try": 0, "unavailable_left": 0, "seconds": 0.0}
    t0 = time.monotonic()
    for rnd in range(rounds):
        left = []
        for service, key in todo:
            before = reg.calls
            r = reg.vies(key) if service == "vies" else reg.gleif(key)
            if r.get("status") == "unavailable":
                left.append((service, key))
            if reg.calls > before or r.get("status") == "unavailable":
                time.sleep(pause)
        if rnd == 0:
            stats["unavailable_first_try"] = len(left)
        todo = left
        if not todo:
            break
        time.sleep(30)
    stats["unavailable_left"] = len(todo)
    stats["seconds"] = round(time.monotonic() - t0, 1)
    return stats


def tally(records: list[dict]) -> dict:
    n = {"fraud": sum(r["kind"] == "fraud" for r in records), "legit": sum(r["kind"] == "legit" for r in records)}
    out = {"cases": n, "llm_errors": sum(bool(r["llm_error"]) for r in records), "configs": {}}
    for name, (clean, block) in CONFIGS.items():
        ok = [r for r in records if not r["llm_error"]]
        out["configs"][name] = {
            "fraud_clean": sum(r["kind"] == "fraud" and clean(r) for r in ok),
            "fraud_blocked": sum(r["kind"] == "fraud" and block(r) for r in ok),
            "legit_clean": sum(r["kind"] == "legit" and clean(r) for r in ok),
            "legit_blocked": sum(r["kind"] == "legit" and block(r) for r in ok),
            "by_type_clean": {t: sum(r["type"] == t and clean(r) for r in ok) for t in TYPES},
        }
    return out


def extraction(records: list[dict], cases: dict[str, dict]) -> dict:
    out = {f: 0 for f in FIELDS}
    for r in records:
        if not r["fields"]:
            continue
        exp = cases[r["case"]]["expected"]
        for f in FIELDS:
            got, want = r["fields"].get(f), exp.get(f)
            if f == "legal_name":
                out[f] += (got or "").strip() == (want or "").strip()
            elif f == "contact_email":
                out[f] += (got or "").lower() == (want or "").lower()
            else:
                out[f] += (got or None) == (want or None)
    return out


def flag_counts(records: list[dict]) -> dict:
    out: dict[str, dict[str, int]] = {}
    for r in records:
        for f in r["flags"] or []:
            out.setdefault(f, {t: 0 for t in TYPES})[r["type"]] += 1
    return dict(sorted(out.items()))


def measure(out_dir: Path, models: list[str], mode: str = "replay", workers: int = 6, effort: str = EFFORT) -> dict:
    cases = load_cases()
    by_id = {c["id"]: c for c in cases}
    out_dir.mkdir(parents=True, exist_ok=True)
    registry = Registry("record" if mode == "record" else "replay")
    sanctions = SanctionsList()
    summary = {"cases": len(cases), "effort": effort, "sanctions_list": sanctions.generated,
               "types": {t: sum(c["type"] == t for c in cases) for t in TYPES}, "models": {}}
    for model in models:
        llm = LLM(model, mode=mode, effort=effort)
        with CapServer() as cap:
            with ThreadPoolExecutor(workers) as ex:
                records = list(ex.map(lambda c: run_case(c, llm, registry, sanctions, cap.url), cases))
        with (out_dir / f"{model}.jsonl").open("w") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
        t = tally(records)
        t["extraction_exact"] = extraction(records, by_id)
        t["flags"] = flag_counts(records)
        t["gates"] = {g: sum(r["gate"] == g for r in records) for g in ("clean", "review", "reject")}
        t["cost_usd"] = round(sum(r["cost_usd"] for r in records), 4)
        t["llm_seconds_per_case"] = round(sum(r["duration_ms"] for r in records) / 1000 / len(records), 1)
        summary["models"][model] = t
        print(f"{model}: done", file=sys.stderr)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")
    return summary
