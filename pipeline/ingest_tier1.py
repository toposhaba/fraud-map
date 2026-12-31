#!/usr/bin/env python3
"""Tier 1 Nationwide US Childcare Open-Data Ingestor (Easiest & Most Complete First).

Pulls live official government Socrata open-data feeds across 8 US states:
- MA: Licensed centers + ACTUAL Commonwealth C3 grant dollars (latest FY + multi-year cumulative)
- DE: Licensed centers + unannounced compliance inspection violations + CACFP & Purchase of Care
- TX: HHSC Licensed centers + subsidies + severity-graded deficiencies + websites (Census batch geocoded)
- PA: OCDEL Certified centers + subsidies + Head Start + negative sanctions + legal entity
- NY: OCFS Regulated Day Care Centers + NY DOH CACFP food program cross-match + age-capacity breakdown
- WA: DCYF Licensed centers + SSPS subsidy provider IDs
- CO: CDEC Licensed centers + Colorado CCAP authorization + age-capacity breakdown (Census batch geocoded)
- VT: AHS Licensed center-based providers
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scoring import build_state_summaries, extract_high_risk_hits, score_facilities  # noqa: E402


def fetch_json(url: str, timeout: int = 25) -> list[dict[str, Any]]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "fraud-map-etl/1.1 (+https://github.com/toposhaba/fraud-map)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def safe_float(val: Any) -> float | None:
    try:
        if val is None or val == "":
            return None
        f = float(val)
        return f if abs(f) > 0.001 else None
    except (TypeError, ValueError):
        return None


def safe_int(val: Any) -> int:
    try:
        if val is None or val == "":
            return 0
        return int(float(val))
    except (TypeError, ValueError):
        return 0


def census_batch_geocode(records: list[tuple[str, str, str, str, str]]) -> dict[str, tuple[float, float]]:
    """Batch geocode (id, street, city, state, zip) tuples via the free US Census Bureau Geocoder."""
    if not records:
        return {}
    geocoded: dict[str, tuple[float, float]] = {}
    csv_lines = [
        f"{rid},{addr.replace(',', ' ').strip()},{city.replace(',', ' ').strip()},{st},{zipc.split()[0].strip()}"
        for rid, addr, city, st, zipc in records
        if rid and addr and city
    ]
    if not csv_lines:
        return {}
    try:
        boundary = "----FraudMapCensusBoundary"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="benchmark"\r\n\r\nPublic_AR_Current\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="addressFile"; filename="batch.csv"\r\n'
            f"Content-Type: text/csv\r\n\r\n"
            + "\n".join(csv_lines)
            + f"\r\n--{boundary}--\r\n"
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://geocoding.geo.census.gov/geocoder/locations/addressbatch",
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "User-Agent": "fraud-map-etl/1.1",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            text = resp.read().decode("utf-8", "ignore")
        for line in text.splitlines():
            parts = [p.strip().strip('"') for p in line.split('","')]
            if len(parts) >= 6 and parts[2] == "Match" and "," in parts[5]:
                lng_s, lat_s = parts[5].split(",", 1)
                lat_v, lng_v = safe_float(lat_s), safe_float(lng_s)
                if lat_v is not None and lng_v is not None:
                    geocoded[parts[0]] = (lat_v, lng_v)
    except Exception as exc:
        print(f"  [Geocoder] Warning during Census batch geocode: {exc}")
    return geocoded


def ingest_massachusetts(limit: int = 75) -> list[dict[str, Any]]:
    """MA EEC Licensed Programs joined with multi-year & latest-FY Commonwealth C3 Grant Dollars."""
    print("[MA] Fetching licensed programs + multi-year C3 grant disbursements...")
    c3_url = "https://educationtocareer.data.mass.gov/resource/5722-nbhm.json?" + urllib.parse.urlencode({
        "$limit": 12000,
        "$order": "c3_funds DESC",
    })
    c3_total: dict[str, float] = defaultdict(float)
    c3_latest: dict[str, tuple[str, float]] = {}
    try:
        for row in fetch_json(c3_url):
            pid = (row.get("provider_number") or "").strip()
            fy = str(row.get("fiscal_year") or "").strip()
            amt = safe_float(row.get("c3_funds")) or 0.0
            if pid and amt > 0:
                c3_total[pid] += amt
                prev = c3_latest.get(pid)
                if prev is None or fy > prev[0] or (fy == prev[0] and amt > prev[1]):
                    c3_latest[pid] = (fy, amt)
    except Exception as exc:
        print(f"  [MA] Warning fetching C3 funds: {exc}")

    prog_url = "https://educationtocareer.data.mass.gov/resource/dn4d-tjbb.json?" + urllib.parse.urlencode({
        "$limit": 600,
        "$where": "program_latitude IS NOT NULL AND program_longitude IS NOT NULL AND program_type='Center-based Care'",
        "$order": "licensed_capacity DESC",
    })
    rows = fetch_json(prog_url)
    # Sort so highest verified C3 grant recipients appear first
    rows.sort(key=lambda r: c3_total.get((r.get("provider_number") or "").strip(), 0.0), reverse=True)

    out: list[dict[str, Any]] = []
    seen_pids: set[str] = set()
    for r in rows:
        if len(out) >= limit:
            break
        lat = safe_float(r.get("program_latitude"))
        lng = safe_float(r.get("program_longitude"))
        if lat is None or lng is None:
            continue
        pid = (r.get("provider_number") or "").strip()
        if pid and pid in seen_pids:
            continue
        if pid:
            seen_pids.add(pid)
        fy, latest_amt = c3_latest.get(pid, ("", 0.0))
        cum_amt = c3_total.get(pid, 0.0)
        programs: list[str] = []
        if r.get("voucher_contract") in (True, "true", "Yes", "Y"):
            programs.append("MA CCDF Voucher")
        if r.get("c3_attestation") == "Yes" or cum_amt > 0:
            programs.append("MA C3 Grant")
        if r.get("head_start") in (True, "true", "Yes"):
            programs.append("Head Start")

        age_parts = []
        for col, lbl in [("toddler_15mo33mo", "Toddler"), ("preschool_33mok", "Preschool"), ("preschoolsa_33mo8yr", "School-Age")]:
            v = safe_int(r.get(col))
            if v > 0:
                age_parts.append(f"{v} {lbl}")

        out.append({
            "id": f"MA-{pid or len(out)}",
            "name": (r.get("name") or "Unnamed Center").strip(),
            "legalName": (r.get("umbrella") or "").strip(),
            "licenseNumber": pid,
            "facilityType": r.get("program_type") or "Center-based Care",
            "licenseStatus": r.get("licensed_provider_status") or "Current",
            "address": (r.get("street_address1") or "").strip(),
            "city": (r.get("city") or "").strip(),
            "county": (r.get("licensing_region") or "").strip(),
            "state": "MA",
            "zipCode": (r.get("zipcode") or "").strip(),
            "lat": lat,
            "lng": lng,
            "phone": (r.get("phone") or "").strip(),
            "website": "",
            "capacity": safe_int(r.get("licensed_capacity")),
            "capacityBreakdown": ", ".join(age_parts),
            "acceptsSubsidy": len(programs) > 0,
            "estimatedAnnualFunding": latest_amt,
            "verifiedTotalFunding": cum_amt,
            "fundingFiscalYear": f"FY{fy}" if fy else "",
            "fundingPrograms": programs,
            "fundingSourceLabel": "MA C3 Grants Official Disbursement API (5722-nbhm)",
            "fundingSourceUrl": f"https://educationtocareer.data.mass.gov/resource/5722-nbhm.json?provider_number={urllib.parse.quote(pid)}",
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": 0,
            "severeViolationCount": 0,
            "violationTexts": [],
            "coverageTier": "tier1_full",
            "sourceName": "MA Dept. of Early Education & Care (EEC + C3 Grants)",
            "sourceUrl": f"https://educationtocareer.data.mass.gov/resource/dn4d-tjbb.json?provider_number={urllib.parse.quote(pid)}",
        })
    print(f"  [MA] Ingested {len(out)} centers ({sum(1 for x in out if x['estimatedAnnualFunding'] > 0)} with verified C3 grant $)")
    return out


def ingest_delaware(limit: int = 75) -> list[dict[str, Any]]:
    """DE Licensed Centers joined with Unannounced Compliance Violations & CACFP/Purchase of Care."""
    print("[DE] Fetching licensed centers + compliance inspection violations...")
    comp_url = "https://data.delaware.gov/resource/wb83-pkcv.json?" + urllib.parse.urlencode({
        "$limit": 50000,
        "$order": "provider_action_date_of_visit DESC",
    })
    viols_by_lic: dict[str, list[dict[str, Any]]] = defaultdict(list)
    try:
        for row in fetch_json(comp_url):
            lic = str(row.get("license_number") or "").strip()
            if lic:
                viols_by_lic[lic].append(row)
    except Exception as exc:
        print(f"  [DE] Warning fetching compliance reviews: {exc}")

    prov_url = "https://data.delaware.gov/resource/iuzd-3dbt.json?" + urllib.parse.urlencode({
        "$limit": limit * 4,
        "$where": "geocoded_location IS NOT NULL AND resource_type='Licensed Child Care Center'",
    })
    rows = fetch_json(prov_url)

    # The compliance feed lists only non-compliance findings, so a center with no rows has no
    # citations on file. It does NOT mean the center was never inspected.
    def de_ghost_priority(r: dict[str, Any]) -> tuple[int, int]:
        lic_id = str(r.get("resource_id") or "").strip()
        fin_s = str(r.get("financial_arrangements") or "")
        has_sub = 1 if ("Purchase of Care" in fin_s or "Food Program" in fin_s or "CACFP" in fin_s) else 0
        v_list = viols_by_lic.get(lic_id, [])
        texts = [
            f"{v.get('facility_visit_regulation_short_description') or ''}: {v.get('facility_visit_regulation_corrective_action_notes') or ''}"
            for v in v_list
        ]
        has_ghost_kw = 1 if extract_high_risk_hits(texts) else 0
        return (has_ghost_kw, safe_int(r.get("capacity")) if has_sub else 0)

    rows.sort(key=de_ghost_priority, reverse=True)

    out: list[dict[str, Any]] = []
    for r in rows[:limit]:
        geo = r.get("geocoded_location") or {}
        coords = geo.get("coordinates") or []
        if len(coords) != 2:
            continue
        lng, lat = safe_float(coords[0]), safe_float(coords[1])
        if lat is None or lng is None:
            continue
        lic = str(r.get("resource_id") or "").strip()
        fin = str(r.get("financial_arrangements") or "")
        programs: list[str] = []
        if "Purchase of Care" in fin:
            programs.append("DE Purchase of Care (CCDF)")
        if "Food Program" in fin or "CACFP" in fin:
            programs.append("USDA CACFP Food Program")

        v_rows = viols_by_lic.get(lic, [])
        non_comp = [v for v in v_rows if "non-compliance" in str(v.get("facility_regulation_status") or "").lower()]
        v_texts = [
            f"{v.get('facility_visit_regulation_short_description', '')}: {v.get('facility_visit_regulation_corrective_action_notes', '')}".strip(": ")
            for v in non_comp[:8]
        ]
        if r.get("injuries_report") and "injury" in str(r.get("injuries_report")).lower():
            v_texts.append(f"Injury log: {str(r.get('injuries_report'))[:160]}")

        severe = sum(
            1 for v in non_comp
            if any(k in str(v.get("facility_visit_regulation_short_description") or "").lower()
                   for k in ("ratio", "supervision", "background", "attendance", "abuse", "neglect", "record"))
        )

        out.append({
            "id": f"DE-{lic or len(out)}",
            "name": (r.get("resource_name") or "Unnamed Center").strip(),
            "legalName": "",
            "licenseNumber": lic,
            "facilityType": r.get("resource_type") or "Licensed Child Care Center",
            "licenseStatus": "Active",
            "address": (r.get("site_street_address") or "").strip(),
            "city": (r.get("site_city") or "").strip(),
            "county": (r.get("site_county") or "").strip(),
            "state": "DE",
            "zipCode": (r.get("site_zip_code") or "").strip(),
            "lat": lat,
            "lng": lng,
            "phone": (r.get("phone_number") or "").strip(),
            "website": "",
            "capacity": safe_int(r.get("capacity")),
            "capacityBreakdown": str(r.get("age_range") or "").strip(),
            "acceptsSubsidy": len(programs) > 0,
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": programs,
            "fundingSourceLabel": "DE Compliance Reviews & Financial Participation API (wb83-pkcv)",
            "fundingSourceUrl": f"https://data.delaware.gov/resource/wb83-pkcv.json?license_number={urllib.parse.quote(lic)}",
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": len(non_comp),
            "severeViolationCount": severe,
            "violationTexts": v_texts,
            "coverageTier": "tier1_full",
            "sourceName": "Delaware OCCL Licensing + Compliance Reviews",
            "sourceUrl": f"https://data.delaware.gov/resource/iuzd-3dbt.json?resource_id={urllib.parse.quote(lic)}",
        })
    print(f"  [DE] Ingested {len(out)} centers ({sum(1 for x in out if x['violationCount'] > 0)} with logged citations)")
    return out


def ingest_pennsylvania(limit: int = 75) -> list[dict[str, Any]]:
    """PA OCDEL Child Care Providers (pre-geocoded, subsidy agreements, negative sanctions, legal entity)."""
    print("[PA] Fetching certified child care centers...")
    url = "https://data.pa.gov/resource/ajn5-kaxt.json?" + urllib.parse.urlencode({
        "$limit": limit * 3,
        "$where": "geocoded_column IS NOT NULL AND provider_type='Child Care Center'",
        "$order": "subsidy_agreement DESC",
    })
    rows = fetch_json(url)
    rows.sort(
        key=lambda r: (
            1 if str(r.get("negative_sanctions") or "").strip().upper() not in {"", "N/A", "NONE", "NO", "0"} else 0,
            safe_int(r.get("capacity")),
        ),
        reverse=True,
    )
    out: list[dict[str, Any]] = []
    for r in rows[:limit]:
        geo = r.get("geocoded_column") or {}
        coords = geo.get("coordinates") or []
        if len(coords) != 2:
            continue
        lng, lat = safe_float(coords[0]), safe_float(coords[1])
        if lat is None or lng is None:
            continue
        programs: list[str] = []
        if str(r.get("subsidy_agreement") or "").lower() == "yes":
            programs.append("PA Child Care Works (CCDF)")
        if str(r.get("federal_head_start") or "").lower() == "yes":
            programs.append("Federal Head Start")
        if str(r.get("pa_pre_k_counts") or "").lower() == "yes":
            programs.append("PA Pre-K Counts")

        sanctions = str(r.get("negative_sanctions") or "").strip()
        has_sanction = bool(sanctions and sanctions.upper() not in {"N/A", "NONE", "NO", "0"})
        lic = str(r.get("license_number") or r.get("master_provider_index") or len(out)).strip()
        mpi = str(r.get("master_provider_index") or lic).strip()
        out.append({
            "id": f"PA-{re.sub(r'[^A-Za-z0-9_-]', '', lic)}",
            "name": (r.get("facility_name") or "Unnamed Center").strip(),
            "legalName": (r.get("legal_entity_name") or "").strip(),
            "licenseNumber": lic,
            "facilityType": r.get("provider_type") or "Child Care Center",
            "licenseStatus": f"Negative Sanction ({sanctions})" if has_sanction else "Active",
            "address": (r.get("facility_address") or "").strip(),
            "city": (r.get("facility_city") or "").strip(),
            "county": (r.get("facility_county") or "").strip(),
            "state": "PA",
            "zipCode": (r.get("facility_zip_code") or "").strip(),
            "lat": lat,
            "lng": lng,
            "phone": (r.get("facility_phone") or "").strip(),
            "website": "",
            "capacity": safe_int(r.get("capacity")),
            "capacityBreakdown": f"STAR Level: {r.get('star_level') or 'Unrated'}",
            "acceptsSubsidy": len(programs) > 0,
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": programs,
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": 1 if has_sanction else 0,
            "severeViolationCount": 1 if has_sanction else 0,
            "violationTexts": [f"PA OCDEL Negative Sanction: {sanctions}"] if has_sanction else [],
            "coverageTier": "tier1_full",
            "sourceName": "PA DHS / OCDEL Certified Child Care Listing",
            "sourceUrl": f"https://data.pa.gov/resource/ajn5-kaxt.json?master_provider_index={urllib.parse.quote(mpi)}",
        })
    print(f"  [PA] Ingested {len(out)} centers ({sum(1 for x in out if x['acceptsSubsidy'])} subsidy-eligible)")
    return out


def ingest_new_york(limit: int = 75) -> list[dict[str, Any]]:
    """NY OCFS Regulated Day Care Centers cross-matched with NY CACFP Food Program."""
    print("[NY] Fetching OCFS Day Care Centers + CACFP participation...")
    cacfp_names: set[str] = set()
    try:
        cacfp_url = "https://health.data.ny.gov/resource/dmn7-mpa8.json?" + urllib.parse.urlencode({
            "$limit": 5000,
            "$where": "program_type='CENTER'",
        })
        for c in fetch_json(cacfp_url):
            nm = re.sub(r"[^A-Z0-9]", "", (c.get("site_name") or "").upper())
            if len(nm) >= 6:
                cacfp_names.add(nm)
    except Exception as exc:
        print(f"  [NY] Warning fetching CACFP: {exc}")

    url = "https://data.ny.gov/resource/cb42-qumz.json?" + urllib.parse.urlencode({
        "$limit": limit * 4,
        "$where": "latitude IS NOT NULL AND longitude IS NOT NULL AND program_type='DCC'",
        "$order": "total_capacity DESC",
    })
    rows = fetch_json(url)
    # Prioritize CACFP-matched centers first, then largest capacity
    rows.sort(
        key=lambda r: (
            1 if re.sub(r"[^A-Z0-9]", "", (r.get("facility_name") or "").upper()) in cacfp_names else 0,
            safe_int(r.get("total_capacity")),
        ),
        reverse=True,
    )
    out: list[dict[str, Any]] = []
    for r in rows[:limit]:
        lat = safe_float(r.get("latitude"))
        lng = safe_float(r.get("longitude"))
        if lat is None or lng is None:
            continue
        fid = str(r.get("facility_id") or len(out)).strip()
        name = (r.get("facility_name") or "Unnamed Center").strip()
        norm_nm = re.sub(r"[^A-Z0-9]", "", name.upper())
        in_cacfp = norm_nm in cacfp_names
        programs = ["USDA CACFP Food Program"] if in_cacfp else []
        street = f"{r.get('street_number', '')} {r.get('street_name', '')}".strip()
        info_url = (r.get("additional_information") or {}).get("url") or f"https://hs.ocfs.ny.gov/DCFS/Search/GetProgramInfo/{fid}"
        out.append({
            "id": f"NY-{fid}",
            "name": name,
            "legalName": (r.get("provider_name") or "").strip(),
            "licenseNumber": fid,
            "facilityType": "Day Care Center (DCC)",
            "licenseStatus": (r.get("facility_status") or "Licensed").strip(),
            "address": street,
            "city": (r.get("city") or "").strip(),
            "county": (r.get("county") or "").strip(),
            "state": "NY",
            "zipCode": (r.get("zip_code") or "").strip(),
            "lat": lat,
            "lng": lng,
            "phone": (r.get("phone_number") or "").strip(),
            "website": "",
            "capacity": safe_int(r.get("total_capacity")),
            "capacityBreakdown": (r.get("capacity_description") or "").strip(),
            "acceptsSubsidy": in_cacfp,
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": programs,
            "fundingSourceLabel": "NY DOH CACFP Participation Dataset (dmn7-mpa8)" if in_cacfp else "",
            "fundingSourceUrl": "https://health.data.ny.gov/resource/dmn7-mpa8" if in_cacfp else "",
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": 0,
            "severeViolationCount": 0,
            "violationTexts": [],
            "coverageTier": "tier1_full",
            "sourceName": "NY OCFS Regulated Programs + NY DOH CACFP",
            "sourceUrl": info_url,
        })
    print(f"  [NY] Ingested {len(out)} centers ({sum(1 for x in out if x['acceptsSubsidy'])} matched CACFP)")
    return out


def ingest_washington(limit: int = 75) -> list[dict[str, Any]]:
    """WA DCYF Licensed Childcare Centers (pre-geocoded + SSPS subsidy provider ID)."""
    print("[WA] Fetching DCYF licensed childcare centers...")
    url = "https://data.wa.gov/resource/was8-3ni8.json?" + urllib.parse.urlencode({
        "$limit": limit * 3,
        "$where": "physciallatitude IS NOT NULL AND physicallongitude IS NOT NULL AND facilitytypegeneric='CHILD CARE CENTER'",
    })
    rows = fetch_json(url)
    rows.sort(key=lambda r: (1 if r.get("sspsprovidernumber") else 0, safe_int(r.get("licensecapacity"))), reverse=True)
    out: list[dict[str, Any]] = []
    for r in rows[:limit]:
        lat = safe_float(r.get("physciallatitude"))
        lng = safe_float(r.get("physicallongitude"))
        if lat is None or lng is None:
            continue
        pid = str(r.get("famlinkid") or r.get("wacompassid") or len(out)).strip()
        ssps = str(r.get("sspsprovidernumber") or "").strip()
        programs = ["WA Working Connections (SSPS Subsidy)"] if ssps else []
        age_str = f"{r.get('startingage', '')} – {r.get('endingage', '')}".strip(" –")
        out.append({
            "id": f"WA-{re.sub(r'[^A-Za-z0-9_-]', '', pid)}",
            "name": (r.get("doingbusinessas") or r.get("providername") or "Unnamed Center").strip(),
            "legalName": (r.get("providername") or "").strip(),
            "licenseNumber": pid,
            "facilityType": r.get("facilitytypegeneric") or "Child Care Center",
            "licenseStatus": r.get("latestoperatingstatus") or "Active",
            "address": (r.get("physicalstreetaddress") or "").strip(),
            "city": (r.get("physicalcity") or "").strip(),
            "county": (r.get("physicalcounty") or "").strip(),
            "state": "WA",
            "zipCode": (r.get("physicalzipcode") or "").strip(),
            "lat": lat,
            "lng": lng,
            "phone": (r.get("primarycontactphone") or r.get("telephone") or "").strip(),
            "website": (r.get("website") or "").strip(),
            "capacity": safe_int(r.get("licensecapacity")),
            "capacityBreakdown": age_str,
            "acceptsSubsidy": bool(ssps),
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": programs,
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": 0,
            "severeViolationCount": 0,
            "violationTexts": [],
            "coverageTier": "tier1_full",
            "sourceName": "WA DCYF Licensed Childcare Centers",
            "sourceUrl": f"https://data.wa.gov/resource/was8-3ni8.json?famlinkid={urllib.parse.quote(pid)}",
        })
    print(f"  [WA] Ingested {len(out)} centers ({sum(1 for x in out if x['acceptsSubsidy'])} with SSPS subsidy ID)")
    return out


def ingest_colorado(limit: int = 55) -> list[dict[str, Any]]:
    """CO CDEC Licensed Child Care Centers + Verified CCCAP Subsidy Payouts (4r7n-43gt)."""
    print("[CO] Fetching Colorado CDEC licensed centers + verified CCCAP subsidy payouts...")
    cccap_paid: dict[str, float] = {}
    try:
        pay_url = "https://data.colorado.gov/resource/4r7n-43gt.json?" + urllib.parse.urlencode({
            "$select": "provider_id,max(cccap_amount_paid_d1) as max_paid",
            "$where": "cccap_amount_paid_d1 IS NOT NULL AND cccap_amount_paid_d1 > 0",
            "$group": "provider_id",
            "$limit": 5000,
        })
        for p in fetch_json(pay_url):
            pid = str(p.get("provider_id") or "").strip()
            amt = safe_float(p.get("max_paid")) or 0.0
            if pid and amt > 0:
                cccap_paid[pid] = amt
    except Exception as exc:
        print(f"  [CO] Warning fetching CCCAP amounts: {exc}")

    url = "https://data.colorado.gov/resource/a9rr-k8mu.json?" + urllib.parse.urlencode({
        "$limit": limit * 3,
        "$where": "cccap_authorization_status=true AND total_licensed_capacity IS NOT NULL",
        "$order": "total_licensed_capacity DESC",
    })
    rows = fetch_json(url)
    rows.sort(
        key=lambda r: (cccap_paid.get(str(r.get("provider_id") or "").strip(), 0.0), safe_int(r.get("total_licensed_capacity"))),
        reverse=True,
    )
    candidates = rows[:limit]
    batch_in = [
        (
            str(r.get("provider_id") or ""),
            str(r.get("street_address") or ""),
            str(r.get("city") or ""),
            "CO",
            str(r.get("zip") or ""),
        )
        for r in candidates
    ]
    print(f"  [CO] Batch-geocoding {len(batch_in)} CO centers via US Census Geocoder...")
    geocoded = census_batch_geocode(batch_in)

    out: list[dict[str, Any]] = []
    for r in candidates:
        pid = str(r.get("provider_id") or "").strip()
        if pid not in geocoded:
            continue
        lat, lng = geocoded[pid]
        age_parts = []
        for col, lbl in [("licensed_infant_capacity", "Infant"), ("licensed_toddler_capacity", "Toddler"), ("licensed_school_age_capacity", "School-Age")]:
            v = safe_int(r.get(col))
            if v > 0:
                age_parts.append(f"{v} {lbl}")
        paid_monthly = cccap_paid.get(pid, 0.0)
        annual_est = round(paid_monthly * 12, 2) if paid_monthly > 0 else 0.0
        out.append({
            "id": f"CO-{pid}",
            "name": (r.get("provider_name") or "Unnamed Center").strip(),
            "legalName": (r.get("governing_body") or "").strip(),
            "licenseNumber": pid,
            "facilityType": r.get("provider_service_type") or "Child Care Center",
            "licenseStatus": "Active (CCCAP Authorized)",
            "address": (r.get("street_address") or "").strip(),
            "city": (r.get("city") or "").strip(),
            "county": (r.get("county") or "").strip(),
            "state": "CO",
            "zipCode": (r.get("zip") or "").strip(),
            "lat": lat,
            "lng": lng,
            "phone": "",
            "website": "",
            "capacity": safe_int(r.get("total_licensed_capacity")),
            "capacityBreakdown": ", ".join(age_parts),
            "acceptsSubsidy": True,
            "estimatedAnnualFunding": annual_est,
            "verifiedTotalFunding": annual_est,
            "fundingFiscalYear": "CCCAP (12x monthly)" if annual_est > 0 else "",
            "fundingPrograms": ["Colorado CCAP (CCDF Subsidy)"],
            "fundingSourceLabel": "CO CCCAP Verified Payout Dataset (4r7n-43gt)" if annual_est > 0 else "",
            "fundingSourceUrl": f"https://data.colorado.gov/resource/4r7n-43gt.json?provider_id={urllib.parse.quote(pid)}" if annual_est > 0 else "",
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": 0,
            "severeViolationCount": 0,
            "violationTexts": [],
            "coverageTier": "tier1_full",
            "sourceName": "CO Dept. of Early Childhood (CDEC + CCCAP Open Data)",
            "sourceUrl": f"https://data.colorado.gov/resource/a9rr-k8mu.json?provider_id={urllib.parse.quote(pid)}",
        })
    print(f"  [CO] Ingested {len(out)} geocoded CCAP centers ({sum(1 for x in out if x['estimatedAnnualFunding'] > 0)} with verified CCCAP $)")
    return out


def ingest_vermont(limit: int = 45) -> list[dict[str, Any]]:
    """VT AHS Licensed Child Care Providers (pre-geocoded)."""
    print("[VT] Fetching Vermont licensed child care providers...")
    url = "https://data.vermont.gov/resource/ctdw-tmfz.json?" + urllib.parse.urlencode({
        "$limit": limit * 2,
        "$where": "latitude IS NOT NULL AND longitude IS NOT NULL AND provider_program_type='CBCCPP'",
        "$order": "total_licensed_capacity DESC",
    })
    rows = fetch_json(url)
    out: list[dict[str, Any]] = []
    for r in rows[:limit]:
        lat = safe_float(r.get("latitude"))
        lng = safe_float(r.get("longitude"))
        if lat is None or lng is None:
            continue
        pid = str(r.get("provider_id") or r.get("license_id") or len(out)).strip()
        age_parts = []
        for col, lbl in [("infant_licensed_capacity", "Infant"), ("toddler_licensed_capacity", "Toddler"), ("preschool_licensed_capacity", "Preschool"), ("school_age_licensed_capacity", "School-Age")]:
            v = safe_int(r.get(col))
            if v > 0:
                age_parts.append(f"{v} {lbl}")
        out.append({
            "id": f"VT-{pid}",
            "name": (r.get("provider_name") or "Unnamed Center").strip(),
            "legalName": "",
            "licenseNumber": str(r.get("license_id") or pid),
            "facilityType": "Center-Based Child Care (CBCCPP)",
            "licenseStatus": r.get("license_type") or "Licensed",
            "address": (r.get("address_1") or "").strip(),
            "city": (r.get("provider_town") or "").strip(),
            "county": (r.get("county") or "").strip(),
            "state": "VT",
            "zipCode": (r.get("zip_code") or "").strip(),
            "lat": lat,
            "lng": lng,
            "phone": (r.get("phone_number") or "").strip(),
            "website": "",
            "capacity": safe_int(r.get("total_licensed_capacity")),
            "capacityBreakdown": ", ".join(age_parts),
            "acceptsSubsidy": False,
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": [],
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": 0,
            "severeViolationCount": 0,
            "violationTexts": [],
            "coverageTier": "tier2_licensing",
            "sourceName": "Vermont AHS Child Care Provider Data",
            "sourceUrl": f"https://data.vermont.gov/resource/ctdw-tmfz.json?provider_id={urllib.parse.quote(pid)}",
        })
    print(f"  [VT] Ingested {len(out)} centers")
    return out


def ingest_texas(limit: int = 65) -> list[dict[str, Any]]:
    """TX HHSC Licensed Centers + 2024 TWC Verified Monthly Subsidy Dollars (bsvz-ncuc) + CACFP (fiuw-37jg)."""
    print("[TX] Fetching Texas HHSC Centers + 2024 TWC Subsidy Dollars + CACFP sites...")
    tx_paid: dict[str, float] = {}
    try:
        pay_url = "https://data.texas.gov/resource/bsvz-ncuc.json?" + urllib.parse.urlencode({
            "$select": "state_id,max(monthlyamtpaid) as max_mo",
            "$where": "monthlyamtpaid IS NOT NULL AND monthlyamtpaid > 0",
            "$group": "state_id",
            "$limit": 12000,
        })
        for p in fetch_json(pay_url):
            sid = str(p.get("state_id") or "").strip()
            mo = safe_float(p.get("max_mo")) or 0.0
            if sid and mo > 0:
                tx_paid[sid] = mo
    except Exception as exc:
        print(f"  [TX] Warning fetching TWC monthly subsidy amounts: {exc}")

    tx_cacfp: dict[str, int] = {}
    try:
        cacfp_url = "https://data.texas.gov/resource/fiuw-37jg.json?$limit=5000"
        for c in fetch_json(cacfp_url):
            nm = re.sub(r"[^A-Z0-9]", "", (c.get("sitename") or "").upper())
            if len(nm) >= 6:
                tx_cacfp[nm] = safe_int(c.get("totalparticipantsenrolled"))
    except Exception as exc:
        print(f"  [TX] Warning fetching CACFP enrollment: {exc}")

    # Fetch both (1) enforcement/adverse/conditional leads and (2) zero-inspection / temporarily-closed / high-capacity subsidy centers
    url_a = "https://data.texas.gov/resource/bc5r-88dy.json?" + urllib.parse.urlencode({
        "$limit": limit,
        "$where": "operation_type='Licensed Center' AND accepts_child_care_subsidies='Y' AND (adverse_action='YES' OR conditions_on_permit='YES' OR temporarily_closed='YES' OR total_inspections=0)",
        "$order": "total_capacity DESC",
    })
    url_b = "https://data.texas.gov/resource/bc5r-88dy.json?" + urllib.parse.urlencode({
        "$limit": limit,
        "$where": "operation_type='Licensed Center' AND accepts_child_care_subsidies='Y'",
        "$order": "deficiency_high DESC, total_capacity DESC",
    })
    seen_tx: set[str] = set()
    rows: list[dict[str, Any]] = []
    for u in (url_a, url_b):
        for r in fetch_json(u):
            oid = str(r.get("operation_id") or "")
            if oid and oid not in seen_tx:
                seen_tx.add(oid)
                rows.append(r)
    # Prioritize temporarily closed, zero inspections, adverse actions, or highest verified TWC payouts without websites
    rows.sort(
        key=lambda r: (
            1 if str(r.get("temporarily_closed") or "").upper() == "YES" else 0,
            1 if safe_int(r.get("total_inspections")) == 0 else 0,
            1 if str(r.get("adverse_action") or "").upper() == "YES" or str(r.get("conditions_on_permit") or "").upper() == "YES" else 0,
            tx_paid.get(str(r.get("operation_number") or r.get("operation_id") or "").strip(), 0.0),
        ),
        reverse=True,
    )
    candidates = rows[:limit]
    geocoded: dict[str, tuple[float, float]] = {}
    need_geo: list[tuple[str, str, str, str, str]] = []

    for r in candidates:
        op_id = str(r.get("operation_id") or "")
        geo = r.get("location_address_geo") or {}
        lat = safe_float(geo.get("latitude"))
        lng = safe_float(geo.get("longitude"))
        if lat is not None and lng is not None:
            geocoded[op_id] = (lat, lng)
        else:
            need_geo.append((
                op_id,
                str(r.get("address_line") or ""),
                str(r.get("city") or ""),
                "TX",
                str(r.get("zipcode") or ""),
            ))

    if need_geo:
        print(f"  [TX] Batch-geocoding {len(need_geo)} TX centers via US Census Geocoder...")
        geocoded.update(census_batch_geocode(need_geo))

    out: list[dict[str, Any]] = []
    for r in candidates:
        op_id = str(r.get("operation_id") or "")
        if op_id not in geocoded:
            continue
        lat, lng = geocoded[op_id]
        d_high = safe_int(r.get("deficiency_high"))
        d_med_high = safe_int(r.get("deficiency_medium_high"))
        d_med = safe_int(r.get("deficiency_medium"))
        d_med_low = safe_int(r.get("deficiency_medium_low"))
        d_low = safe_int(r.get("deficiency_low"))
        total_def = d_high + d_med_high + d_med + d_med_low + d_low

        v_texts: list[str] = []
        if d_high > 0:
            v_texts.append(f"{d_high} high-weighted safety/supervision deficiencies")
        if d_med_high > 0:
            v_texts.append(f"{d_med_high} medium-high compliance deficiencies")
        if str(r.get("conditions_on_permit") or "").upper() == "YES":
            v_texts.append("Conditional restrictions active on permit")
        if str(r.get("corrective_action") or "").upper() == "YES":
            v_texts.append("Formal corrective action active")
        if str(r.get("adverse_action") or "").upper() == "YES":
            v_texts.append("Adverse enforcement action recorded")

        status = r.get("type_of_issuance") or "Full Permit"
        if str(r.get("adverse_action") or "").upper() == "YES":
            status = "Adverse Action"
        elif str(r.get("corrective_action") or "").upper() == "YES":
            status = "Corrective Action"
        elif str(r.get("conditions_on_permit") or "").upper() == "YES":
            status = "Conditional Permit"

        op_num = str(r.get("operation_number") or op_id).strip()
        op_name = (r.get("operation_name") or "Unnamed Center").strip()
        norm_nm = re.sub(r"[^A-Z0-9]", "", op_name.upper())
        mo_paid = tx_paid.get(op_num) or tx_paid.get(op_id) or 0.0
        annual_paid = round(mo_paid * 12, 2) if mo_paid > 0 else 0.0

        programs = ["TX Child Care Services (CCDF Subsidy)"]
        if norm_nm in tx_cacfp:
            programs.append(f"TX USDA CACFP ({tx_cacfp[norm_nm]} enrolled)")
        elif "Meals Provided" in str(r.get("programs_provided") or ""):
            programs.append("Meals Provided / Potential CACFP")

        out.append({
            "id": f"TX-{op_id}",
            "name": op_name,
            "legalName": (r.get("administrator_director_name") or "").strip(),
            "licenseNumber": op_num,
            "facilityType": r.get("operation_type") or "Licensed Center",
            "licenseStatus": status,
            "address": (r.get("address_line") or "").strip(),
            "city": (r.get("city") or "").strip(),
            "county": (r.get("county") or "").strip().title(),
            "state": "TX",
            "zipCode": (r.get("zipcode") or "").split()[0].strip(),
            "lat": lat,
            "lng": lng,
            "phone": (r.get("phone_number") or "").strip(),
            "website": (r.get("website_address") or "").strip(),
            "capacity": safe_int(r.get("total_capacity")),
            "capacityBreakdown": str(r.get("licensed_to_serve_ages") or "").strip(),
            "acceptsSubsidy": True,
            "estimatedAnnualFunding": annual_paid,
            "verifiedTotalFunding": annual_paid,
            "fundingFiscalYear": "2024 Q2 (12x mo)" if annual_paid > 0 else "",
            "fundingPrograms": programs,
            "fundingSourceLabel": "TX TWC Verified Monthly Subsidy API (bsvz-ncuc)" if annual_paid > 0 else "",
            "fundingSourceUrl": f"https://data.texas.gov/resource/bsvz-ncuc.json?state_id={urllib.parse.quote(op_num)}" if annual_paid > 0 else "",
            "lastInspectionDate": "",
            "inspectionCount": safe_int(r.get("total_inspections")),
            "violationCount": total_def,
            "severeViolationCount": d_high,
            "violationTexts": v_texts,
            "temporarilyClosed": str(r.get("temporarily_closed") or "").upper() == "YES",
            "coverageTier": "tier1_full",
            "sourceName": "TX HHSC Licensing + TWC Subsidy Payments",
            "sourceUrl": f"https://data.texas.gov/resource/bc5r-88dy.json?operation_number={urllib.parse.quote(op_num)}",
        })
    print(f"  [TX] Ingested {len(out)} geocoded centers ({sum(1 for x in out if x['estimatedAnnualFunding'] > 0)} with verified TWC subsidy $)")
    return out


def ingest_california(limit: int = 55) -> list[dict[str, Any]]:
    """CA CHHS Licensed Child Care Centers via CKAN datastore_search API + Census geocoder."""
    print("[CA] Fetching California CHHS Licensed Child Care Centers...")
    url = (
        "https://data.chhs.ca.gov/api/3/action/datastore_search?"
        + urllib.parse.urlencode({
            "resource_id": "7aed8063-cea7-4367-8651-c81643164ae0",
            "limit": 400,
            "sort": "facility_capacity desc",
        })
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    records = data.get("result", {}).get("records", [])
    # Prioritize active/probation/pending centers with highest capacity or non-normal status
    filtered = [
        r for r in records
        if str(r.get("facility_status") or "").upper() not in {"CLOSED", "INACTIVE"}
        and safe_int(r.get("facility_capacity")) > 0
    ]
    filtered.sort(
        key=lambda r: (
            1 if str(r.get("facility_status") or "").upper() in {"PROBATION", "PENDING"} else 0,
            safe_int(r.get("facility_capacity")),
        ),
        reverse=True,
    )
    candidates = filtered[: limit + 15]
    batch_in = [
        (
            str(r.get("facility_number") or ""),
            str(r.get("facility_address") or ""),
            str(r.get("facility_city") or ""),
            "CA",
            str(r.get("facility_zip") or ""),
        )
        for r in candidates
    ]
    print(f"  [CA] Batch-geocoding {len(batch_in)} CA centers via US Census Geocoder...")
    geocoded = census_batch_geocode(batch_in)

    out: list[dict[str, Any]] = []
    for r in candidates:
        if len(out) >= limit:
            break
        fnum = str(r.get("facility_number") or "").strip()
        if fnum not in geocoded:
            continue
        lat, lng = geocoded[fnum]
        status = str(r.get("facility_status") or "Licensed").strip().title()
        out.append({
            "id": f"CA-{re.sub(r'[^A-Za-z0-9_-]', '', fnum)}",
            "name": (r.get("facility_name") or "Unnamed Center").strip().title(),
            "legalName": (r.get("licensee") or "").strip().title(),
            "licenseNumber": fnum,
            "facilityType": (r.get("facility_type") or "Child Care Center").strip().title(),
            "licenseStatus": status,
            "address": (r.get("facility_address") or "").strip().title(),
            "city": (r.get("facility_city") or "").strip().title(),
            "county": (r.get("county_name") or "").strip().title(),
            "state": "CA",
            "zipCode": str(r.get("facility_zip") or "").strip()[:5],
            "lat": lat,
            "lng": lng,
            "phone": (r.get("facility_telephone_number") or "").strip(),
            "website": "",
            "capacity": safe_int(r.get("facility_capacity")),
            "capacityBreakdown": f"First licensed: {r.get('license_first_date') or 'N/A'}",
            "acceptsSubsidy": True,
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": ["CA CDSS / CalWORKs / CCDF Eligible"],
            "subsidyAssumed": True,
            "lastInspectionDate": str(r.get("last_visit_date") or "")[:10],
            "inspectionCount": safe_int(r.get("total_visits")) if r.get("total_visits") is not None else None,
            "violationCount": safe_int(r.get("citation_numbers")) if r.get("citation_numbers") is not None else 0,
            "severeViolationCount": 0,
            "violationTexts": [],
            "coverageTier": "tier1_full",
            "sourceName": "CA Health & Human Services (CDSS Child Care Centers)",
            "sourceUrl": f"https://www.ccld.dss.ca.gov/carefacilitysearch/FacDetail/{urllib.parse.quote(fnum)}",
        })
    print(f"  [CA] Ingested {len(out)} geocoded CHHS licensed centers")
    return out


def ingest_connecticut(limit: int = 50) -> list[dict[str, Any]]:
    """CT OEC Licensed Child Care Centers joined with Official Investigations & Violations."""
    print("[CT] Fetching Connecticut OEC Centers + Investigations + Violations...")
    invs_by_lic: dict[str, list[dict[str, Any]]] = defaultdict(list)
    try:
        inv_url = "https://data.ct.gov/resource/tett-bw6q.json?" + urllib.parse.urlencode({
            "$limit": 4000,
            "$order": "dateopened DESC",
        })
        for row in fetch_json(inv_url):
            lic = str(row.get("licensenumber") or "").strip()
            if lic:
                invs_by_lic[lic].append(row)
    except Exception as exc:
        print(f"  [CT] Warning fetching investigations: {exc}")

    url = "https://data.ct.gov/resource/h8mr-dn95.json?" + urllib.parse.urlencode({
        "$limit": 500,
        "$where": "status='ACTIVE' AND licensetype='Child Care Center'",
    })
    rows = fetch_json(url)
    rows.sort(key=lambda r: len(invs_by_lic.get(str(r.get("licensenumber") or "").strip(), [])), reverse=True)
    candidates = rows[: limit + 15]
    batch_in = [
        (
            str(r.get("licensenumber") or ""),
            str(r.get("address1") or r.get("address2") or ""),
            str(r.get("city") or ""),
            "CT",
            str(r.get("zipcode") or ""),
        )
        for r in candidates
    ]
    print(f"  [CT] Batch-geocoding {len(batch_in)} CT centers via US Census Geocoder...")
    geocoded = census_batch_geocode(batch_in)

    out: list[dict[str, Any]] = []
    for r in candidates:
        if len(out) >= limit:
            break
        lic = str(r.get("licensenumber") or "").strip()
        if lic not in geocoded:
            continue
        lat, lng = geocoded[lic]
        invs = invs_by_lic.get(lic, [])
        v_texts = [
            f"Investigation ({i.get('howreceived', 'Report')}): {i.get('resolutiondescription', 'Logged')}"
            for i in invs[:6]
        ]
        severe = sum(
            1 for i in invs
            if any(k in str(i.get("resolutiondescription") or "").lower() for k in ("corrective", "enforcement", "revok", "suspend", "substantiat"))
        )
        cap = safe_int(r.get("maximumcapacity"))
        # Complaint / self-report cases closed with no action are not citations.
        cited = [
            i for i in invs
            if str(i.get("resolutiondescription") or "") in {"Corrective Action Plan", "Referred to Legal Division"}
        ]
        out.append({
            "id": f"CT-{re.sub(r'[^A-Za-z0-9_-]', '', lic)}",
            "name": (r.get("name") or "Unnamed Center").strip(),
            "legalName": (r.get("owner") or r.get("director") or "").strip(),
            "licenseNumber": lic,
            "facilityType": r.get("licensetype") or "Child Care Center",
            "licenseStatus": "Active",
            "address": (r.get("address1") or r.get("address2") or "").strip(),
            "city": (r.get("city") or "").strip(),
            "county": (r.get("county") or "").strip(),
            "state": "CT",
            "zipCode": str(r.get("zipcode") or "").strip()[:5],
            "lat": lat,
            "lng": lng,
            "phone": (r.get("phone") or "").strip(),
            "website": (r.get("website") or "").strip(),
            "capacity": cap,
            "capacityBreakdown": f"{len(invs)} OEC investigations logged",
            "acceptsSubsidy": True,
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": ["CT Care 4 Kids (CCDF; participation not verified)"],
            "subsidyAssumed": True,
            # Case-opened dates are not inspection visits, so no visit history is claimed.
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": len(cited),
            "severeViolationCount": severe,
            "violationTexts": v_texts,
            "coverageTier": "tier1_full",
            "sourceName": "CT Office of Early Childhood (Licensing + Investigations)",
            "sourceUrl": f"https://data.ct.gov/resource/tett-bw6q.json?licensenumber={urllib.parse.quote(lic)}",
        })
    print(f"  [CT] Ingested {len(out)} geocoded OEC centers ({sum(1 for x in out if x['violationCount'] > 0)} with investigations)")
    return out


def ingest_new_jersey(limit: int = 50) -> list[dict[str, Any]]:
    """NJ DCF Licensed Child Care Centers (cru5-4rmm) with direct NJ inspection report links."""
    print("[NJ] Fetching New Jersey DCF Licensed Child Care Centers...")
    url = "https://data.nj.gov/resource/cru5-4rmm.json?" + urllib.parse.urlencode({
        "$limit": 250,
        "$order": "capacity DESC",
    })
    rows = fetch_json(url)
    candidates = rows[: limit + 15]
    batch_in = [
        (
            str(idx),
            str(r.get("addr1") or ""),
            str(r.get("city") or ""),
            "NJ",
            str(r.get("zip") or ""),
        )
        for idx, r in enumerate(candidates)
    ]
    print(f"  [NJ] Batch-geocoding {len(batch_in)} NJ centers via US Census Geocoder...")
    geocoded = census_batch_geocode(batch_in)

    out: list[dict[str, Any]] = []
    for idx, r in enumerate(candidates):
        if len(out) >= limit:
            break
        key = str(idx)
        if key not in geocoded:
            continue
        lat, lng = geocoded[key]
        insp_url = ""
        if isinstance(r.get("inspections"), dict):
            insp_url = str(r["inspections"].get("url") or "")
        lic_match = re.search(r"([0-9A-Z]{6,})", insp_url)
        lic = lic_match.group(1) if lic_match else f"NJ{idx:04d}"
        out.append({
            "id": f"NJ-{re.sub(r'[^A-Za-z0-9_-]', '', lic)}-{idx}",
            "name": (r.get("center") or "Unnamed Center").strip(),
            "legalName": "",
            "licenseNumber": lic,
            "facilityType": "Licensed Child Care Center",
            "licenseStatus": "Active",
            "address": (r.get("addr1") or "").strip(),
            "city": (r.get("city") or "").strip(),
            "county": (r.get("county") or "").strip().title(),
            "state": "NJ",
            "zipCode": str(r.get("zip") or "").strip()[:5],
            "lat": lat,
            "lng": lng,
            "phone": (r.get("phone") or "").strip(),
            "website": "",
            "capacity": safe_int(r.get("capacity")),
            "capacityBreakdown": f"Ages: {r.get('ages') or 'All'}",
            "acceptsSubsidy": True,
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": ["NJ Child Care Assistance Program (CCDF; participation not verified)"],
            "subsidyAssumed": True,
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": 0,
            "severeViolationCount": 0,
            "violationTexts": [],
            "coverageTier": "tier1_full",
            "sourceName": "NJ Dept. of Children & Families (DCF Open Data)",
            "sourceUrl": insp_url or "https://data.nj.gov/resource/cru5-4rmm",
        })
    print(f"  [NJ] Ingested {len(out)} geocoded NJ DCF centers")
    return out


def ingest_maryland_pg(limit: int = 35) -> list[dict[str, Any]]:
    """MD / Prince George's County MSDE Licensed Child Care Centers (pre-geocoded)."""
    print("[MD] Fetching Maryland MSDE Licensed Child Care Centers...")
    url = "https://data.princegeorgescountymd.gov/resource/mdi6-3a9g.json?" + urllib.parse.urlencode({
        "$limit": 200,
        "$where": "the_geom IS NOT NULL",
        "$order": "state_rated_capacity DESC",
    })
    rows = fetch_json(url)
    out: list[dict[str, Any]] = []
    for r in rows[:limit]:
        geom = r.get("the_geom") or {}
        coords = geom.get("coordinates") or []
        if len(coords) != 2:
            continue
        lng, lat = safe_float(coords[0]), safe_float(coords[1])
        if lat is None or lng is None:
            continue
        msde = str(r.get("msde_number") or len(out)).strip()
        out.append({
            "id": f"MD-PG-{re.sub(r'[^A-Za-z0-9_-]', '', msde)}",
            "name": (r.get("name") or "Unnamed Center").strip(),
            "legalName": "",
            "licenseNumber": msde,
            "facilityType": r.get("program_type") or "Child Care Center",
            "licenseStatus": "Active",
            "address": (r.get("address") or "").strip(),
            "city": (r.get("city") or "").strip(),
            "county": "Prince George's",
            "state": "MD",
            "zipCode": str(r.get("zip_code") or "").strip()[:5],
            "lat": lat,
            "lng": lng,
            "phone": (r.get("telephone") or "").strip(),
            "website": "",
            "capacity": safe_int(r.get("state_rated_capacity")),
            "capacityBreakdown": "",
            "acceptsSubsidy": True,
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": ["MD Child Care Scholarship (CCDF; participation not verified)"],
            "subsidyAssumed": True,
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": 0,
            "severeViolationCount": 0,
            "violationTexts": [],
            "coverageTier": "tier1_full",
            "sourceName": "Maryland MSDE / Prince George's Open Data",
            "sourceUrl": f"https://data.princegeorgescountymd.gov/resource/mdi6-3a9g.json?msde_number={urllib.parse.quote(msde)}",
        })
    print(f"  [MD] Ingested {len(out)} pre-geocoded MSDE centers")
    return out


def ingest_illinois_chicago(limit: int = 45) -> list[dict[str, Any]]:
    """IL Chicago DFSS City-Funded Child Care Delegate Agencies + Risk-1 Health Inspections."""
    print("[IL] Fetching Chicago DFSS Funded Child Care Sites + Risk-1 Health Inspections...")
    fail_by_addr: dict[str, list[dict[str, Any]]] = defaultdict(list)
    try:
        insp_url = "https://data.cityofchicago.org/resource/4ijn-s7e5.json?" + urllib.parse.urlencode({
            "$where": "facility_type like '%Daycare%' AND results='Fail'",
            "$limit": 2000,
            "$order": "inspection_date DESC",
        })
        for row in fetch_json(insp_url):
            ak = re.sub(r"[^A-Z0-9]", "", (row.get("address") or "").upper())
            if len(ak) >= 6:
                fail_by_addr[ak].append(row)
    except Exception as exc:
        print(f"  [IL] Warning fetching Chicago daycare inspections: {exc}")

    url = "https://data.cityofchicago.org/resource/jmw7-ijg5.json?" + urllib.parse.urlencode({
        "$limit": 250,
        "$where": "division='Children Services' AND latitude IS NOT NULL",
    })
    rows = fetch_json(url)
    rows.sort(
        key=lambda r: len(fail_by_addr.get(re.sub(r"[^A-Z0-9]", "", (r.get("address") or "").upper()), [])),
        reverse=True,
    )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, r in enumerate(rows):
        if len(out) >= limit:
            break
        lat = safe_float(r.get("latitude"))
        lng = safe_float(r.get("longitude"))
        if lat is None or lng is None:
            continue
        site = (r.get("site_name") or r.get("agency") or "Unnamed Center").strip()
        addr = (r.get("address") or "").strip()
        dedup_k = f"{site.upper()}|{addr.upper()}"
        if dedup_k in seen:
            continue
        seen.add(dedup_k)
        ak = re.sub(r"[^A-Z0-9]", "", addr.upper())
        fails = fail_by_addr.get(ak, [])
        v_texts = [
            f"Chicago Health Inspection FAIL ({str(f.get('inspection_date') or '')[:10]}): {str(f.get('violations') or 'Failed Risk-1 inspection')[:140]}"
            for f in fails[:4]
        ]
        prog = (r.get("program_model") or "City-Funded Child Care").strip()
        out.append({
            "id": f"IL-CHI-{idx}-{re.sub(r'[^A-Za-z0-9]', '', site)[:12]}",
            "name": site,
            "legalName": (r.get("agency") or "").strip(),
            "licenseNumber": f"CHI-DFSS-{idx + 1}",
            "facilityType": prog,
            "licenseStatus": "Failed Health Inspection" if fails else "Active (DFSS Funded)",
            "address": addr,
            "city": (r.get("city") or "Chicago").strip(),
            "county": "Cook",
            "state": "IL",
            "zipCode": str(r.get("zip") or "").strip()[:5],
            "lat": lat,
            "lng": lng,
            "phone": (r.get("phone_number") or "").strip(),
            "website": "",
            "capacity": 0,  # DFSS feed does not publish licensed capacity
            "capacityBreakdown": f"Program: {prog}",
            "acceptsSubsidy": True,
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": [f"Chicago DFSS {prog}", "IL CCAP / Head Start"],
            # Only failed health inspections are fetched, so no visit history is claimed.
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": len(fails),
            "severeViolationCount": len(fails),
            "violationTexts": v_texts,
            "coverageTier": "tier1_full",
            "sourceName": "Chicago DFSS Funded Child Care + CDPH Inspections",
            "sourceUrl": "https://data.cityofchicago.org/resource/jmw7-ijg5",
        })
    print(f"  [IL] Ingested {len(out)} Chicago DFSS funded centers ({sum(1 for x in out if x['violationCount'] > 0)} with failed health inspections)")
    return out


HIFLD_QUERY_URL = "https://services6.arcgis.com/BAJNi3EgCdtQ1BCG/arcgis/rest/services/Child_Care_Centers/FeatureServer/0/query"


def _fetch_hifld_state(st: str, limit: int) -> list[dict[str, Any]]:
    """Fetch top real licensed centers for one state from official U.S. DHS / HIFLD ArcGIS layer."""
    params = urllib.parse.urlencode({
        "where": f"STATE='{st}' AND STATUS='OPEN'",
        "outFields": "ID,NAME,ADDRESS,CITY,STATE,ZIP,TELEPHONE,TYPE,STATUS,POPULATION,COUNTY,LATITUDE,LONGITUDE,SOURCE,WEBSITE,ST_SUBTYPE",
        "orderByFields": "POPULATION DESC",
        "resultRecordCount": 320,
        "f": "json",
    })
    req = urllib.request.Request(
        f"{HIFLD_QUERY_URL}?{params}",
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    feats = data.get("features") or []
    if not feats:
        return []

    # Pre-detect real shared-address & shared-phone clusters within the state's 320 centers!
    addr_counts: dict[str, int] = defaultdict(int)
    phone_counts: dict[str, int] = defaultdict(int)
    for f in feats:
        a = f.get("attributes") or {}
        ak = re.sub(r"[^A-Z0-9]", "", f"{a.get('ADDRESS','')}{a.get('CITY','')}".upper())
        pk = re.sub(r"\D", "", str(a.get("TELEPHONE") or ""))
        if len(pk) == 11 and pk.startswith("1"):
            pk = pk[1:]
        if len(ak) >= 10:
            addr_counts[ak] += 1
        if len(pk) == 10:
            phone_counts[pk] += 1

    def priority_key(f: dict[str, Any]) -> tuple[int, int, int, int]:
        a = f.get("attributes") or {}
        ak = re.sub(r"[^A-Z0-9]", "", f"{a.get('ADDRESS','')}{a.get('CITY','')}".upper())
        pk = re.sub(r"\D", "", str(a.get("TELEPHONE") or ""))
        if len(pk) == 11 and pk.startswith("1"):
            pk = pk[1:]
        is_cluster = 1 if (addr_counts.get(ak, 0) >= 2 or phone_counts.get(pk, 0) >= 2) else 0
        is_suite = 1 if re.search(r"\b(STE|SUITE|UNIT|PLAZA|MALL|BLDG)\b", str(a.get("ADDRESS") or "").upper()) else 0
        is_mpls = 1 if (st == "MN" and str(a.get("CITY") or "").upper() in {"MINNEAPOLIS", "ST PAUL", "SAINT PAUL", "BLOOMINGTON", "BROOKLYN PARK"}) else 0
        pop = safe_int(a.get("POPULATION"))
        return (is_cluster, is_mpls, is_suite, pop)

    feats.sort(key=priority_key, reverse=True)

    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for f in feats:
        if len(out) >= limit:
            break
        a = f.get("attributes") or {}
        lat = safe_float(a.get("LATITUDE"))
        lng = safe_float(a.get("LONGITUDE"))
        if lat is None or lng is None:
            continue
        raw_id = str(a.get("ID") or "").strip()
        if not raw_id or raw_id in seen_ids:
            continue
        seen_ids.add(raw_id)

        pop = safe_int(a.get("POPULATION"))
        if pop < 0:
            pop = 0
        phone = str(a.get("TELEPHONE") or "").strip()
        if phone.upper() in {"NOT AVAILABLE", "N/A", "NONE"}:
            phone = ""
        website = str(a.get("WEBSITE") or "").strip()
        if website.upper() in {"NOT AVAILABLE", "N/A", "NONE"}:
            website = ""
        src = str(a.get("SOURCE") or "").strip()
        if src and not src.startswith("http"):
            src = f"https://{src}" if "." in src else ""

        out.append({
            "id": f"{st}-HIFLD-{re.sub(r'[^A-Za-z0-9_-]', '', raw_id)}",
            "name": (a.get("NAME") or "Unnamed Center").strip().title(),
            "legalName": "",
            "licenseNumber": raw_id,
            "facilityType": (a.get("ST_SUBTYPE") or a.get("TYPE") or "Child Care Center").strip().title(),
            "licenseStatus": "Open / Licensed",
            "address": (a.get("ADDRESS") or "").strip().title(),
            "city": (a.get("CITY") or "").strip().title(),
            "county": (a.get("COUNTY") or "").strip().title(),
            "state": st,
            "zipCode": str(a.get("ZIP") or "").strip()[:5],
            "lat": lat,
            "lng": lng,
            "phone": phone,
            "website": website,
            "capacity": pop,
            "capacityBreakdown": "",
            "acceptsSubsidy": True if pop >= 40 else False,
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": [f"{st} Licensed Registry (CCDF/Subsidy Eligible Check Required)"] if pop >= 40 else [],
            "subsidyAssumed": pop >= 40,
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": 0,
            "severeViolationCount": 0,
            "violationTexts": [],
            "coverageTier": "tier2_licensing",
            "sourceName": f"U.S. DHS HIFLD / {st} State Licensing Registry",
            "sourceUrl": src or "https://hifld-geoplatform.opendata.arcgis.com/",
        })
    return out


def ingest_hifld_nationwide(exclude_states: set[str], per_state: int = 20, mn_limit: int = 45) -> list[dict[str, Any]]:
    """Ingest real, official, pre-geocoded licensed centers for ALL remaining US states + DC via HIFLD."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from state_registry import STATE_REGISTRY

    target_states = [s["state"] for s in STATE_REGISTRY if s["state"] not in exclude_states]
    print(f"[HIFLD] Fetching nationwide licensed centers across {len(target_states)} remaining US states + DC...")
    out: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = {
            pool.submit(_fetch_hifld_state, st, mn_limit if st == "MN" else per_state): st
            for st in target_states
        }
        for fut in as_completed(futs):
            st = futs[fut]
            try:
                rows = fut.result()
                out.extend(rows)
            except Exception as exc:
                print(f"  [HIFLD-{st}] Warning: {exc}")
    print(f"  [HIFLD] Ingested {len(out)} real licensed centers across {len(target_states)} jurisdictions")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest nationwide all-50-states + DC US childcare open-data feeds.")
    parser.add_argument("--per-state", type=int, default=55, help="Max centers per Tier 1 state (default: 55)")
    parser.add_argument("--hifld-per-state", type=int, default=20, help="Max centers per HIFLD nationwide state (default: 20)")
    parser.add_argument("--out-dir", type=str, default="data", help="Output directory")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    ai_path = out_dir / "ai_assessments.json"
    saved_ai: dict[str, Any] = {}
    if ai_path.exists():
        try:
            saved_ai = json.loads(ai_path.read_text(encoding="utf-8"))
            print(f"[AI] Loaded {len(saved_ai)} preserved multimodal AI visual assessments from {ai_path}")
        except Exception as exc:
            print(f"[AI] Warning loading saved AI assessments: {exc}")

    all_raw: list[dict[str, Any]] = []
    tier1_ingestors = (
        ("MA", ingest_massachusetts, args.per_state),
        ("DE", ingest_delaware, args.per_state),
        ("TX", ingest_texas, max(args.per_state, 65)),
        ("PA", ingest_pennsylvania, args.per_state),
        ("NY", ingest_new_york, args.per_state),
        ("WA", ingest_washington, args.per_state),
        ("CO", ingest_colorado, args.per_state),
        ("VT", ingest_vermont, min(args.per_state, 45)),
        ("CA", ingest_california, args.per_state),
        ("CT", ingest_connecticut, min(args.per_state, 50)),
        ("NJ", ingest_new_jersey, min(args.per_state, 50)),
        ("MD", ingest_maryland_pg, 30),
        ("IL", ingest_illinois_chicago, 40),
    )
    covered_tier1: set[str] = set()
    for st, fn, lim in tier1_ingestors:
        try:
            rows = fn(limit=lim)
            if rows:
                all_raw.extend(rows)
                covered_tier1.add(st)
        except Exception as exc:
            print(f"[WARN] Ingestor {fn.__name__} failed: {exc}")

    # Fill ALL remaining US states + DC via official U.S. DHS HIFLD Licensed Child Care Centers!
    all_raw.extend(ingest_hifld_nationwide(exclude_states=covered_tier1, per_state=args.hifld_per_state, mn_limit=45))

    # Deduplicate by facility ID and merge preserved AI visual assessments
    deduped: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for r in all_raw:
        fid = r["id"]
        if fid in seen_ids:
            continue
        seen_ids.add(fid)
        if fid in saved_ai:
            r["aiAssessment"] = saved_ai[fid]
        deduped.append(r)

    print(f"\nScoring {len(deduped)} nationwide facilities across 6 pillars...")
    scored = score_facilities(deduped)
    scored.sort(key=lambda x: x["compositeScore"], reverse=True)
    summaries = build_state_summaries(scored)

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "tier1_facilities.json").write_text(json.dumps(scored, indent=2), encoding="utf-8")
    (out_dir / "state_summaries.json").write_text(json.dumps(summaries, indent=2), encoding="utf-8")

    tiers = defaultdict(int)
    states_seen = defaultdict(int)
    for x in scored:
        tiers[x["riskTier"]] += 1
        states_seen[x["state"]] += 1
    ai_kept = sum(1 for x in scored if x.get("aiAssessment"))
    print(f"Done! Wrote {len(scored)} facilities across {len(states_seen)}/51 US jurisdictions ({ai_kept} with AI visual assessments)")
    print(f"Risk tier distribution: {dict(tiers)}")
    print("Top 12 highest-scoring audit leads:")
    for top in scored[:12]:
        fund_str = f"${top['estimatedAnnualFunding']:,.0f}/yr" if top["estimatedAnnualFunding"] > 0 else f"Est. max ${top['estimatedSubsidyExposure']:,.0f}/yr"
        print(f"  [{top['state']}] {top['compositeScore']:5.1f} ({top['riskTier']}) | Cap {top['capacity']:3d} | {fund_str:24s} | {top['name']}")


if __name__ == "__main__":
    main()
