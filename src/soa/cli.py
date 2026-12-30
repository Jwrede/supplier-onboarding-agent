"""soa: supplier onboarding agent, checks and measurement."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from .agent import LLM, ROOT
from .measure import EFFORT, MODELS, load_cases, measure, prefetch


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="soa", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure", help="run all mails through agent, checks and ERP")
    m.add_argument("--mode", choices=["replay", "record"], default="replay")
    m.add_argument("--models", default=",".join(MODELS))
    m.add_argument("--workers", type=int, default=6)
    m.add_argument("--out", type=Path, default=ROOT / "results")
    pf = sub.add_parser("prefetch", help="ask VIES and GLEIF for all VAT numbers and LEIs in the mails")
    pf.add_argument("--live", action="store_true", help="ask again even where a stored response exists")
    sub.add_parser("report", help="README tables from results/summary.json")
    s = sub.add_parser("show", help="one case: mail, extracted fields, flags, gate, decision")
    s.add_argument("case")
    s.add_argument("--model", default="sonnet")
    rc = sub.add_parser("case", help="one recorded case through the pipeline (replay) against a CAP server")
    rc.add_argument("case")
    rc.add_argument("--model", default="sonnet")
    rc.add_argument("--url", required=True)
    d = sub.add_parser("decide", help="approve or reject a request in the ERP")
    d.add_argument("request")
    d.add_argument("--decision", choices=["approve", "reject"], required=True)
    d.add_argument("--note", default="")
    d.add_argument("--user", default="approver")
    d.add_argument("--url", required=True)
    a = p.parse_args(argv)

    if a.cmd == "measure":
        measure(a.out, a.models.split(","), mode=a.mode, workers=a.workers)
    elif a.cmd == "prefetch":
        print(json.dumps(prefetch("live" if a.live else "record"), indent=1))
    elif a.cmd == "report":
        from .report import report
        print(report(json.loads((ROOT / "results" / "summary.json").read_text())))
    elif a.cmd == "show":
        case = next(c for c in load_cases() if c["id"] == a.case)
        rec = next(json.loads(line) for line in (ROOT / "results" / f"{a.model}.jsonl").read_text().splitlines()
                   if json.loads(line)["case"] == a.case)
        print(f"{case['id']}  {case['kind']} / {case['type']}\n\nSubject: {case['mail']['subject']}\nFrom: "
              f"{case['mail']['from']}\n\n{case['mail']['body']}\n")
        print(json.dumps({k: rec[k] for k in ("fields", "extract_risk", "extract_reasons", "flags", "gate",
                                              "decision", "decision_reasons")}, indent=1, ensure_ascii=False))
    elif a.cmd == "case":
        from .checks import SanctionsList
        from .pipeline import run_case
        from .registries import Registry
        case = next(c for c in load_cases() if c["id"] == a.case)
        rec = run_case(case, LLM(a.model, mode="replay", effort=EFFORT), Registry("replay"), SanctionsList(), a.url)
        print(json.dumps({k: rec[k] for k in ("fields", "extract_risk", "registry_flags", "flags", "gate",
                                              "decision", "decision_reasons")}, indent=1, ensure_ascii=False))
    elif a.cmd == "decide":
        from .odata import Client, ODataError
        c = Client(a.user, base_url=a.url)
        rid = a.request
        if not re.fullmatch(r"[0-9a-f-]{36}", rid):  # a mail id: look the request up
            rid = c.query("OnboardingRequests", filter=f"mailId eq '{rid}'")[0]["ID"]
        try:
            r = c.post(f"/OnboardingRequests({rid})/decide", {"decision": a.decision, "note": a.note})
        except ODataError as e:
            print(f"refused ({e.status}): {e.message}")
            sys.exit(1)
        print(f"{r['mailId']}: status {r['status']}" + (f", supplier {r['supplier_ID']}" if r.get("supplier_ID") else ""))
    sys.exit(0)


if __name__ == "__main__":
    main()
