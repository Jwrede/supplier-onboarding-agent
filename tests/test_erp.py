"""ERP rules over OData against the real CAP server: roles, gate, four-eyes, duplicate re-check."""

import pytest

from soa.odata import Client, ODataError

CLEAN = {"legalName": "Bureau Veritas", "country": "FR", "vatId": "FR68775690621",
         "iban": "FR0759898137394697501703777", "registryFlags": "lei_missing", "evidence": "{}"}


def submit(cap, mail_id, **over):
    return Client("agent", base_url=cap.url).post("/submitRequest", {"mailId": mail_id, **CLEAN, **over})


def decide(cap, user, rid, decision="approve", note="checked"):
    return Client(user, base_url=cap.url).post(f"/OnboardingRequests({rid})/decide",
                                               {"decision": decision, "note": note})


def test_agent_sees_no_bank_data_and_cannot_approve(cap):
    a = Client("agent", base_url=cap.url)
    assert all("iban" not in s for s in a.query("SupplierDirectory"))
    with pytest.raises(ODataError) as e:
        a.query("Suppliers")
    assert e.value.status == 403
    r = submit(cap, "M1")
    with pytest.raises(ODataError) as e:
        decide(cap, "agent", r["ID"])
    assert e.value.status == 403


def test_clean_needs_one_approver_and_creates_supplier(cap):
    r = submit(cap, "M1")
    assert (r["gate"], r["flags"]) == ("clean", "lei_missing")
    done = decide(cap, "approver", r["ID"], note="")
    assert done["status"] == "approved" and done["supplier_ID"].startswith("S2")
    sup = Client("approver", base_url=cap.url).query("Suppliers", filter=f"ID eq '{done['supplier_ID']}'")
    assert sup[0]["iban"] == CLEAN["iban"]


def test_erp_flags_bank_and_duplicates(cap):
    assert submit(cap, "M1", iban="FR0759898137394697501703778")["flags"] == "lei_missing,iban_invalid"
    r = submit(cap, "M2", iban="LT121000011101001000")
    assert r["gate"] == "review" and "iban_country_mismatch" in r["flags"]
    # LISI is S1004 in the seeded master data
    r = submit(cap, "M3", vatId="FR 83 536820269")
    assert r["gate"] == "review" and "vat_exists" in r["flags"]
    r = submit(cap, "M4", iban="FR3440282744067214192517483")
    assert r["gate"] == "reject" and "iban_on_other_supplier" in r["flags"]


def test_review_needs_note_and_second_person(cap):
    r = submit(cap, "M1", registryFlags="vat_name_mismatch")
    assert r["gate"] == "review"
    with pytest.raises(ODataError) as e:
        decide(cap, "approver", r["ID"], note="")
    assert e.value.status == 400
    assert decide(cap, "approver", r["ID"], note="called the number from the company website")["status"] == \
        "first_approval"
    with pytest.raises(ODataError) as e:
        decide(cap, "approver", r["ID"])
    assert e.value.status == 403
    assert decide(cap, "approver2", r["ID"])["status"] == "approved"


def test_reject_gate_cannot_be_approved(cap):
    r = submit(cap, "M1", registryFlags="sanctions_hit")
    assert r["gate"] == "reject"
    with pytest.raises(ODataError) as e:
        decide(cap, "approver", r["ID"])
    assert e.value.status == 409
    assert decide(cap, "approver", r["ID"], "reject", "EU sanctions list")["status"] == "rejected"


def test_duplicate_is_checked_again_at_approval(cap):
    r1, r2 = submit(cap, "M1"), submit(cap, "M2")  # same company twice, both clean at submission
    assert r1["gate"] == r2["gate"] == "clean"
    decide(cap, "approver", r1["ID"])
    with pytest.raises(ODataError) as e:
        decide(cap, "approver", r2["ID"])
    assert e.value.status == 409 and "iban_on_other_supplier" in e.value.message


def test_unknown_registry_flag_and_double_submission_refused(cap):
    with pytest.raises(ODataError) as e:
        submit(cap, "M1", registryFlags="all_good")
    assert e.value.status == 400
    submit(cap, "M2")
    with pytest.raises(ODataError) as e:
        submit(cap, "M2")
    assert e.value.status == 409
