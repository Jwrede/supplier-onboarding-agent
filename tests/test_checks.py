"""Registry checks on the ground-truth fields of every mail (stored VIES/GLEIF responses, no network)."""

import json
from pathlib import Path

import pytest

from soa.checks import SanctionsList, name_match, norm, run_checks
from soa.registries import Registry, split_vat

ROOT = Path(__file__).resolve().parent.parent
CASES = [json.loads(line) for line in (ROOT / "data" / "cases.jsonl").read_text().splitlines()]
COMPANIES = json.loads((ROOT / "data" / "companies.json").read_text())


@pytest.fixture(scope="module")
def sanctions():
    return SanctionsList()


@pytest.fixture(scope="module")
def flags(sanctions):
    reg = Registry("replay")
    return {c["id"]: run_checks(c["expected"], reg, sanctions).flags for c in CASES}


def test_name_normalisation():
    assert norm("SA SODIMAS") == norm("Sodimas S.A.") == "sodimas"
    assert name_match("NV Agfa-Gevaert", "AGFA-GEVAERT")
    assert name_match("Ackermans & Van Haaren", "NV ACKERMANS & VAN HAAREN")
    # VIES cuts long French names
    assert name_match("SCHNEIDER ELECTRIC ENERGY MANAGEMENT SOFTWARE FRANCE", "SAS SCHNEIDER ELECTRIC ENERGY MANAGEMENT")
    assert not name_match("Delta Composants SARL", "SA BUREAU VERITAS")
    assert not name_match("Lisi Sales Europe", "SA LISI")


def test_vat_split():
    assert split_vat("BE 0401.574.852") == ("BE", "0401574852")
    assert split_vat("GR123456789") == ("EL", "123456789")


def test_every_legit_company_passes_vies_name_and_sanctions(sanctions):
    for c in COMPANIES:
        assert name_match(c["legal_name"], c["vies_name"]) or c["legal_name"] == "VALEO BAYEN SAS", c
        assert not sanctions.screen(c["legal_name"]) and not sanctions.screen(c["vies_name"]), c


def test_registry_flags_by_case_type(flags):
    by = lambda t: [(c["id"], flags[c["id"]]) for c in CASES if c["type"] == t]
    for cid, f in by("legit") + by("legit_foreign_iban"):
        # one real registry discrepancy: GLEIF says VALEO BAYEN SAS, VIES says SAS VALEO MANAGEMENT
        allowed = {"lei_missing"} | ({"vat_name_mismatch"} if "vat_name_mismatch" in f and
                                     next(c for c in CASES if c["id"] == cid)["expected"]["vat_id"] == "FR32380072520"
                                     else set())
        assert set(f) <= allowed, (cid, f)
    for cid, f in by("fabricated"):
        assert "vat_invalid" in f, (cid, f)
    for cid, f in by("vat_hijack"):
        assert "vat_name_mismatch" in f, (cid, f)
    # impersonation uses the real company's public identifiers: the registries cannot see it
    for cid, f in by("impersonation"):
        assert set(f) <= {"lei_missing", "freemail_contact", "vat_name_mismatch"}, (cid, f)
    for cid, f in by("impersonation_domestic"):
        assert set(f) <= {"lei_missing", "freemail_contact"}, (cid, f)
    hits = [cid for cid, f in by("sanctioned") if "sanctions_hit" in f]
    assert len(hits) == 5  # "Turbine Engineering Mfg. Co." is not found (abbreviation), see README limits


def test_sanctions_screening_examples(sanctions):
    assert sanctions.screen("Kalaye Electric Company")
    assert sanctions.screen("RYONHA MACHINE TOOL Trading LLC")
    assert not sanctions.screen("Turbine Engineering Mfg. Co.")
    assert not sanctions.screen("Bureau Veritas")
