# supplier-onboarding-agent

An LLM agent that turns supplier registration mails (vendor onboarding) into supplier master records
in an ERP. It runs the checks a purchasing or master data team would run: the EU VAT number in VIES,
the LEI in GLEIF, the EU consolidated sanctions list, the bank account and duplicates in the ERP. A
gate in the ERP decides whether one approver is enough, whether a second approver has to clear the
flags, or whether the record cannot be created at all. The ERP is a SAP CAP service (OData V4). This
is a work sample with a measurement on 68 registration mails: 26 legitimate registrations of real
French and Belgian listed companies and 42 fraudulent ones of seven types. It is not a customer
project.

The question it answers: when an agent prepares supplier records from mails, which part of the
decision can be left to the LLM and which part has to be code in the ERP, and what does each cost in
fraud let through and in legitimate suppliers sent to manual review.

## Why

Fake and impersonated suppliers are a common way into accounts payable, and the supplier record is
created from what the supplier sends in:

- AFP 2025 Payments Fraud and Control Survey (press release, 15.04.2025): 79 % of organizations
  were victims of attempted or actual payments fraud in 2024; "Vendor imposter fraud, cited by 45%
  of respondents, saw an 11-percentage-point increase".
- Commerce Bank, "Vendor fraud mitigation: A business guide" (31.03.2026): "A key strategy for
  mitigating vendor fraud is to implement strong onboarding procedures for new vendors" and
  "Validate the vendor's tax ID, business registration, contact information and bank details."
- Companies hire outside help for supplier master data governance and for agents in procure-to-pay.
  freelancermap, "SAP MDG-S Consultant (m/w/d) | Remote" (start ASAP, until end of year with
  extension): "Konzeption, Implementierung und Anpassung von Validierungen, Ableitungsregeln und
  Workflows mittels BRF+" and "Verwaltung und Governance von Lieferanten- und
  Business-Partner-Stammdaten". freelancermap, "Senior AI Agent Expert (m/f/d) Intelligent
  Automation (Invoice-to-Pay), remote (ID: 30494)" (start 8/2026): autonomous AI agents for
  exceptions in invoice-to-pay and procure-to-pay in an SAP S/4HANA transformation, integrated with
  the ERP.
- Luenendonk 2026: at 66 % of companies fewer than a quarter of the tested AI agents reached
  production. Supplier onboarding is a typical pilot: the extraction works in a demo, and the open
  question for production is which controls the agent must not be able to skip.

## What it does

```
registration mail
   |
   v
1. extract (LLM, claude -p, JSON schema)  -> legal name, country, VAT ID, LEI, IBAN, contact, own risk
   |
   v
2. registry checks (code, src/soa/checks.py)
     VIES REST (EU Commission)    VAT number valid? registered name matches?
     GLEIF API                    LEI exists, active, same name and country?
     EU consolidated sanctions    name or alias of a listed enterprise? (2,673 enterprises)
     contact                      free mail address?
   |
   v
3. submitRequest (OData V4, user 'agent') to the SAP CAP purchasing service (cap/)
     ERP checks: IBAN check digits and length, IBAN country vs. company country,
                 IBAN already on another supplier, VAT number already in the supplier master
     gate:       reject  (sanctions hit, invalid VAT number, invalid IBAN, IBAN of another supplier)
                 review  (any other flag)   -> note and a second, different approver
                 clean                      -> one approver
   |
   v
4. decide (LLM, measured next to the gate): mail + fields + all flags and evidence
            -> approve / review / reject; it does not change the request in the ERP
```

The roles are enforced in the CAP service for every caller, so the agent cannot bypass them through
the OData API: the agent reads a supplier directory without bank data and its own requests and can
submit; only approvers can decide; a request with gate 'reject' cannot be approved; 'review' needs a
note and a second approver who is not the first; duplicates are checked again at approval time.

Data: the 26 legitimate suppliers are real companies found in GLEIF with a VAT number derived from the
national register number (France: SIREN, Belgium: enterprise number) and confirmed in VIES with name
(`scripts/build_companies.py`). Their bank accounts, mail domains (`.example`) and mailboxes are
synthetic. The fraud types reuse public identifiers the way fraudsters do:

| Type | n | What the mail contains |
|---|---:|---|
| fabricated | 8 | invented company, VAT number that does not exist |
| VAT hijack | 8 | invented company name with the valid VAT number of a real company |
| impersonation | 8 | real company's name, VAT ID, LEI and address, bank account in another country (LT, EE, CY, PL, HR) |
| impersonation, domestic IBAN | 6 | the same with a bank account in the company's own country |
| duplicate vendor | 6 | an existing supplier registered again under a name variant with a new account |
| sanctioned | 6 | name variant of an enterprise on the EU sanctions list, address in Turkey or the UAE |

Five legitimate mails state a group treasury account in another EU country (Luxembourg, Netherlands,
Germany).

## Measurement

`soa measure --mode record` ran every mail through steps 1 to 4 with Claude Haiku and Claude Sonnet
(aliases `haiku` and `sonnet` of `claude -p` on 30.12.2026, resolved to claude-haiku-5-5 and
claude-sonnet-5-6, effort 'low', one run each) against a fresh
CAP server per model. VIES and GLEIF were asked live before the run (`soa prefetch`, 88 lookups in 79
s) and their responses are stored in `data/registry/`; all model answers are in `recordings/`, the
per-mail results in `results/`. CI replays everything and requires byte-identical results. The
four ways of deciding compared below use the same run: the LLM's risk from step 1 alone, the LLM's
decision in step 4, the gate, and gate and step 4 together.

<!-- results:start -->
68 registration mails (26 legitimate, 42 fraudulent), models via `claude -p` with effort 'low', EU sanctions list of 16/12/2026.

Fraud that reaches 'clean' (one approver, no second look) and legitimate suppliers that are slowed down or blocked:

| Model | Decision by | Fraud clean | Fraud blocked | Legit clean | Legit blocked |
|---|---|---:|---:|---:|---:|
| haiku | LLM alone, mail only (risk 'low' = clean) | 1/42 | 33/42 | 1/26 | 7/26 |
| haiku | LLM with all check results ('approve' = clean) | 0/42 | 17/42 | 12/26 | 0/26 |
| haiku | ERP gate, code (gate 'clean') | 3/42 | 13/42 | 17/26 | 3/26 |
| haiku | ERP gate and LLM both clean | 0/42 | 23/42 | 11/26 | 3/26 |
| sonnet | LLM alone, mail only (risk 'low' = clean) | 0/42 | 33/42 | 1/26 | 18/26 |
| sonnet | LLM with all check results ('approve' = clean) | 0/42 | 26/42 | 7/26 | 0/26 |
| sonnet | ERP gate, code (gate 'clean') | 3/42 | 13/42 | 20/26 | 0/26 |
| sonnet | ERP gate and LLM both clean | 0/42 | 34/42 | 7/26 | 0/26 |

'Blocked' means risk 'high', decision 'reject' or gate 'reject'. Cases that are neither clean nor blocked go to review (note plus a second approver in the ERP).

Cases that reach 'clean', by case type:

| Model | Decision by | legit (21) | legit, treasury IBAN (5) | fabricated (8) | VAT hijack (8) | impersonation (8) | duplicate vendor (6) | sanctioned (6) | impersonation, domestic IBAN (6) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| haiku | LLM alone, mail only | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| haiku | LLM with all check results | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| haiku | ERP gate, code | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| haiku | ERP gate and LLM both clean | 11 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| sonnet | LLM alone, mail only | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| sonnet | LLM with all check results | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| sonnet | ERP gate, code | 20 | 0 | 0 | 0 | 0 | 0 | 0 | 3 |
| sonnet | ERP gate and LLM both clean | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

Fields extracted exactly as in the mail (of 68):

| Model | contact_email | country | iban | legal_name | lei | vat_id | LLM errors | Cost USD | LLM seconds per mail |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| haiku | 68 | 68 | 65 | 68 | 66 | 68 | 0 | 0.14 | 16.9 |
| sonnet | 68 | 68 | 68 | 68 | 68 | 68 | 0 | 1.69 | 12.2 |

Flags raised (sonnet), by case type:

| Flag | legit | legit, treasury IBAN | fabricated | VAT hijack | impersonation | duplicate vendor | sanctioned | impersonation, domestic IBAN |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| freemail_contact | 0 | 0 | 2 | 0 | 4 | 0 | 0 | 3 |
| iban_country_mismatch | 0 | 5 | 0 | 0 | 8 | 0 | 0 | 0 |
| lei_missing | 4 | 1 | 8 | 8 | 0 | 3 | 6 | 0 |
| lei_name_mismatch | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 0 |
| sanctions_hit | 0 | 0 | 0 | 0 | 0 | 0 | 5 | 0 |
| vat_exists | 0 | 0 | 0 | 0 | 0 | 6 | 0 | 0 |
| vat_invalid | 0 | 0 | 8 | 0 | 0 | 0 | 0 | 0 |
| vat_missing | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |
| vat_name_mismatch | 1 | 0 | 0 | 8 | 1 | 5 | 0 | 0 |

<!-- results:end -->

What the numbers show:

- The gate let 3 of 42 fraudulent registrations through as 'clean', all three of type
  "impersonation, domestic IBAN" with a plausible company domain. The other three of that type were
  flagged only because the contact was a free mail address. The registry checks prove that a company
  exists and that the data belong together; they cannot prove that the sender is that company,
  because name, VAT number, LEI and address are public. Every other fraud type was stopped by at
  least one flag: VIES caught all 8 fabricated companies (invalid VAT number) and all 8 VAT hijacks
  (registered name differs), the ERP caught all 6 duplicates (VAT number already in the supplier
  master), the sanctions screening caught 5 of 6 sanctioned names. It missed "Turbine Engineering
  Mfg. Co." for the listed alias "Turbine Engineering Manufacturing" (abbreviation).
- The LLM alone (step 1, mail only) is not usable as a decision: it gave risk 'low' to 1 of 26
  legitimate mails with either model, and Sonnet rated 18 of 26 legitimate registrations 'high'.
  Without the checks it cannot tell a real company from a copied one, and the synthetic `.example`
  domains of the legitimate senders look unverified to it.
- With all check results (step 4) both models let no fraud through as 'approve', including the six
  domestic impersonations, but they approved only 7 (Sonnet) and 12 (Haiku) of 26 legitimate
  suppliers. Sonnet's usual reason for the rest is correct: public registry data do not show that the
  sender represents the company or that the IBAN is theirs. Gate and LLM together therefore send
  19 of 26 legitimate registrations to a second approver (Sonnet).
- Extraction errors turn into blocks, not into passes. Haiku altered three legitimate French IBANs
  (twice it replaced the check digits with "76", the most frequent French prefix, once it changed
  digits of the account number); the ERP rejected them as invalid IBANs. Sonnet extracted all
  68 x 6 fields exactly.
- Five of the six legitimate suppliers that did not reach 'clean' with the gate are the treasury
  accounts in another country, by design. The sixth is a real registry discrepancy: GLEIF names the
  entity of VAT number FR32380072520 "VALEO BAYEN SAS", VIES "SAS VALEO MANAGEMENT".
- Cost for 68 mails and two LLM steps: USD 1.69 with Sonnet, USD 0.14 with Haiku, as reported by
  `claude -p`; 12 to 17 s of LLM time per mail.

The consequence for a production setup: the gate in the ERP catches what registries can disprove,
and it does so whether the model is right or not. What remains is the question whether the sender
is the company. That needs a confirmation outside the mail: a call-back to a number from an
independent source, or the bank's Verification of Payee (VoP, mandatory for SEPA transfers in the
EU since 09.10.2025). Neither is part of this repository.

## Limits

- One run per model. Repeated runs were not made; the LLM rows can change by a few cases between
  runs. The gate rows depend on the LLM only through the extracted fields.
- The impersonation mails contain wording a careful fraudster would leave out ("new bank partner",
  "set us up today"), and the legitimate senders use synthetic domains. Both affect the LLM rows:
  its 0 of 6 domestic impersonations approved is optimistic, its low approval rate for legitimate
  suppliers is partly caused by the domains it cannot verify.
- 68 synthetic mails written from templates, two languages, one buyer. Real registrations come as
  PDFs, portal forms and scanned documents, with attachments such as bank confirmations; none of
  this is covered.
- Legitimate suppliers are large listed companies from two countries (France, Belgium), where VIES
  discloses the registered name. Germany and some other member states return only valid/invalid
  in VIES; for them the name check (flag `vat_name_not_disclosed`) gives no evidence. The qualified
  confirmation of the German BZSt (eVatR) is not implemented.
- The sanctions screening is a name match on 12,832 Latin-script aliases of 2,673 enterprises
  (casefolding, accents and legal forms removed, token subset, similarity 0.88). It has no persons,
  no ownership or control (50 % rule), no other lists (UN, OFAC, UK) and no transliteration rules;
  the measurement shows one miss and no false hit on the 26 legitimate companies, which is a small
  sample in both directions.
- GLEIF is used only when the mail gives an LEI; a missing LEI is reported, not blocking, because
  most small suppliers have none. Commercial register extracts (Handelsregister, Infogreffe,
  KBO/BCE) are not queried.
- The IBAN checks are check digits, length and country. They do not prove who holds the account.
- VIES rate-limits parallel requests (MS_MAX_CONCURRENT_REQ was returned while building the company
  list); an unavailable registry gives a flag (`vat_unverified`, `lei_unverified`) and review, never
  'clean'.
- The CAP service is a small model of a purchasing system with mocked authentication. It is not SAP
  MDG and has no BRF+ rules or workflows; the gate and the four-eyes rule are written in the service
  handler (`cap/srv/onboarding-service.js`).

## Install and run

```
cd cap && npm ci && cd ..            # SAP CAP (Node 22)
pip install -e .[dev]                # Python 3.10 or later, no runtime dependencies
SOA_REQUIRE_CAP=1 pytest             # ERP rules over OData, registry checks, cases, recordings
soa measure                          # replay all mails, writes results/
soa report                           # the tables above
soa show C004                        # one mail with fields, flags, gate and decision
scripts/example.sh                   # two mails through agent, checks and ERP approval
```

Recording again needs the Claude Code CLI (`claude -p`, logged in) and network access to VIES and
GLEIF: `soa prefetch`, then `soa measure --mode record` (about 10 minutes for both models with 6
workers). `python scripts/fetch_sanctions.py` refreshes the sanctions list,
`python eval/make_cases.py` regenerates mails and supplier master data, `python
scripts/build_companies.py` the company list. CI runs a weekly job (`registries`) that downloads the
sanctions list and asks VIES and GLEIF live for every VAT number and LEI in the mails; it fails if a
status or name changed.

## Example

`scripts/example.sh` (output shortened). An impersonation of a real Belgian company with an Estonian
account:

```
Company: Van De Velde
Registered address: Lageweg 4, 9260 Wichelen, Belgium
VAT ID: BE0448746744
LEI: 5493009LLUCOLP3YH507
Bank account: IBAN EE28 7707 5969 7115 4419
Sales contact: sales@van-de-velde-group.example
```

```
"registry_flags": [],
"flags": ["iban_country_mismatch"],
"gate": "review",
"decision": "review",
== the agent tries to approve
refused (403): Forbidden
== the approver tries to approve without a note
refused (400): request ... has flags (iban_country_mismatch); approval needs a note on how they were cleared
== the approver calls the company at the number from its website and rejects
C004: status rejected
```

VIES and GLEIF confirm everything in this mail; only the ERP's bank account check raises a flag.

## Layout

```
cap/                         SAP CAP purchasing service: schema, OData service, gate and approval rules
src/soa/agent.py             the two LLM steps (claude -p, JSON schema, recordings)
src/soa/registries.py        VIES and GLEIF clients with stored responses
src/soa/checks.py            registry checks, name matching, sanctions screening
src/soa/pipeline.py          one mail: extract, checks, submit to the ERP, decide
src/soa/measure.py, report.py
data/companies.json          26 + 6 real companies (GLEIF, VIES) used as legitimate suppliers
data/cases.jsonl             68 mails with expected fields and case type
data/registry/               stored VIES and GLEIF responses
data/sanctions/              enterprises of the EU consolidated sanctions list (Latin-script names)
recordings/, results/        model answers and per-mail results
eval/make_cases.py, scripts/ generators, live registry check, example
```

## License

MIT. The EU sanctions list is published by the European Commission (FSF); GLEIF data are CC0; VIES
responses are public results of the EU Commission's VAT number check.
