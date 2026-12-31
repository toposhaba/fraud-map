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
from scoring import build_state_summaries, score_facilities  # noqa: E402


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
        "$limit": 6000,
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
        "$limit": limit * 3,
        "$where": "geocoded_location IS NOT NULL AND resource_type='Licensed Child Care Center'",
    })
    rows = fetch_json(prov_url)
    # Prioritize centers with the highest logged citations + capacity
    rows.sort(key=lambda r: (len(viols_by_lic.get(str(r.get("resource_id") or "").strip(), [])), safe_int(r.get("capacity"))), reverse=True)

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
        visit_dates = sorted(
            {str(v.get("provider_action_date_of_visit") or "")[:10] for v in v_rows if v.get("provider_action_date_of_visit")},
            reverse=True,
        )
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
            "lastInspectionDate": visit_dates[0] if visit_dates else "",
            "inspectionCount": len(visit_dates),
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
            "violationCount": 3 if has_sanction else 0,
            "severeViolationCount": 2 if has_sanction else 0,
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


def ingest_colorado(limit: int = 75) -> list[dict[str, Any]]:
    """CO CDEC Licensed Child Care Centers (Colorado CCAP authorization + Census batch geocoder)."""
    print("[CO] Fetching Colorado CDEC licensed centers (CCAP authorized)...")
    url = "https://data.colorado.gov/resource/a9rr-k8mu.json?" + urllib.parse.urlencode({
        "$limit": limit * 2,
        "$where": "cccap_authorization_status=true AND total_licensed_capacity IS NOT NULL",
        "$order": "total_licensed_capacity DESC",
    })
    rows = fetch_json(url)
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
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": ["Colorado CCAP (CCDF Subsidy)"],
            "lastInspectionDate": "",
            "inspectionCount": None,
            "violationCount": 0,
            "severeViolationCount": 0,
            "violationTexts": [],
            "coverageTier": "tier1_full",
            "sourceName": "CO Dept. of Early Childhood (CDEC Open Data)",
            "sourceUrl": f"https://data.colorado.gov/resource/a9rr-k8mu.json?provider_id={urllib.parse.quote(pid)}",
        })
    print(f"  [CO] Ingested {len(out)} geocoded CCAP centers")
    return out


def ingest_vermont(limit: int = 60) -> list[dict[str, Any]]:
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


def ingest_texas(limit: int = 75) -> list[dict[str, Any]]:
    """TX HHSC Licensed Centers (subsidies, severity-graded deficiencies, inspections, websites)."""
    print("[TX] Fetching Texas HHSC Licensed Centers (subsidies + deficiencies)...")
    url = "https://data.texas.gov/resource/bc5r-88dy.json?" + urllib.parse.urlencode({
        "$limit": limit * 2,
        "$where": "operation_type='Licensed Center' AND accepts_child_care_subsidies='Y'",
        "$order": "deficiency_high DESC, total_capacity DESC",
    })
    rows = fetch_json(url)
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

        programs = ["TX Child Care Services (CCDF Subsidy)"]
        if "Meals Provided" in str(r.get("programs_provided") or ""):
            programs.append("Meals Provided / Potential CACFP")

        op_num = str(r.get("operation_number") or op_id)
        out.append({
            "id": f"TX-{op_id}",
            "name": (r.get("operation_name") or "Unnamed Center").strip(),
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
            "estimatedAnnualFunding": 0.0,
            "fundingPrograms": programs,
            "lastInspectionDate": "",
            "inspectionCount": safe_int(r.get("total_inspections")),
            "violationCount": total_def,
            "severeViolationCount": d_high,
            "violationTexts": v_texts,
            "temporarilyClosed": str(r.get("temporarily_closed") or "").upper() == "YES",
            "coverageTier": "tier1_full",
            "sourceName": "TX HHSC Child Care Regulation Open Data",
            "sourceUrl": f"https://data.texas.gov/resource/bc5r-88dy.json?operation_number={urllib.parse.quote(op_num)}",
        })
    print(f"  [TX] Ingested {len(out)} geocoded subsidy-eligible centers")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest Tier 1 US childcare open-data feeds.")
    parser.add_argument("--per-state", type=int, default=75, help="Max centers per Tier 1 state (default: 75)")
    parser.add_argument("--out-dir", type=str, default="data", help="Output directory")
    args = parser.parse_args()

    all_raw: list[dict[str, Any]] = []
    for fn in (
        ingest_massachusetts,
        ingest_delaware,
        ingest_texas,
        ingest_pennsylvania,
        ingest_new_york,
        ingest_washington,
        ingest_colorado,
        ingest_vermont,
    ):
        try:
            all_raw.extend(fn(limit=args.per_state))
        except Exception as exc:
            print(f"[WARN] Ingestor {fn.__name__} failed: {exc}")

    print(f"\nScoring {len(all_raw)} nationwide facilities across 6 pillars...")
    scored = score_facilities(all_raw)
    scored.sort(key=lambda x: x["compositeScore"], reverse=True)
    summaries = build_state_summaries(scored)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "tier1_facilities.json").write_text(json.dumps(scored, indent=2), encoding="utf-8")
    (out_dir / "state_summaries.json").write_text(json.dumps(summaries, indent=2), encoding="utf-8")

    tiers = defaultdict(int)
    states_seen = defaultdict(int)
    for x in scored:
        tiers[x["riskTier"]] += 1
        states_seen[x["state"]] += 1
    print(f"Done! Wrote {len(scored)} facilities across {len(states_seen)} states ({dict(states_seen)})")
    print(f"Risk tier distribution: {dict(tiers)}")
    print("Top 10 highest-scoring audit leads:")
    for top in scored[:10]:
        fund_str = f"${top['estimatedAnnualFunding']:,.0f}/yr" if top["estimatedAnnualFunding"] > 0 else f"Est. max ${top['estimatedSubsidyExposure']:,.0f}/yr"
        print(f"  [{top['state']}] {top['compositeScore']:5.1f} ({top['riskTier']}) | Cap {top['capacity']:3d} | {fund_str:22s} | {top['name']}")


if __name__ == "__main__":
    main()
