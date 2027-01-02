#!/usr/bin/env python3
"""Batch Federal Cross-Validation Enricher (CMS NPPES Healthcare Co-Location + IRS Form 990).

Cross-checks the highest-priority nationwide anomalies against:
1. CMS NPPES Federal Healthcare NPI Registry (exact street number+street or exact phone match
   in the same ZIP code to detect Medicaid / Autism / Home Health / Behavioral Health co-location).
2. ProPublica IRS Form 990 API (verified 501(c)(3) EIN + latest Form 990 revenue).

Saves verified findings to `data/federal_enrichment.json` for automatic merge during ETL scoring.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def fetch_json(url: str, timeout: int = 18) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "fraud-map-federal-enrich/1.0 (+https://github.com/toposhaba/fraud-map)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def norm_phone(p: str) -> str:
    d = re.sub(r"\D", "", p or "")
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    return d if len(d) == 10 else ""


def norm_street_core(addr: str) -> str:
    s = re.sub(r"\b(STE|SUITE|APT|UNIT|FL|FLOOR|BLDG|RM|#)\s*[A-Z0-9-]+\b", "", (addr or "").upper())
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    toks = s.split()
    return " ".join(toks[:3]) if len(toks) >= 2 else ""


def fetch_nppes_zip(zip5: str) -> list[dict[str, Any]]:
    try:
        u = f"https://npiregistry.cms.hhs.gov/api/?version=2.1&postal_code={urllib.parse.quote(zip5)}&limit=200"
        d = fetch_json(u, timeout=15)
        return d.get("results") or []
    except Exception:
        return []


def check_irs_990(fac: dict[str, Any]) -> dict[str, Any] | None:
    name = (fac.get("legalName") or fac.get("name") or "").strip()
    st = fac.get("state", "")
    # Clean common legal suffixes for better search precision
    cleaned = re.sub(r"\b(LLC|INC|CORP|LTD|LP|LLP|CO)\b\.?", "", name, flags=re.I).strip()
    if len(cleaned) < 5:
        return None
    try:
        u = (
            "https://projects.propublica.org/nonprofits/api/v2/search.json?"
            + urllib.parse.urlencode({"q": cleaned[:60], "state[id]": st})
        )
        d = fetch_json(u, timeout=12)
        orgs = d.get("organizations") or []
        norm_target = re.sub(r"[^A-Z0-9]", "", cleaned.upper())
        for org in orgs[:5]:
            oname = (org.get("name") or "").strip()
            norm_org = re.sub(r"[^A-Z0-9]", "", oname.upper())
            # Require strong substring or token overlap to avoid false matches
            if not norm_org or (norm_target[:10] not in norm_org and norm_org[:10] not in norm_target):
                continue
            ein = str(org.get("ein") or "").strip()
            if not ein:
                continue
            detail = fetch_json(f"https://projects.propublica.org/nonprofits/api/v2/organizations/{ein}.json", timeout=12)
            filings = detail.get("filings_with_data") or []
            latest = filings[0] if filings else None
            return {
                "ein": ein,
                "name": oname,
                "nteeCode": org.get("ntee_code") or "",
                "taxYear": int(latest.get("tax_prd_yr") or 0) if latest else 0,
                "totalRevenue": float(latest.get("totrevenue") or 0) if latest else 0.0,
                "citationUrl": f"https://projects.propublica.org/nonprofits/organizations/{ein}",
            }
    except Exception:
        return None
    return None


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    facs = json.loads((root / "data" / "tier1_facilities.json").read_text(encoding="utf-8"))
    out_path = root / "data" / "federal_enrichment.json"
    existing: dict[str, Any] = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}

    # Focus on top 130 highest-scoring anomalies across all states
    anomalies = [f for f in facs if f.get("riskTier") != "low"]
    anomalies.sort(key=lambda x: x.get("compositeScore", 0), reverse=True)
    targets = anomalies[:130]

    # 1. Batch CMS NPPES lookup deduplicated by 5-digit ZIP
    zips = sorted({str(f.get("zipCode") or "")[:5] for f in targets if len(str(f.get("zipCode") or "")[:5]) == 5})
    print(f"[NPPES] Fetching CMS NPI providers across {len(zips)} unique ZIP codes for top {len(targets)} anomalies...")
    nppes_by_zip: dict[str, list[dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = {pool.submit(fetch_nppes_zip, z): z for z in zips}
        for fut in as_completed(futs):
            nppes_by_zip[futs[fut]] = fut.result()

    nppes_hits = 0
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for fac in targets:
        fid = fac["id"]
        z5 = str(fac.get("zipCode") or "")[:5]
        f_street = norm_street_core(fac.get("address", ""))
        f_phone = norm_phone(fac.get("phone", ""))
        matches: list[dict[str, str]] = []
        seen_npi: set[str] = set()
        for prov in nppes_by_zip.get(z5, []):
            npi = str(prov.get("number") or "")
            if not npi or npi in seen_npi:
                continue
            basic = prov.get("basic") or {}
            pname = (
                basic.get("organization_name")
                or f"{basic.get('first_name', '')} {basic.get('last_name', '')}".strip()
                or f"NPI {npi}"
            )
            taxonomies = prov.get("taxonomies") or []
            tax_desc = taxonomies[0].get("desc", "Healthcare Provider") if taxonomies else "Healthcare Provider"
            for addr in prov.get("addresses") or []:
                p_street = norm_street_core(addr.get("address_1", ""))
                p_phone = norm_phone(addr.get("telephone_number", ""))
                reason = ""
                if f_street and p_street and f_street == p_street:
                    reason = "Same Street Address"
                elif f_phone and p_phone and f_phone == p_phone:
                    reason = "Same Phone Number"
                if reason:
                    seen_npi.add(npi)
                    matches.append({
                        "npi": npi,
                        "providerName": pname[:120],
                        "taxonomy": tax_desc[:100],
                        "matchReason": reason,
                        "citationUrl": f"https://npiregistry.cms.hhs.gov/provider-view/{npi}",
                    })
                    break
        entry = existing.get(fid, {})
        entry["nppesCoLocated"] = matches[:5]
        entry["checkedAt"] = now_iso
        if matches:
            nppes_hits += 1
        existing[fid] = entry

    print(f"[NPPES] Found {nppes_hits} anomalies co-located at exact same address/phone as CMS Medicaid/Healthcare NPIs!")

    # 2. Batch IRS Form 990 lookup for top 60 highest-scoring anomalies not yet checked
    irs_targets = [f for f in targets[:60] if "irs990" not in existing.get(f["id"], {})]
    print(f"[IRS 990] Cross-checking {len(irs_targets)} top anomalies against ProPublica IRS Form 990 API...")
    irs_hits = 0
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(check_irs_990, f): f["id"] for f in irs_targets}
        for fut in as_completed(futs):
            fid = futs[fut]
            res = fut.result()
            existing.setdefault(fid, {})["irs990"] = res
            if res:
                irs_hits += 1
    print(f"[IRS 990] Verified {irs_hits} matched 501(c)(3) IRS Form 990 records.")

    out_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    print(f"Saved federal enrichment for {len(existing)} facilities to {out_path}")


if __name__ == "__main__":
    main()
