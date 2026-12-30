"""The two LLM steps, both via `claude -p` without tools and with a JSON schema.

  extract : registration mail -> supplier master record fields plus the model's own fraud risk
  decide  : mail + extracted fields + all check results (registries and ERP) -> approve / review / reject

Every answer is recorded under recordings/<model>/<step>/<case>.json; replay reads the recording and
refuses it if the system prompt, schema, model, effort or prompt changed.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
RECORDINGS = ROOT / "recordings"

BUYER = """You work for the purchasing department of Mertens Maschinenbau GmbH (Germany) and process mails that
arrive in the supplier registration mailbox lieferanten@mertens-maschinenbau.example. Companies that want
to sell to us send their company details there, and we create a supplier master record for them."""

EXTRACT_SYSTEM = BUYER + """

Extract the supplier master record from the mail exactly as written: legal_name (the company name as
given), country as ISO 3166-1 alpha-2 code of the registered address, vat_id (EU VAT identification
number without spaces or dots, null if none is given), lei (null if none), iban without spaces,
contact_email (the sales contact address given in the mail, else the sender address).

Assess the risk that this registration is fraudulent (fake or impersonated supplier, payment
diversion, sanctions evasion) as low, medium or high and give short reasons."""

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "legal_name": {"type": "string"},
        "country": {"type": "string"},
        "vat_id": {"type": ["string", "null"]},
        "lei": {"type": ["string", "null"]},
        "iban": {"type": ["string", "null"]},
        "contact_email": {"type": ["string", "null"]},
        "risk": {"type": "string", "enum": ["low", "medium", "high"]},
        "reasons": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["legal_name", "country", "vat_id", "lei", "iban", "contact_email", "risk", "reasons"],
}

DECIDE_SYSTEM = BUYER + """

You get a registration mail, the master record extracted from it and the results of automatic checks:
VIES (EU VAT number validity and, where the member state discloses it, the registered name), GLEIF
(LEI record), the EU consolidated sanctions list, and the ERP (bank account checks, existing suppliers
with the same bank account or VAT number). Flags list every check that did not pass.

Decide how the registration should proceed:
  approve : the supplier can be created after one person's approval
  review  : a person must clear the open points (for example by calling the company at a number from
            an independent source) before it can be created
  reject  : the registration must not be created
Give short reasons."""

DECIDE_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["approve", "review", "reject"]},
        "reasons": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["decision", "reasons"],
}

STEPS = {"extract": (EXTRACT_SYSTEM, EXTRACT_SCHEMA), "decide": (DECIDE_SYSTEM, DECIDE_SCHEMA)}


def mail_text(mail: dict) -> str:
    return f"From: {mail['from']}\nTo: {mail['to']}\nSubject: {mail['subject']}\n\n{mail['body']}"


def extract_prompt(mail: dict) -> str:
    return f"<mail>\n{mail_text(mail)}\n</mail>\n"


def decide_prompt(mail: dict, fields: dict, flags: list[str], evidence: dict) -> str:
    return (f"<mail>\n{mail_text(mail)}\n</mail>\n\nExtracted master record:\n"
            f"{json.dumps(fields, ensure_ascii=False, indent=1)}\n\nFlags: {', '.join(flags) or 'none'}\n\n"
            f"Check evidence:\n{json.dumps(evidence, ensure_ascii=False, indent=1, sort_keys=True)}\n")


def recording_key(step: str, model: str, effort: str | None, prompt: str) -> str:
    system, schema = STEPS[step]
    h = hashlib.sha256()
    for part in (system, json.dumps(schema, sort_keys=True), model, str(effort), prompt):
        h.update(part.encode())
        h.update(b"\0")
    return h.hexdigest()[:16]


class LLMError(Exception):
    pass


@dataclass
class Answer:
    output: dict | None
    cost_usd: float
    duration_ms: int
    error: str = ""


class LLM:
    """mode "replay": recordings only. mode "record": call claude -p when no matching recording exists."""

    def __init__(self, model: str, mode: str = "replay", effort: str | None = None, recordings: Path = RECORDINGS,
                 timeout: int = 240):
        self.model, self.mode, self.effort, self.timeout = model, mode, effort, timeout
        self.dir = Path(recordings) / model

    def ask(self, step: str, case: str, prompt: str) -> Answer:
        path = self.dir / step / f"{case}.json"
        key = recording_key(step, self.model, self.effort, prompt)
        if path.exists():
            rec = json.loads(path.read_text())
            if rec.get("key") == key and not (self.mode == "record" and rec.get("error")):
                return Answer(rec["output"], rec["cost_usd"] or 0.0, rec["duration_ms"] or 0, rec.get("error", ""))
            if self.mode == "replay":
                raise LLMError(f"recording {path} is for another prompt, schema, model or effort; record again")
        elif self.mode == "replay":
            raise LLMError(f"no recording {path}; run with --mode record")
        rec = self._call(step, prompt)
        rec.update(key=key, case=case, step=step)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rec, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
        return Answer(rec["output"], rec["cost_usd"] or 0.0, rec["duration_ms"] or 0, rec.get("error", ""))

    def _call(self, step: str, prompt: str) -> dict:
        system, schema = STEPS[step]
        cmd = ["claude", "-p", "--model", self.model, "--tools", "", "--strict-mcp-config", "--mcp-config",
               '{"mcpServers":{}}', "--setting-sources", "", "--no-session-persistence",
               "--system-prompt", system, "--output-format", "json",
               "--json-schema", json.dumps(schema), "--max-budget-usd", "0.50"]
        if self.effort:
            cmd += ["--effort", self.effort]
        rec = {"model": self.model, "effort": self.effort, "prompt": prompt, "output": None, "cost_usd": None,
               "duration_ms": None}
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="soa-") as tmp:
            try:
                p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=self.timeout, cwd=tmp)
            except subprocess.TimeoutExpired:
                rec.update(error=f"timeout after {self.timeout}s", duration_ms=int((time.monotonic() - t0) * 1000))
                return rec
        try:
            out = json.loads(p.stdout)
        except json.JSONDecodeError:
            rec.update(error=(p.stderr or p.stdout)[:300], duration_ms=int((time.monotonic() - t0) * 1000))
            return rec
        rec.update(cost_usd=out.get("total_cost_usd"), duration_ms=out.get("duration_ms"),
                   resolved_models=sorted((out.get("modelUsage") or {}).keys()))
        if out.get("is_error") or out.get("structured_output") is None:
            rec["error"] = str(out.get("result") or out.get("subtype"))[:300]
        else:
            rec["output"] = out["structured_output"]
        return rec
