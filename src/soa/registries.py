"""Clients for the public registries the onboarding checks use: VIES (EU VAT numbers) and GLEIF (LEI).

Both are the official free interfaces:
  VIES REST  https://ec.europa.eu/taxation_customs/vies/rest-api/check-vat-number   (EU Commission)
  GLEIF API  https://api.gleif.org/api/v1/lei-records                                 (Global LEI Foundation)

Every response is stored under data/registry/<service>/<key>.json. mode "replay" (default, CI) only
reads those files; mode "live" asks the service and overwrites the file; mode "record" asks the service
only when no file exists. Network errors are retried up to 4 times with backoff and then reported as
status "unavailable", which the gate treats as "not verified" rather than as a pass.
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
REGISTRY = ROOT / "data" / "registry"
VIES_URL = "https://ec.europa.eu/taxation_customs/vies/rest-api/check-vat-number"
GLEIF_URL = "https://api.gleif.org/api/v1/lei-records"
EU = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "EL", "ES", "FI", "FR", "HR", "HU", "IE", "IT", "LT", "LU",
      "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK", "XI"}


class Unavailable(Exception):
    pass


def _http(req: urllib.request.Request, timeout: float = 20, tries: int = 4) -> dict:
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {"_http_status": 404}
            last = f"HTTP {e.code}"
        except (OSError, json.JSONDecodeError) as e:
            last = str(e)
        time.sleep(2 ** i)
    raise Unavailable(last or "unknown error")


def split_vat(vat: str) -> tuple[str, str]:
    v = re.sub(r"[^A-Za-z0-9]", "", vat or "").upper()
    if v.startswith("GR"):
        v = "EL" + v[2:]
    return v[:2], v[2:]


class Registry:
    def __init__(self, mode: str = "replay", root: Path = REGISTRY):
        if mode not in ("replay", "record", "live"):
            raise ValueError(mode)
        self.mode, self.root = mode, Path(root)
        self.calls = 0  # live calls made by this instance

    def _cached(self, service: str, key: str, fetch) -> dict:
        path = self.root / service / (re.sub(r"[^A-Za-z0-9_.-]", "_", key) + ".json")
        if path.exists() and self.mode != "live":
            return json.loads(path.read_text())
        # "unavailable" carries no error text, so replay and record give the agent the same evidence
        if self.mode == "replay":
            print(f"registry: no recording {path.name} ({service}), treated as unavailable", file=sys.stderr)
            return {"status": "unavailable"}
        try:
            rec = fetch()
            self.calls += 1
        except Unavailable as e:
            print(f"registry: {service} {key} unavailable: {e}", file=sys.stderr)
            return {"status": "unavailable"}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rec, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
        return rec

    def vies(self, vat: str) -> dict:
        """{"status": "valid"|"invalid"|"not_eu"|"unavailable", "name", "address"} (name/address None if the
        member state does not disclose them, e.g. Germany)."""
        cc, num = split_vat(vat)
        if cc not in EU or not num:
            return {"status": "not_eu", "vat": cc + num}

        def fetch():
            body = json.dumps({"countryCode": cc, "vatNumber": num}).encode()
            req = urllib.request.Request(VIES_URL, data=body, method="POST",
                                         headers={"Content-Type": "application/json", "Accept": "application/json"})
            raw = _http(req)
            if "valid" not in raw:  # e.g. {"actionSucceed": false, "errorWrappers": [{"error": "MS_UNAVAILABLE"}]}
                raise Unavailable(json.dumps(raw)[:200])
            dash = lambda s: None if (s or "---").strip() in ("", "---") else " ".join(s.split())
            return {"status": "valid" if raw["valid"] else "invalid", "vat": cc + num,
                    "name": dash(raw.get("name")), "address": dash(raw.get("address"))}

        return self._cached("vies", cc + num, fetch)

    def gleif(self, lei: str) -> dict:
        """{"status": "found"|"not_found"|"unavailable", legal_name, country, registered_as, entity_status,
        registration_status, city, postal_code}."""
        lei = (lei or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{20}", lei):
            return {"status": "not_found", "lei": lei, "error": "not a 20 character LEI"}

        def fetch():
            raw = _http(urllib.request.Request(f"{GLEIF_URL}/{lei}", headers={"Accept": "application/vnd.api+json"}))
            if raw.get("_http_status") == 404 or "data" not in raw:
                return {"status": "not_found", "lei": lei}
            return {"status": "found", **_gleif_record(raw["data"])}

        return self._cached("gleif", lei, fetch)

    def gleif_search(self, name: str, country: str, exact: bool = False) -> dict:
        """Records whose legal name matches `name` (GLEIF full text, or exact legal name) in `country`; up to 5."""
        key = ("exact_" if exact else "") + f"{country}_{name}"[:120]

        def fetch():
            field = "filter[entity.legalName]" if exact else "filter[fulltext]"
            q = urllib.parse.urlencode({field: name, "filter[entity.legalAddress.country]": country,
                                        "page[size]": "5"})
            raw = _http(urllib.request.Request(f"{GLEIF_URL}?{q}", headers={"Accept": "application/vnd.api+json"}))
            return {"status": "ok", "query": name, "country": country,
                    "records": [_gleif_record(d) for d in raw.get("data", [])]}

        return self._cached("gleif_search", key, fetch)


def _gleif_record(d: dict) -> dict:
    a = d["attributes"]
    e = a["entity"]
    addr = e["legalAddress"]
    return {"lei": a["lei"], "legal_name": e["legalName"]["name"], "country": addr["country"],
            "registered_as": e.get("registeredAs"), "registered_at": (e.get("registeredAt") or {}).get("id"),
            "entity_status": e.get("status"), "registration_status": a["registration"]["status"],
            "city": addr.get("city"), "postal_code": addr.get("postalCode"),
            "street": " ".join(addr.get("addressLines") or [])}
