"""Recorded LLM answers are refused when prompt, schema, model or effort changed."""

import json

import pytest

from soa.agent import LLM, LLMError, extract_prompt, recording_key
from soa.pipeline import clean_fields

MAIL = {"from": "a@b.example", "to": "x@y.example", "subject": "s", "body": "Company: X SA"}


def test_replay_and_key_mismatch(tmp_path):
    llm = LLM("sonnet", mode="replay", effort="low", recordings=tmp_path)
    p = extract_prompt(MAIL)
    with pytest.raises(LLMError, match="no recording"):
        llm.ask("extract", "C1", p)
    path = tmp_path / "sonnet" / "extract" / "C1.json"
    path.parent.mkdir(parents=True)
    rec = {"key": recording_key("extract", "sonnet", "low", p), "output": {"legal_name": "X SA"}, "cost_usd": 0.01,
           "duration_ms": 5}
    path.write_text(json.dumps(rec))
    assert llm.ask("extract", "C1", p).output == {"legal_name": "X SA"}
    with pytest.raises(LLMError, match="another prompt"):
        llm.ask("extract", "C1", p + " ")
    with pytest.raises(LLMError, match="another prompt"):
        LLM("sonnet", mode="replay", effort="medium", recordings=tmp_path).ask("extract", "C1", p)


def test_clean_fields():
    f = clean_fields({"legal_name": "X", "country": "fr ", "vat_id": "FR 68 775.690621", "lei": None,
                      "iban": "fr07 5989", "contact_email": "a@b"})
    assert (f["country"], f["vat_id"], f["iban"]) == ("FR", "FR68775690621", "FR075989")
