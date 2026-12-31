"""Explainable 6-pillar anomaly scoring & entity clustering engine for Phase 1 Daycare Oversight.

Calibrated against Minneapolis / Minnesota CCAP & CACFP audit findings (OLA 2019/2026,
HHS-OIG A-05-24-00001) and generalized across all 50 US states + DC.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from state_registry import STATE_MAP, STATE_REGISTRY

DEFAULT_WEIGHTS = {
    "funding": 0.25,
    "compliance": 0.20,
    "clustering": 0.20,
    "physical": 0.15,
    "digital": 0.10,
    "crosscheck": 0.10,
}

STREET_SUFFIXES = {
    "STREET": "ST", "AVENUE": "AVE", "BOULEVARD": "BLVD", "ROAD": "RD",
    "DRIVE": "DR", "LANE": "LN", "COURT": "CT", "PLACE": "PL",
    "PARKWAY": "PKWY", "CIRCLE": "CIR", "HIGHWAY": "HWY", "TERRACE": "TER",
    "SUITE": "STE", "APARTMENT": "APT", "BUILDING": "BLDG", "NORTH": "N",
    "SOUTH": "S", "EAST": "E", "WEST": "W",
}

HIGH_RISK_VIOLATION_KEYWORDS = [
    ("attendance", "Attendance / sign-in documentation deficiency"),
    ("no records", "Missing child or enrollment records"),
    ("missing", "Missing required child/staff documentation"),
    ("background", "Background check / clearance deficiency"),
    ("ratio", "Staff-to-child ratio / supervision violation"),
    ("supervision", "Supervision or safety oversight citation"),
    ("conditional", "Conditional or probationary license action"),
    ("revok", "License revocation / suspension action"),
    ("sanction", "Formal negative regulatory sanction"),
    ("adverse", "Adverse regulatory enforcement action"),
    ("corrective", "Formal corrective action plan"),
    ("maltreatment", "Maltreatment / abuse / neglect finding"),
    ("injury", "Reported facility injury incident"),
    ("not operating", "Site reported not operating / no children present"),
]


def normalize_address(street: str, city: str = "", state: str = "", zip_code: str = "") -> str:
    """Normalize street address for accurate co-location clustering."""
    raw = f"{street or ''} {city or ''} {state or ''} {(zip_code or '')[:5]}".upper()
    raw = re.sub(r"[.,#]", " ", raw)
    tokens = [STREET_SUFFIXES.get(tok, tok) for tok in raw.split() if tok]
    # Strip unit/suite suffix for building-level matching while keeping street number + name + city + state
    return " ".join(tokens)


def normalize_building_address(street: str, city: str = "", state: str = "") -> str:
    """Building-level normalized address (strips suite/apt numbers) to catch multi-entity buildings."""
    s = re.sub(r"\b(STE|SUITE|APT|UNIT|FL|FLOOR|RM|ROOM|#)\s*[A-Z0-9-]+\b", "", (street or "").upper())
    return normalize_address(s, city, state, "")


def normalize_phone(phone: str | None) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) == 10 else ""


def extract_high_risk_hits(texts: list[str]) -> list[str]:
    joined = " ".join(t.lower() for t in texts if t)
    hits: list[str] = []
    for kw, label in HIGH_RISK_VIOLATION_KEYWORDS:
        if kw in joined and label not in hits:
            hits.append(label)
    return hits


def months_since(date_str: str | None) -> float | None:
    if not date_str:
        return None
    cleaned = date_str.strip()[:10]
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            dt = datetime.strptime(cleaned, fmt).replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            return max(0.0, (now - dt).days / 30.4375)
        except ValueError:
            continue
    return None


def score_facilities(facilities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compute cross-facility graph clusters and transparent 6-pillar scores."""
    # 1. Build address, phone, and umbrella/legal-entity cluster indices
    by_building: dict[str, list[str]] = defaultdict(list)
    by_phone: dict[str, list[str]] = defaultdict(list)
    by_legal: dict[str, list[str]] = defaultdict(list)

    for fac in facilities:
        fac["normalizedAddress"] = normalize_address(
            fac.get("address", ""), fac.get("city", ""), fac.get("state", ""), fac.get("zipCode", "")
        )
        b_key = normalize_building_address(fac.get("address", ""), fac.get("city", ""), fac.get("state", ""))
        fac["_buildingKey"] = b_key
        if b_key and len(b_key) >= 10:
            by_building[b_key].append(fac["id"])

        p_key = normalize_phone(fac.get("phone"))
        fac["_normPhone"] = p_key
        if p_key:
            by_phone[p_key].append(fac["id"])

        legal = (fac.get("legalName") or "").strip().upper()
        if legal and len(legal) >= 4 and legal not in {"N/A", "NONE", "UNKNOWN"}:
            by_legal[f"{fac.get('state','')}:{legal}"].append(fac["id"])

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 2. Score each facility across the 6 pillars
    scored: list[dict[str, Any]] = []
    for fac in facilities:
        state_cfg = STATE_MAP.get(fac.get("state", ""), {
            "minIndoorSqFtPerChild": 35,
            "minOutdoorSqFtPerChild": 75,
            "inspectionCadenceMonths": 12,
        })
        capacity = int(fac.get("capacity") or 0)
        funding_programs: list[str] = list(fac.get("fundingPrograms") or [])
        est_funding = float(fac.get("estimatedAnnualFunding") or 0.0)
        accepts_subsidy = bool(fac.get("acceptsSubsidy") or len(funding_programs) > 0)
        violations = int(fac.get("violationCount") or 0)
        severe_violations = int(fac.get("severeViolationCount") or 0)
        inspections = fac.get("inspectionCount")
        violation_texts = list(fac.get("violationTexts") or [])
        high_risk_hits = extract_high_risk_hits(violation_texts)

        # --- Pillar 1: Funding & Subsidy Intensity (0..100) ---
        p1 = 0.0
        signals: list[dict[str, str]] = []
        if accepts_subsidy:
            p1 += 35.0
            progs = ", ".join(funding_programs) if funding_programs else "State CCDF/CCAP Subsidy"
            signals.append({"pillar": "funding", "severity": "info", "label": f"Public funding participant ({progs})"})
        if len(funding_programs) >= 2:
            p1 += 25.0
            signals.append({"pillar": "funding", "severity": "medium", "label": f"Multi-program public funding stack ({len(funding_programs)} programs)"})
        if est_funding > 0:
            per_slot = est_funding / max(capacity, 1) if capacity > 0 else est_funding / 25.0
            if est_funding >= 250000:
                p1 += 20.0
                signals.append({"pillar": "funding", "severity": "high", "label": f"High verified public grant volume (${est_funding:,.0f})"})
            elif est_funding >= 75000:
                p1 += 10.0
            if per_slot >= 3500:
                p1 += 20.0
                signals.append({"pillar": "funding", "severity": "high", "label": f"Elevated grant intensity (${per_slot:,.0f} per licensed slot)"})
            elif per_slot >= 1800:
                p1 += 10.0
        elif accepts_subsidy and capacity >= 80:
            p1 += 15.0
            signals.append({"pillar": "funding", "severity": "medium", "label": f"Large subsidy-eligible capacity ({capacity} slots)"})
        p1 = min(100.0, p1)

        # --- Pillar 2: Licensing, Inspections & Violations (0..100) ---
        p2 = 0.0
        status_lower = (fac.get("licenseStatus") or "").lower()
        if any(tok in status_lower for tok in ("conditional", "probation", "suspend", "revok", "adverse", "sanction", "closed")):
            p2 += 45.0
            signals.append({"pillar": "compliance", "severity": "critical", "label": f"Elevated license status: {fac.get('licenseStatus')}"})
        if severe_violations >= 3:
            p2 += 35.0
            signals.append({"pillar": "compliance", "severity": "critical", "label": f"{severe_violations} high-severity deficiencies recorded"})
        elif severe_violations >= 1:
            p2 += 20.0
            signals.append({"pillar": "compliance", "severity": "high", "label": f"{severe_violations} high-severity deficiency recorded"})
        if violations >= 10:
            p2 += 30.0
            signals.append({"pillar": "compliance", "severity": "critical", "label": f"High violation volume ({violations} citations)"})
        elif violations >= 4:
            p2 += 18.0
            signals.append({"pillar": "compliance", "severity": "medium", "label": f"Repeated compliance citations ({violations})"})
        elif violations >= 1:
            p2 += 8.0
        if high_risk_hits:
            p2 += min(25.0, len(high_risk_hits) * 10.0)
            signals.append({"pillar": "compliance", "severity": "high", "label": f"High-risk citation keywords: {', '.join(high_risk_hits[:3])}"})

        gap_months = months_since(fac.get("lastInspectionDate"))
        cadence = int(state_cfg.get("inspectionCadenceMonths", 12))
        if inspections is not None and int(inspections) == 0 and accepts_subsidy:
            p2 += 35.0
            signals.append({"pillar": "compliance", "severity": "high", "label": "Zero recorded state inspections on subsidy-eligible facility"})
        elif gap_months is not None and gap_months > cadence * 1.5:
            p2 += 25.0
            signals.append({"pillar": "compliance", "severity": "high", "label": f"Inspection gap: {int(gap_months)} months since last recorded visit"})
        p2 = min(100.0, p2)

        # --- Pillar 3: Address, Entity & Network Clustering (0..100) ---
        p3 = 0.0
        b_peers = [fid for fid in by_building.get(fac["_buildingKey"], []) if fid != fac["id"]]
        p_peers = [fid for fid in by_phone.get(fac["_normPhone"], []) if fid != fac["id"]]
        legal_key = f"{fac.get('state','')}:{(fac.get('legalName') or '').strip().upper()}"
        l_peers = [fid for fid in by_legal.get(legal_key, []) if fid != fac["id"]]

        co_located_count = len(b_peers) + 1
        shared_phone_count = len(p_peers) + 1 if fac["_normPhone"] else 0
        linked_ids = list(dict.fromkeys(b_peers + p_peers))[:12]

        if len(b_peers) >= 2:
            p3 += 60.0
            signals.append({"pillar": "clustering", "severity": "critical", "label": f"{co_located_count} licensed facilities registered at same street address"})
        elif len(b_peers) == 1:
            p3 += 35.0
            signals.append({"pillar": "clustering", "severity": "high", "label": "2 licensed facilities registered at same street address"})

        if len(p_peers) >= 2:
            p3 += 40.0
            signals.append({"pillar": "clustering", "severity": "high", "label": f"Phone number shared across {shared_phone_count} facilities"})
        elif len(p_peers) == 1:
            p3 += 20.0
            signals.append({"pillar": "clustering", "severity": "medium", "label": "Phone number shared with another facility"})

        if len(l_peers) >= 5:
            p3 += 10.0
        p3 = min(100.0, p3)

        # --- Pillar 4: Physical, GIS & Imagery Signals (0..100) ---
        # Automated baseline signals; human visual verification (Satellite + Street View) further refines this in-app
        p4 = 0.0
        min_indoor = float(state_cfg.get("minIndoorSqFtPerChild", 35))
        min_outdoor = float(state_cfg.get("minOutdoorSqFtPerChild", 75))
        req_indoor_sqft = round(capacity * min_indoor)
        req_outdoor_sqft = round(capacity * min_outdoor)
        addr_upper = (fac.get("address") or "").upper()
        is_suite_or_strip = bool(re.search(r"\b(STE|SUITE|UNIT|PLAZA|MALL|BLDG|FLOOR|FL)\b", addr_upper))
        if is_suite_or_strip and capacity >= 50:
            p4 += 45.0
            signals.append({
                "pillar": "physical",
                "severity": "medium",
                "label": f"Commercial suite/plaza address with {capacity} slots (requires ~{req_indoor_sqft:,} sq ft indoor + ~{req_outdoor_sqft:,} sq ft play area — verify playground via Satellite/Street View)",
            })
        elif is_suite_or_strip:
            p4 += 25.0
            signals.append({"pillar": "physical", "severity": "info", "label": "Commercial suite/plaza location — verify signage & outdoor play area in Street View"})
        if capacity >= 120:
            p4 += 20.0
            signals.append({"pillar": "physical", "severity": "info", "label": f"Large licensed footprint ({capacity} capacity; ~{req_indoor_sqft:,} sq ft indoor minimum)"})
        if len(b_peers) >= 1 and capacity >= 40:
            p4 += 25.0
            signals.append({"pillar": "physical", "severity": "high", "label": "Combined capacity at shared building requires physical space audit"})
        p4 = min(100.0, p4)

        # --- Pillar 5: Digital & Operational Footprint (0..100) ---
        p5 = 0.0
        website = (fac.get("website") or "").strip()
        has_website = bool(website and website.lower() not in {"n/a", "none", "null"})
        has_phone = bool(fac["_normPhone"])
        if not has_website:
            p5 += 45.0
            signals.append({"pillar": "digital", "severity": "info", "label": "No facility website listed in state licensing record (run live web check in dossier)"})
        if not has_phone:
            p5 += 45.0
            signals.append({"pillar": "digital", "severity": "high", "label": "Missing or invalid 10-digit contact phone number"})
        if len(p_peers) >= 1:
            p5 += 20.0
        p5 = min(100.0, p5)

        # --- Pillar 6: Cross-Checks & Compounding Risk (0..100) ---
        p6 = 0.0
        if accepts_subsidy and (severe_violations >= 1 or violations >= 4):
            p6 += 50.0
            signals.append({"pillar": "crosscheck", "severity": "critical", "label": "Compounding indicator: public subsidy participation combined with compliance citations"})
        if accepts_subsidy and len(b_peers) >= 1:
            p6 += 40.0
            signals.append({"pillar": "crosscheck", "severity": "high", "label": "Compounding indicator: subsidy-eligible facility co-located at multi-facility address"})
        if accepts_subsidy and not has_phone:
            p6 += 25.0
        if fac.get("temporarilyClosed") and accepts_subsidy:
            p6 += 45.0
            signals.append({"pillar": "crosscheck", "severity": "critical", "label": "Temporarily closed flag on subsidy-eligible center"})
        p6 = min(100.0, p6)

        pillar_scores = {
            "funding": round(p1, 1),
            "compliance": round(p2, 1),
            "clustering": round(p3, 1),
            "physical": round(p4, 1),
            "digital": round(p5, 1),
            "crosscheck": round(p6, 1),
        }

        composite = round(
            pillar_scores["funding"] * DEFAULT_WEIGHTS["funding"]
            + pillar_scores["compliance"] * DEFAULT_WEIGHTS["compliance"]
            + pillar_scores["clustering"] * DEFAULT_WEIGHTS["clustering"]
            + pillar_scores["physical"] * DEFAULT_WEIGHTS["physical"]
            + pillar_scores["digital"] * DEFAULT_WEIGHTS["digital"]
            + pillar_scores["crosscheck"] * DEFAULT_WEIGHTS["crosscheck"],
            1,
        )

        if composite >= 65:
            tier = "critical"
        elif composite >= 45:
            tier = "high"
        elif composite >= 25:
            tier = "elevated"
        else:
            tier = "low"

        clean_record = {
            "id": fac["id"],
            "domain": "daycare",
            "name": fac["name"][:240],
            "legalName": (fac.get("legalName") or "")[:240],
            "licenseNumber": str(fac.get("licenseNumber") or "")[:80],
            "facilityType": str(fac.get("facilityType") or "Child Care Center")[:120],
            "licenseStatus": str(fac.get("licenseStatus") or "Active")[:80],
            "address": str(fac.get("address") or "")[:240],
            "normalizedAddress": fac["normalizedAddress"][:240],
            "city": str(fac.get("city") or "")[:100],
            "county": str(fac.get("county") or "")[:100],
            "state": fac["state"],
            "zipCode": str(fac.get("zipCode") or "")[:15],
            "lat": round(float(fac["lat"]), 6),
            "lng": round(float(fac["lng"]), 6),
            "phone": str(fac.get("phone") or "")[:40],
            "website": website[:300],
            "capacity": capacity,
            "acceptsSubsidy": accepts_subsidy,
            "estimatedAnnualFunding": round(est_funding, 2),
            "fundingPrograms": funding_programs[:6],
            "lastInspectionDate": str(fac.get("lastInspectionDate") or "")[:32],
            "inspectionCount": int(inspections) if inspections is not None else -1,
            "violationCount": violations,
            "severeViolationCount": severe_violations,
            "highRiskViolationHits": high_risk_hits[:6],
            "violationSummary": list(fac.get("violationTexts") or [])[:5],
            "coLocatedCount": co_located_count,
            "sharedPhoneCount": shared_phone_count,
            "linkedEntityIds": linked_ids,
            "hasWebsite": has_website,
            "hasWorkingPhone": has_phone,
            "websiteStatus": "listed" if has_website else "none_listed",
            "requiredIndoorSqFt": req_indoor_sqft,
            "requiredOutdoorSqFt": req_outdoor_sqft,
            "stateMinSqFtPerChild": min_indoor,
            "compositeScore": composite,
            "riskTier": tier,
            "coverageTier": fac.get("coverageTier", "tier1_full"),
            "pillarScores": pillar_scores,
            "signals": signals[:10],
            "sourceName": str(fac.get("sourceName") or "")[:120],
            "sourceUrl": str(fac.get("sourceUrl") or "")[:400],
            "updatedAt": now_iso,
        }
        scored.append(clean_record)

    return scored


def build_state_summaries(scored_facilities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate scored facilities into all 51 US jurisdictions (50 states + DC)."""
    by_state: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for fac in scored_facilities:
        by_state[fac["state"]].append(fac)

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    summaries: list[dict[str, Any]] = []

    for meta in STATE_REGISTRY:
        st = meta["state"]
        items = by_state.get(st, [])
        crit = sum(1 for x in items if x["riskTier"] == "critical")
        high = sum(1 for x in items if x["riskTier"] == "high")
        elev = sum(1 for x in items if x["riskTier"] == "elevated")
        low = sum(1 for x in items if x["riskTier"] == "low")
        avg_score = round(sum(x["compositeScore"] for x in items) / len(items), 1) if items else 0.0
        clusters = len({x["normalizedAddress"] for x in items if x["coLocatedCount"] >= 2})
        total_cap = sum(int(x.get("capacity") or 0) for x in items)
        total_funding = round(sum(float(x.get("estimatedAnnualFunding") or 0) for x in items), 2)

        summaries.append({
            **meta,
            "coverageTier": meta["coverageTier"] if items else "pending",
            "facilityCount": len(items),
            "criticalCount": crit,
            "highCount": high,
            "elevatedCount": elev,
            "lowCount": low,
            "avgScore": avg_score,
            "multiAddressClusters": clusters,
            "totalCapacity": total_cap,
            "totalVerifiedFunding": total_funding,
            "updatedAt": now_iso,
        })

    return summaries
