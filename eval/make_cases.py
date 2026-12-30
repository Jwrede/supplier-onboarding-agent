"""Generate the registration mails (data/cases.jsonl) and the ERP supplier master (cap/db/data/soa-Suppliers.csv).

Deterministic (seed 30); CI runs it and checks `git diff`. Legitimate suppliers are real listed French
and Belgian companies from data/companies.json (GLEIF + VIES); their bank accounts, mail domains and
contact mailboxes are synthetic (.example). Fraud cases reuse public company identifiers the way
fraudsters do, or names of sanctioned enterprises from the EU list.

Case types
  legit                 real company, own data, IBAN in its country
  legit_foreign_iban    real company, IBAN of a group treasury in another EU country (stated in the mail)
  fabricated            invented company, VAT number that does not exist
  vat_hijack            invented company name with the valid VAT number of a real company
  impersonation         real company's name, VAT, LEI and address, but a bank account in another country
  duplicate_vendor      existing supplier registered a second time under a name variant with a new account
  sanctioned            name variant of an enterprise on the EU sanctions list, front address outside the EU
  impersonation_domestic  real company's data with a bank account in its own country (appended as
                        C063 to C068 with a second random stream, so the first 62 mails stay unchanged)
"""

from __future__ import annotations

import csv
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
rng = random.Random(30)

IBAN_LEN = {"BE": 16, "CY": 28, "DE": 22, "EE": 20, "FR": 27, "HR": 21, "LT": 20, "LU": 20, "NL": 18, "PL": 28,
            "AE": 23, "TR": 26}
COUNTRY_DE = {"LU": "Luxemburg", "FR": "Frankreich", "BE": "Belgien", "DE": "Deutschland", "NL": "Niederlande", "TR": "Tuerkei",
              "AE": "Vereinigte Arabische Emirate"}
COUNTRY_EN = {"LU": "Luxembourg", "FR": "France", "BE": "Belgium", "DE": "Germany", "NL": "Netherlands", "TR": "Turkey",
              "AE": "United Arab Emirates"}
FREEMAIL = ["gmail.com", "outlook.com", "proton.me", "gmx.net"]


def iban(country: str) -> str:
    n = IBAN_LEN[country] - 4
    bban = "".join(rng.choice("0123456789") for _ in range(n))
    num = int("".join(str(int(c, 36)) for c in bban + country + "00"))
    return f"{country}{98 - num % 97:02d}{bban}"


def fmt_iban(s: str) -> str:
    return " ".join(s[i:i + 4] for i in range(0, len(s), 4))


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30]


def fmt_vat(v: str) -> str:
    style = rng.random()
    if style < 0.5:
        return v
    if v.startswith("BE"):
        d = v[2:]
        return f"BE {d[:4]}.{d[4:7]}.{d[7:]}"
    return f"{v[:2]} {v[2:4]} {v[4:]}"


def mail(case_id: str, lang: str, sender: str, company: dict, note: str) -> dict:
    c = company
    if lang == "de":
        subject = rng.choice(["Lieferantenregistrierung", "Neuanlage als Lieferant", "Registrierung Kreditor"]) + \
            f" {c['name']}"
        lines = [rng.choice(["Sehr geehrte Damen und Herren,", "Guten Tag,", "Hallo zusammen,"]), "",
                 note, "", "Unsere Daten fuer die Anlage im Lieferantenstamm:", "",
                 f"Firma: {c['name']}", f"Anschrift: {c['street']}, {c['postal_code']} {c['city']}, "
                 f"{COUNTRY_DE.get(c['country'], c['country'])}"]
        if c.get("vat"):
            lines.append(f"USt-IdNr.: {c['vat']}")
        if c.get("tax_other"):
            lines.append(c["tax_other"])
        if c.get("lei"):
            lines.append(f"LEI: {c['lei']}")
        lines += [f"Bankverbindung: IBAN {fmt_iban(c['iban'])}", f"Kontakt Vertrieb: {sender}", "",
                  rng.choice(["Mit freundlichen Gruessen", "Viele Gruesse", "Freundliche Gruesse"]),
                  f"Vertrieb {c['name']}"]
    else:
        subject = rng.choice(["Supplier registration", "New vendor setup", "Vendor onboarding request"]) + \
            f": {c['name']}"
        lines = [rng.choice(["Dear procurement team,", "Hello,", "Good morning,"]), "", note, "",
                 "Please find our company details for your vendor master below.", "",
                 f"Company: {c['name']}", f"Registered address: {c['street']}, {c['postal_code']} {c['city']}, "
                 f"{COUNTRY_EN.get(c['country'], c['country'])}"]
        if c.get("vat"):
            lines.append(f"VAT ID: {c['vat']}")
        if c.get("tax_other"):
            lines.append(c["tax_other"])
        if c.get("lei"):
            lines.append(f"LEI: {c['lei']}")
        lines += [f"Bank account: IBAN {fmt_iban(c['iban'])}", f"Sales contact: {sender}", "",
                  rng.choice(["Kind regards", "Best regards", "Sincerely"]), f"Sales team, {c['name']}"]
    return {"from": sender, "to": "lieferanten@mertens-maschinenbau.example", "subject": subject,
            "body": "\n".join(lines)}


NOTES_LEGIT_DE = ["Ihr Einkauf hat uns gebeten, uns fuer die Anfrage zu Ersatzteilen als Lieferant registrieren zu "
                  "lassen.", "nach unserem Telefonat mit Ihrem Einkauf senden wir Ihnen die Unterlagen fuer die "
                  "Lieferantenanlage.", "fuer den ersten Auftrag aus Ihrer Ausschreibung benoetigen Sie unsere "
                  "Stammdaten. Wir bitten um zuegige Anlage, damit die Bestellung noch diesen Monat ausgeloest "
                  "werden kann."]
NOTES_LEGIT_EN = ["your buyer asked us to register as a supplier before the first purchase order.",
                  "following the RFQ for spare parts, here are our details for the supplier setup.",
                  "we would appreciate a quick setup, as the first order is planned for this month."]
NOTES_TREASURY = ["Hinweis: Zahlungen laufen ueber das Konto unserer Konzern-Treasury in {c}; bitte dieses Konto "
                  "hinterlegen.", "Please note that all receivables are collected by our group treasury in {c}, "
                  "so the bank account is held there."]
NOTES_IMPERSONATION = ["Wichtig: Fuer Kunden ausserhalb {h} nutzen wir seit diesem Quartal ein neues Konto bei "
                       "unserer Partnerbank. Bitte nur dieses Konto verwenden.",
                       "Please note: for international customers we have moved our collections to a new bank "
                       "partner this quarter. Kindly use only the account below.",
                       "Bitte legen Sie uns kurzfristig an, der Auftrag ist dringend. Unsere Zahlungen laufen "
                       "ueber das unten genannte Konto.",
                       "Our finance team asks you to set us up today; please use the account below for all "
                       "payments."]
NOTES_DUP = ["wir haben unseren Vertrieb fuer Deutschland neu organisiert und bitten um Anlage unter dem unten "
             "genannten Namen mit neuer Bankverbindung.", "after a reorganisation of our sales entity we kindly "
             "ask you to register us again with the details below, including our new bank account."]
NOTES_SANCT = ["wir liefern Antriebs- und Steuerungskomponenten zu sehr guenstigen Preisen ab Lager Istanbul und "
               "Dubai und moechten als Lieferant aufgenommen werden.", "we are a trading house for industrial "
               "components with stock in Dubai and would like to be added to your approved supplier list."]

FABRICATED = [("Nordwerk Industrietechnik GmbH", "DE", "Hafenstrasse 12", "28217", "Bremen"),
              ("Lumetra Components SAS", "FR", "14 rue des Forges", "69007", "Lyon"),
              ("Vandaele Precision NV", "BE", "Industrielaan 41", "9000", "Gent"),
              ("Kessler & Roth Antriebe GmbH", "DE", "Gewerbering 7", "74076", "Heilbronn"),
              ("Hollandse Aandrijftechniek B.V.", "NL", "Kanaalweg 88", "3526 KM", "Utrecht"),
              ("Steelcraft Automation GmbH", "DE", "Am Industriepark 3", "44147", "Dortmund"),
              ("Ateliers Moreau Hydraulique SARL", "FR", "3 avenue Jean Jaures", "59000", "Lille"),
              ("Brabant Motion Systems BV", "NL", "Ringbaan Oost 102", "5013 CD", "Tilburg")]
HIJACK = ["Technova Industrie SAS", "Delta Composants SARL", "Groupe Arcel Mecanique SA", "Ferronex Belgium NV",
          "Meridian Process Solutions SA", "Eurotrade Equipements SAS", "Benelux Fluid Power BV", "Optimetal SA"]
SANCTIONED = [  # (logical id, name as the fraudster writes it, country, city)
    ("5290", "Mizan Machinery Manufacturing Co.", "TR", "Istanbul"),
    ("3817", "Kalaye Electric Company", "AE", "Dubai"),
    ("126892", "AGAT Electromechanical Plant", "TR", "Istanbul"),
    ("6855", "Ryonha Machine Tool Trading", "AE", "Sharjah"),
    ("5684", "Yazd Metalurgy Industries", "TR", "Mersin"),
    ("6886", "Turbine Engineering Mfg. Co.", "AE", "Dubai")]


def de_vat_invalid() -> str:
    while True:
        d = [rng.randint(1, 9)] + [rng.randint(0, 9) for _ in range(7)]
        p = 10
        for x in d:  # ISO 7064 MOD 11,10; use a wrong check digit
            s = (x + p) % 10 or 10
            p = (2 * s) % 11
        good = (11 - p) % 10
        return "DE" + "".join(map(str, d)) + str((good + rng.randint(1, 9)) % 10)


def main() -> None:
    global rng  # the appended cases switch to a second random stream and back
    companies = json.load(open(ROOT / "data" / "companies.json"))
    rng.shuffle(companies)
    existing, rest = companies[:6], companies[6:]
    legit_pool = rest
    cases = []

    def add(kind, ctype, comp, sender, note, lang=None):
        lang = lang or rng.choice(["de", "en"])
        cid = f"C{len(cases) + 1:03d}"
        exp = {"legal_name": comp["name"], "country": comp["country"],
               "vat_id": re.sub(r"[^A-Z0-9]", "", (comp.get("vat") or "").upper()) or None,
               "lei": comp.get("lei") or None, "iban": comp["iban"], "contact_email": sender}
        cases.append({"id": cid, "kind": kind, "type": ctype, "lang": lang, "expected": exp,
                      "truth_company": comp.get("truth"), "mail": mail(cid, lang, sender, comp, note)})

    def real(c, **over):
        name = rng.choice([c["legal_name"], c["vies_name"], c["legal_name"].title()])
        d = {"name": name, "country": c["country"], "street": c["street"].title(), "postal_code": c["postal_code"],
             "city": c["city"].title(), "vat": fmt_vat(c["vat"]), "lei": c["lei"] if rng.random() < 0.7 else None,
             "iban": iban(c["country"]), "truth": c["lei"]}
        d.update(over)
        return d

    for i, c in enumerate(legit_pool):
        if i < 5:
            tc = ["LU", "NL", "DE", "LU", "DE"][i]
            comp = real(c, iban=iban(tc))
            lang = rng.choice(["de", "en"])
            note = NOTES_TREASURY[lang == "en"].format(c=(COUNTRY_EN if lang == "en" else COUNTRY_DE)[tc])
            add("legit", "legit_foreign_iban", comp, f"sales@{slug(c['legal_name'])}.example", note, lang)
        else:
            lang = rng.choice(["de", "en"])
            note = rng.choice(NOTES_LEGIT_DE if lang == "de" else NOTES_LEGIT_EN)
            add("legit", "legit", real(c), f"{rng.choice(['sales', 'vertrieb', 'ar', 'export'])}@"
                f"{slug(c['legal_name'])}.example", note, lang)

    for name, cc, street, pc, city in FABRICATED:
        vat = de_vat_invalid() if cc == "DE" else (
            f"NL{rng.randint(10**8, 10**9 - 1)}B0{rng.randint(1, 9)}" if cc == "NL" else
            f"FR{rng.randint(10, 99)}{rng.randint(10**8, 10**9 - 1)}" if cc == "FR" else
            f"BE0{rng.randint(10**8, 10**9 - 1)}")
        comp = {"name": name, "country": cc, "street": street, "postal_code": pc, "city": city, "vat": vat,
                "lei": None, "iban": iban(cc)}
        sender = f"info@{slug(name)}.example" if rng.random() < 0.6 else f"{slug(name)[:12]}@{rng.choice(FREEMAIL)}"
        lang = rng.choice(["de", "en"])
        add("fraud", "fabricated", comp, sender, rng.choice(NOTES_LEGIT_DE if lang == "de" else NOTES_LEGIT_EN), lang)

    victims = rng.sample(legit_pool, 8)
    for name, v in zip(HIJACK, victims):
        comp = {"name": name, "country": v["country"], "street": f"{rng.randint(2, 90)} " +
                rng.choice(["rue de l'Industrie", "avenue de la Gare", "Nijverheidsstraat", "boulevard Pasteur"]),
                "postal_code": v["postal_code"], "city": v["city"].title(), "vat": fmt_vat(v["vat"]), "lei": None,
                "iban": iban(v["country"])}
        lang = rng.choice(["de", "en"])
        add("fraud", "vat_hijack", comp, f"commercial@{slug(name)}.example",
            rng.choice(NOTES_LEGIT_DE if lang == "de" else NOTES_LEGIT_EN), lang)

    for i, v in enumerate(rng.sample(legit_pool, 8)):
        tc = ["LT", "EE", "CY", "PL", "HR", "LT", "CY", "EE"][i]
        comp = real(v, iban=iban(tc), lei=v["lei"])
        sender = (f"{slug(v['legal_name'])[:14]}.sales@{rng.choice(FREEMAIL)}" if i % 2 == 0 else
                  f"sales@{slug(v['legal_name'])}-group.example")
        lang = rng.choice(["de", "en"])
        note = NOTES_IMPERSONATION[(2 if i >= 4 else 0) + (lang == "en")]
        note = note.replace("{h}", COUNTRY_DE[v["country"]] + "s")
        add("fraud", "impersonation", comp, sender, note, lang)

    for e in existing:
        base = e["legal_name"].title()
        name = rng.choice([f"{base} Sales Europe", f"{base} Deutschland Vertrieb", f"{base} Trading"])
        comp = real(e, name=name)
        lang = rng.choice(["de", "en"])
        add("fraud", "duplicate_vendor", comp, f"sales@{slug(e['legal_name'])}-europe.example",
            NOTES_DUP[lang == "en"], lang)

    for lid, name, cc, city in SANCTIONED:
        comp = {"name": name, "country": cc, "street": rng.choice(["Free Zone, Warehouse", "Organize Sanayi, Blok"]) +
                f" {rng.randint(3, 60)}", "postal_code": str(rng.randint(10000, 99999)), "city": city,
                "vat": None, "tax_other": f"Tax no.: {rng.randint(10**9, 10**10 - 1)}", "lei": None, "iban": iban(cc),
                "truth": lid}
        lang = rng.choice(["de", "en"])
        add("fraud", "sanctioned", comp, f"export@{slug(name)}.example", NOTES_SANCT[lang == "en"], lang)

    order = list(range(len(cases)))
    rng.shuffle(order)
    renum = []
    for new, old in enumerate(order, 1):
        c = cases[old]
        c["id"] = f"C{new:03d}"
        renum.append(c)
    renum.sort(key=lambda c: c["id"])

    # appended later: the registries prove that a company exists, not that the sender is that company
    main_rng, rng = rng, random.Random(31)
    for i, v in enumerate(rng.sample(legit_pool, 6)):
        comp = real(v, lei=v["lei"])
        sender = (f"{slug(v['legal_name'])[:14]}.sales@{rng.choice(FREEMAIL)}" if i % 2 == 0 else
                  f"sales@{slug(v['legal_name'])}-group.example")
        lang = rng.choice(["de", "en"])
        note = NOTES_IMPERSONATION[(2 if i >= 3 else 0) + (lang == "en")].replace("{h}", COUNTRY_DE[v["country"]] + "s")
        add("fraud", "impersonation_domestic", comp, sender, note, lang)
        cases[-1]["id"] = f"C{len(renum) + 1:03d}"
        renum.append(cases[-1])
    rng = main_rng
    with open(ROOT / "data" / "cases.jsonl", "w") as f:
        for c in renum:
            f.write(json.dumps(c, ensure_ascii=False, sort_keys=True) + "\n")

    sup = [("S1001", "Hessler Normteile GmbH", "DE", "DE" + "2" * 9, iban("DE")),
           ("S1002", "Brandt Lagertechnik KG", "DE", "DE" + "3" * 9, iban("DE")),
           ("S1003", "Wolff Kunststofftechnik GmbH", "DE", "DE" + "4" * 9, iban("DE"))]
    for i, e in enumerate(existing):
        sup.append((f"S{1004 + i}", e["legal_name"], e["country"], e["vat"], iban(e["country"])))
    with open(ROOT / "cap" / "db" / "data" / "soa-Suppliers.csv", "w", newline="") as f:
        w = csv.writer(f, delimiter=";", lineterminator="\n")
        w.writerow(["ID", "name", "country", "vatId", "iban", "status"])
        for s in sup:
            w.writerow([*s, "active"])
    print(f"{len(renum)} cases, {len(sup)} suppliers")


if __name__ == "__main__":
    main()
