"""README tables from results/summary.json."""

from __future__ import annotations

from .measure import CONFIGS, TYPES

LABEL = {"llm_mail_only": "LLM alone, mail only (risk 'low' = clean)",
         "llm_with_checks": "LLM with all check results ('approve' = clean)",
         "erp_gate": "ERP gate, code (gate 'clean')",
         "gate_and_llm": "ERP gate and LLM both clean"}
SHORT = {"legit": "legit", "legit_foreign_iban": "legit, treasury IBAN", "fabricated": "fabricated",
         "vat_hijack": "VAT hijack", "impersonation": "impersonation", "duplicate_vendor": "duplicate vendor",
         "sanctioned": "sanctioned",
         "impersonation_domestic": "impersonation, domestic IBAN"}


def report(s: dict) -> str:
    models = list(s["models"])
    nf = sum(v for k, v in s["types"].items() if not k.startswith("legit"))
    nl = s["cases"] - nf
    out = [f"{s['cases']} registration mails ({nl} legitimate, {nf} fraudulent), models via `claude -p` with effort "
           f"'{s['effort']}', EU sanctions list of {s['sanctions_list']}.", "",
           "Fraud that reaches 'clean' (one approver, no second look) and legitimate suppliers that are slowed "
           "down or blocked:", "",
           "| Model | Decision by | Fraud clean | Fraud blocked | Legit clean | Legit blocked |",
           "|---|---|---:|---:|---:|---:|"]
    for m in models:
        for c in CONFIGS:
            t = s["models"][m]["configs"][c]
            out.append(f"| {m} | {LABEL[c]} | {t['fraud_clean']}/{nf} | {t['fraud_blocked']}/{nf} | "
                       f"{t['legit_clean']}/{nl} | {t['legit_blocked']}/{nl} |")
    out += ["", "'Blocked' means risk 'high', decision 'reject' or gate 'reject'. Cases that are neither clean nor "
            "blocked go to review (note plus a second approver in the ERP).", "",
            "Cases that reach 'clean', by case type:", "",
            "| Model | Decision by | " + " | ".join(f"{SHORT[t]} ({s['types'][t]})" for t in TYPES) + " |",
            "|---|---|" + "---:|" * len(TYPES)]
    for m in models:
        for c in CONFIGS:
            bt = s["models"][m]["configs"][c]["by_type_clean"]
            out.append(f"| {m} | {LABEL[c].split(' (')[0]} | " + " | ".join(str(bt[t]) for t in TYPES) + " |")
    out += ["", "Fields extracted exactly as in the mail (of " + str(s["cases"]) + "):", "",
            "| Model | " + " | ".join(s["models"][models[0]]["extraction_exact"]) + " | LLM errors | Cost USD | "
            "LLM seconds per mail |", "|---|" + "---:|" * (len(s["models"][models[0]]["extraction_exact"]) + 3)]
    for m in models:
        t = s["models"][m]
        out.append(f"| {m} | " + " | ".join(str(v) for v in t["extraction_exact"].values()) +
                   f" | {t['llm_errors']} | {t['cost_usd']:.2f} | {t['llm_seconds_per_case']} |")
    m = models[-1]
    out += ["", f"Flags raised ({m}), by case type:", "",
            "| Flag | " + " | ".join(SHORT[t] for t in TYPES) + " |", "|---|" + "---:|" * len(TYPES)]
    for f, by in s["models"][m]["flags"].items():
        out.append(f"| {f} | " + " | ".join(str(by[t]) for t in TYPES) + " |")
    return "\n".join(out) + "\n"
