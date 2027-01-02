"""Explainable 6-pillar anomaly scoring, funding exposure, & citation builder.

Calibrated against Minneapolis / Minnesota CCAP & CACFP audit findings (OLA 2019/2026,
HHS-OIG A-05-24-00001) and generalized across all 50 US states + DC.
"""

from __future__ import annotations

import re
import urllib.parse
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

# True Minnesota-style phantom / ghost-daycare & billing-fraud indicators
GHOST_FRAUD_VIOLATION_KEYWORDS = [
    ("no children", "Inspector reported no children present"),
    ("0 children", "Zero children observed at visit"),
    ("zero children", "Zero children observed at visit"),
    ("not operating", "Site reported not operating / no children present"),
    ("nobody present", "Nobody present during inspection"),
    ("no one answered", "Locked / no one answered during visit"),
    ("unable to gain entry", "Inspector unable to gain entry"),
    ("refused entry", "Refused inspector entry"),
    ("denied access", "Denied inspector access"),
    ("vacant", "Facility appeared vacant / empty"),
    ("falsif", "Potential falsified records / attendance"),
    ("fraud", "Fraud or billing irregularity noted"),
    ("overbill", "Overbilling / subsidy billing anomaly"),
    ("no attendance", "Missing child attendance sign-in logs"),
    ("missing attendance", "Missing child attendance sign-in logs"),
    ("no records", "Missing child or enrollment records"),
    ("revok", "License revocation / suspension action"),
    ("suspend", "License suspension action"),
    ("adverse", "Adverse regulatory enforcement action"),
    ("sanction", "Formal negative regulatory sanction"),
    ("conditional", "Conditional or probationary license action"),
]

# Patterns proving state inspectors directly observed live children & operating classrooms
# (Licensing/safety quality issues — NOT Minnesota-style empty/ghost-daycare fraud)
ACTIVE_CHILDREN_EVIDENCE_PATTERNS = [
    re.compile(r"\bclassroom of \w+ children\b", re.I),
    re.compile(r"\b(children|child|toddlers|infants)\s+(were|was)\s+observed\b", re.I),
    re.compile(r"\bobserved\s+(a\s+)?(child|children|toddlers|infants)\b", re.I),
    re.compile(r"\bchild\s+(exit|exited|left|alone|sleeping|playing|eating|in the classroom)\b", re.I),
    re.compile(r"\bchild\s*#\s*\d+", re.I),
    re.compile(r"\bstaff\s*#\s*\d+", re.I),
    re.compile(r"\b(children'?s\s+files|child\s+files)\b", re.I),
    re.compile(r"\b(health appraisal|immunizations?|blood lead|diaper|crib|safe sleep|nap time)\b", re.I),
    re.compile(r"\b(parent'?s\s+right\s+to\s+know|newly\s+enrolled\s+family|touring\s+the\s+center)\b", re.I),
    re.compile(r"\b(ratios,\s*group\s*size|over\s+capacity|exceeded\s+capacity|exceeded\s+group\s+size)\b", re.I),
    re.compile(r"\b(two|three|four|five|six|seven|eight|nine|ten|\d+)\s+(children|toddlers|infants|preschoolers)\b", re.I),
    re.compile(r"\b(handwashing\s+sink|hand\s+sink|food\s+service\s+sanitation|mice\s+droppings|mouse\s+droppings)\b", re.I),
]

PUBLIC_INSTITUTION_PATTERN = re.compile(
    r"\b(YMCA|YWCA|BOYS\s*(&|AND)\s*GIRLS\s*CLUB|SCHOOL\s+DISTRICT|PUBLIC\s+SCHOOLS?|ELEMENTARY\s+SCHOOL|"
    r"MIDDLE\s+SCHOOL|HIGH\s+SCHOOL|UNIVERSITY|COMMUNITY\s+COLLEGE|MEDICAL\s+CENTER|HOSPITAL)\b",
    re.I,
)


def normalize_address(street: str, city: str = "", state: str = "", zip_code: str = "") -> str:
    raw = f"{street or ''} {city or ''} {state or ''} {(zip_code or '')[:5]}".upper()
    raw = re.sub(r"[.,#]", " ", raw)
    tokens = [STREET_SUFFIXES.get(tok, tok) for tok in raw.split() if tok]
    return " ".join(tokens)


def normalize_building_address(street: str, city: str = "", state: str = "") -> str:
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
    for kw, label in GHOST_FRAUD_VIOLATION_KEYWORDS:
        if kw in joined and label not in hits:
            hits.append(label)
    return hits


def detect_children_observed(texts: list[str]) -> list[str]:
    """Return matched snippets proving inspectors observed live children / active classroom operations."""
    joined = " ".join(t for t in texts if t)
    if not joined:
        return []
    matches: list[str] = []
    for pat in ACTIVE_CHILDREN_EVIDENCE_PATTERNS:
        m = pat.search(joined)
        if m:
            snippet = m.group(0).strip()
            if snippet.lower() not in {x.lower() for x in matches}:
                matches.append(snippet)
    return matches[:4]


def is_public_institution(name: str, legal_name: str = "") -> bool:
    combined = f"{name or ''} {legal_name or ''}"
    return bool(PUBLIC_INSTITUTION_PATTERN.search(combined))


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


def build_citations(fac: dict[str, Any], state_cfg: dict[str, Any]) -> list[dict[str, str]]:
    """Build direct clickable official citations for licensing, funding, SOS business entity, IRS 990, and NPPES."""
    st = fac.get("state", "")
    name = (fac.get("name") or "").strip()
    legal = (fac.get("legalName") or "").strip()
    search_entity = legal if len(legal) >= 5 else name
    q_name = urllib.parse.quote_plus(search_entity)

    citations: list[dict[str, str]] = []
    if fac.get("sourceUrl"):
        citations.append({
            "category": "licensing",
            "label": f"{st} Official Childcare License / API Record",
            "url": str(fac["sourceUrl"]),
        })
    if state_cfg.get("portalUrl") and state_cfg["portalUrl"] != fac.get("sourceUrl"):
        citations.append({
            "category": "portal",
            "label": f"{state_cfg.get('stateName', st)} State Inspection & License Portal",
            "url": str(state_cfg["portalUrl"]),
        })
    if fac.get("fundingSourceUrl"):
        citations.append({
            "category": "funding",
            "label": str(fac.get("fundingSourceLabel") or f"{st} Verified Government Funding Dataset"),
            "url": str(fac["fundingSourceUrl"]),
        })
    citations.append({
        "category": "funding",
        "label": "USAspending.gov Federal Awards Lookup",
        "url": f"https://www.usaspending.gov/search?hash=&keyword={q_name}",
    })
    if state_cfg.get("sosUrl"):
        citations.append({
            "category": "business",
            "label": f"{st} Secretary of State Business Entity Search",
            "url": str(state_cfg["sosUrl"]),
        })
    citations.append({
        "category": "irs",
        "label": "IRS Form 990 / Tax-Exempt Search (ProPublica)",
        "url": f"https://projects.propublica.org/nonprofits/search?q={q_name}&state%5Bid%5D={st}",
    })
    citations.append({
        "category": "healthcare",
        "label": "CMS NPPES Federal Healthcare / Medicaid Registry",
        "url": f"https://npiregistry.cms.hhs.gov/search",
    })
    return citations


def score_facilities(facilities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compute cross-facility graph clusters, funding exposure, citations, and 6-pillar scores."""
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

    scored: list[dict[str, Any]] = []
    for fac in facilities:
        state_cfg = STATE_MAP.get(fac.get("state", ""), {
            "stateName": fac.get("state", ""),
            "minIndoorSqFtPerChild": 35,
            "minOutdoorSqFtPerChild": 75,
            "inspectionCadenceMonths": 12,
            "avgAnnualCcdfPerSlot": 10000,
        })
        capacity = int(fac.get("capacity") or 0)
        funding_programs: list[str] = list(fac.get("fundingPrograms") or [])
        est_funding = float(fac.get("estimatedAnnualFunding") or 0.0)
        cumulative_funding = float(fac.get("verifiedTotalFunding") or est_funding)
        accepts_subsidy = bool(fac.get("acceptsSubsidy") or len(funding_programs) > 0)
        rate_per_slot = float(state_cfg.get("avgAnnualCcdfPerSlot", 10000))
        est_subsidy_exposure = round(capacity * rate_per_slot) if (accepts_subsidy and capacity > 0) else 0

        violations = int(fac.get("violationCount") or 0)
        severe_violations = int(fac.get("severeViolationCount") or 0)
        inspections = fac.get("inspectionCount")
        violation_texts = list(fac.get("violationTexts") or [])
        high_risk_hits = extract_high_risk_hits(violation_texts)
        children_evidence = detect_children_observed(violation_texts)
        ai_assess = fac.get("aiAssessment") or {}
        ai_escalated_mismatch = bool(
            ai_assess.get("suggestedStatus") == "escalated"
            and ai_assess.get("buildingLooksLikeDaycare") == "no"
        )
        children_observed = bool(children_evidence and not high_risk_hits and not ai_escalated_mismatch)

        # --- Pillar 1: Funding & Subsidy Intensity (0..100) ---
        p1 = 0.0
        signals: list[dict[str, str]] = []
        if accepts_subsidy:
            p1 += 30.0
            progs = ", ".join(funding_programs) if funding_programs else "State CCDF/CCAP Subsidy"
            signals.append({"pillar": "funding", "severity": "info", "label": f"Public funding participant ({progs})"})
        if len(funding_programs) >= 2:
            p1 += 20.0
            signals.append({"pillar": "funding", "severity": "medium", "label": f"Multi-program public funding stack ({len(funding_programs)} programs)"})
        if est_funding > 0:
            per_slot = est_funding / max(capacity, 1) if capacity > 0 else est_funding / 25.0
            if est_funding >= 300000 or cumulative_funding >= 900000:
                p1 += 30.0
                signals.append({"pillar": "funding", "severity": "critical", "label": f"High verified public grant disbursement (${est_funding:,.0f}/yr; ${cumulative_funding:,.0f} cumulative)"})
            elif est_funding >= 100000:
                p1 += 20.0
                signals.append({"pillar": "funding", "severity": "high", "label": f"Verified government grant disbursement (${est_funding:,.0f}/yr)"})
            else:
                p1 += 10.0
            if per_slot >= 3000:
                p1 += 20.0
                signals.append({"pillar": "funding", "severity": "high", "label": f"Elevated grant intensity (${per_slot:,.0f} per licensed slot)"})
            elif per_slot >= 1500:
                p1 += 10.0
        elif est_subsidy_exposure >= 1000000:
            p1 += 25.0
            signals.append({"pillar": "funding", "severity": "high", "label": f"High subsidy exposure: {capacity} licensed slots (~${est_subsidy_exposure:,.0f}/yr max at {fac['state']} CCDF rate)"})
        elif accepts_subsidy and capacity >= 75:
            p1 += 15.0
            signals.append({"pillar": "funding", "severity": "medium", "label": f"Large subsidy-eligible capacity ({capacity} slots; ~${est_subsidy_exposure:,.0f}/yr max exposure)"})
        p1 = min(100.0, p1)

        # --- Pillar 2: Ghost-Site Inspection Gaps & Fraud-Relevant Enforcement (0..100) ---
        # Routine classroom/supervision/immunization citations prove live children are present (quality issue, NOT ghost fraud).
        p2 = 0.0
        status_lower = (fac.get("licenseStatus") or "").lower()
        if any(tok in status_lower for tok in ("conditional", "probation", "suspend", "revok", "adverse", "sanction", "closed")):
            p2 += 50.0
            signals.append({"pillar": "compliance", "severity": "critical", "label": f"Elevated enforcement status: {fac.get('licenseStatus')}"})

        if high_risk_hits:
            p2 += min(45.0, 20.0 + len(high_risk_hits) * 12.0)
            signals.append({"pillar": "compliance", "severity": "critical", "label": f"Ghost/billing/enforcement indicators: {', '.join(high_risk_hits[:3])}"})

        if children_observed:
            # Inspectors directly observed children in classrooms — do NOT treat safety/paperwork citations as ghost-daycare fraud
            signals.append({
                "pillar": "compliance",
                "severity": "info",
                "label": f"Operating center corroborated: state inspector observed live children/staff ({', '.join(children_evidence[:2])}) — unlikely ghost daycare",
            })
        else:
            if severe_violations >= 5:
                p2 += 20.0
                signals.append({"pillar": "compliance", "severity": "medium", "label": f"{severe_violations} high-severity deficiencies recorded (verify if attendance/records related)"})
            elif severe_violations >= 1:
                p2 += 10.0
            if violations >= 15:
                p2 += 15.0
            elif violations >= 5:
                p2 += 8.0

        gap_months = months_since(fac.get("lastInspectionDate"))
        cadence = int(state_cfg.get("inspectionCadenceMonths", 12))
        if inspections is not None and int(inspections) == 0:
            if accepts_subsidy:
                p2 += 85.0
                signals.append({"pillar": "compliance", "severity": "critical", "label": "Zero state inspections found on record for subsidized facility (high ghost-site risk)"})
            else:
                p2 += 70.0
                signals.append({"pillar": "compliance", "severity": "high", "label": "Zero state inspections found on record — questionable oversight gap"})
        elif (inspections is None or int(inspections) < 0) and not fac.get("lastInspectionDate"):
            if accepts_subsidy or est_funding > 0:
                p2 += 30.0
                signals.append({"pillar": "compliance", "severity": "medium", "label": "No public inspection records found for subsidized facility — verify on state portal"})
            elif capacity >= 30:
                p2 += 18.0
                signals.append({"pillar": "compliance", "severity": "info", "label": "No public inspection records found in state feed — check licensing portal"})
        elif gap_months is not None and gap_months > cadence * 1.5 and not children_observed:
            p2 += 35.0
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
            p3 += 65.0
            signals.append({"pillar": "clustering", "severity": "critical", "label": f"{co_located_count} licensed facilities registered at same street address"})
        elif len(b_peers) == 1:
            p3 += 40.0
            signals.append({"pillar": "clustering", "severity": "high", "label": "2 licensed facilities registered at same street address"})

        if len(p_peers) >= 2:
            p3 += 40.0
            signals.append({"pillar": "clustering", "severity": "high", "label": f"Phone number shared across {shared_phone_count} facilities"})
        elif len(p_peers) == 1:
            p3 += 20.0
            signals.append({"pillar": "clustering", "severity": "medium", "label": "Phone number shared with another facility"})

        if len(l_peers) >= 4:
            p3 += 15.0
            signals.append({"pillar": "clustering", "severity": "info", "label": f"Operates under multi-site entity ({len(l_peers) + 1} sites in state)"})
        p3 = min(100.0, p3)

        # --- Pillar 4: Physical, GIS & Imagery Signals (0..100) ---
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
                "label": f"Commercial suite/plaza address with {capacity} slots (requires ~{req_indoor_sqft:,} sq ft indoor + ~{req_outdoor_sqft:,} sq ft outdoor)",
            })
        elif is_suite_or_strip:
            p4 += 25.0
            signals.append({"pillar": "physical", "severity": "info", "label": "Commercial suite/plaza location — verify signage & playground in Street View"})
        if capacity >= 120:
            p4 += 25.0
            signals.append({"pillar": "physical", "severity": "info", "label": f"Large licensed capacity ({capacity} children; ~{req_indoor_sqft:,} sq ft indoor minimum)"})
        if len(b_peers) >= 1 and capacity >= 40:
            p4 += 25.0
            signals.append({"pillar": "physical", "severity": "high", "label": "Combined capacity at shared building requires physical space audit"})
        if ai_escalated_mismatch:
            p4 += 45.0
            signals.append({"pillar": "physical", "severity": "critical", "label": "AI Satellite/Street View mismatch: building does not appear to be an operating daycare"})
        p4 = min(100.0, p4)

        # --- Pillar 5: Digital & Operational Footprint (0..100) ---
        p5 = 0.0
        raw_website = (fac.get("website") or "").strip()
        website = "" if raw_website.lower() in {"n/a", "none", "null", "not available", "unknown", "na"} else raw_website
        has_website = bool(website)
        has_phone = bool(fac["_normPhone"])
        if not has_website:
            p5 += 45.0
            signals.append({"pillar": "digital", "severity": "info", "label": "No website listed in state record (verify Google Reviews & Live Web in dossier)"})
        if not has_phone:
            p5 += 45.0
            signals.append({"pillar": "digital", "severity": "high", "label": "Missing or invalid 10-digit contact phone number"})
        if len(p_peers) >= 1:
            p5 += 20.0
        p5 = min(100.0, p5)

        # --- Pillar 6: Cross-Checks & Compounding Ghost-Daycare Risk (0..100) ---
        p6 = 0.0
        if accepts_subsidy and high_risk_hits:
            p6 += 55.0
            signals.append({"pillar": "crosscheck", "severity": "critical", "label": "Compounding risk: public subsidy participation combined with ghost/billing/enforcement indicators"})
        if inspections is not None and int(inspections) == 0 and (accepts_subsidy or capacity >= 40):
            p6 += 40.0
            signals.append({"pillar": "crosscheck", "severity": "critical" if accepts_subsidy else "high", "label": "Compounding risk: zero recorded state inspections on active licensed center"})
        if est_funding >= 250000 and (len(b_peers) >= 1 or not has_website or ai_escalated_mismatch):
            p6 += 45.0
            signals.append({"pillar": "crosscheck", "severity": "high", "label": f"High verified grant (${est_funding:,.0f}/yr) with missing website, visual mismatch, or shared address"})
        if accepts_subsidy and len(b_peers) >= 1:
            p6 += 45.0
            signals.append({"pillar": "crosscheck", "severity": "high", "label": "Compounding risk: subsidy-eligible facility co-located at multi-facility address"})
        if accepts_subsidy and not has_phone:
            p6 += 25.0
        if fac.get("temporarilyClosed") and accepts_subsidy:
            p6 += 55.0
            signals.append({"pillar": "crosscheck", "severity": "critical", "label": "Temporarily closed flag on subsidy-eligible center"})
        if ai_escalated_mismatch and accepts_subsidy:
            p6 += 30.0

        fed = fac.get("federalEnrichment") or {}
        nppes_hits = fed.get("nppesCoLocated") or []
        irs_match = fed.get("irs990") or None
        if nppes_hits:
            p6 += 35.0
            first_npi = nppes_hits[0]
            signals.append({
                "pillar": "crosscheck",
                "severity": "high",
                "label": f"CMS NPPES co-location: {len(nppes_hits)} healthcare NPI(s) at {first_npi.get('matchReason','same address')} ({first_npi.get('providerName','')[:45]})",
            })
        if irs_match and float(irs_match.get("totalRevenue") or 0) > 0:
            signals.append({
                "pillar": "funding",
                "severity": "info",
                "label": f"Verified IRS Form 990 (EIN {irs_match.get('ein')}): FY{irs_match.get('taxYear')} revenue ${float(irs_match['totalRevenue']):,.0f}",
            })
        p6 = min(100.0, p6)

        public_inst = bool(
            is_public_institution(fac.get("name", ""), fac.get("legalName", ""))
            and not high_risk_hits
            and len(b_peers) == 0
            and not ai_escalated_mismatch
        )
        if public_inst:
            signals.append({
                "pillar": "crosscheck",
                "severity": "info",
                "label": "Recognized civic/public institution (YMCA/Boys & Girls Club/School/Hospital) — low ghost-daycare probability",
            })

        pillar_scores = {
            "funding": round(p1, 1),
            "compliance": round(p2, 1),
            "clustering": round(p3, 1),
            "physical": round(p4, 1),
            "digital": round(p5, 1),
            "crosscheck": round(p6, 1),
        }

        raw_composite = (
            pillar_scores["funding"] * DEFAULT_WEIGHTS["funding"]
            + pillar_scores["compliance"] * DEFAULT_WEIGHTS["compliance"]
            + pillar_scores["clustering"] * DEFAULT_WEIGHTS["clustering"]
            + pillar_scores["physical"] * DEFAULT_WEIGHTS["physical"]
            + pillar_scores["digital"] * DEFAULT_WEIGHTS["digital"]
            + pillar_scores["crosscheck"] * DEFAULT_WEIGHTS["crosscheck"]
        )

        # Apply ghost-fraud mitigations when live children were directly observed or operator is a civic institution
        mitigation = 0.0
        if children_observed and len(b_peers) == 0:
            mitigation += 22.0
        if public_inst:
            mitigation += 18.0
        composite = round(max(0.0, raw_composite - mitigation), 1)
        # Confirmed 0 state inspections on an active non-institution center is always at least elevated (questionable)
        if inspections is not None and int(inspections) == 0 and not public_inst and not children_observed:
            composite = max(composite, 26.0)

        if (children_observed and len(b_peers) == 0) or public_inst:
            tier = "low"
        elif composite >= 60:
            tier = "critical"
        elif composite >= 42:
            tier = "high"
        elif composite >= 24:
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
            "capacityBreakdown": str(fac.get("capacityBreakdown") or "")[:180],
            "acceptsSubsidy": accepts_subsidy,
            "estimatedAnnualFunding": round(est_funding, 2),
            "verifiedTotalFunding": round(cumulative_funding, 2),
            "fundingFiscalYear": str(fac.get("fundingFiscalYear") or "")[:24],
            "estimatedSubsidyExposure": est_subsidy_exposure,
            "stateAvgCcdfRate": rate_per_slot,
            "fundingPrograms": funding_programs[:6],
            "lastInspectionDate": str(fac.get("lastInspectionDate") or "")[:32],
            "inspectionCount": int(inspections) if inspections is not None else -1,
            "violationCount": violations,
            "severeViolationCount": severe_violations,
            "highRiskViolationHits": high_risk_hits[:6],
            "violationSummary": list(fac.get("violationTexts") or [])[:5],
            "childrenObservedInInspection": children_observed,
            "childrenObservedEvidence": children_evidence[:4],
            "isPublicInstitution": public_inst,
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
            "citations": build_citations(fac, state_cfg),
            "sourceName": str(fac.get("sourceName") or "")[:120],
            "sourceUrl": str(fac.get("sourceUrl") or "")[:400],
            "updatedAt": now_iso,
        }
        if fac.get("aiAssessment"):
            clean_record["aiAssessment"] = fac["aiAssessment"]
        if nppes_hits or irs_match:
            clean_record["federalEnrichment"] = {
                "nppesCoLocated": nppes_hits[:5],
                "irs990": irs_match,
                "checkedAt": fed.get("checkedAt") or now_iso,
            }
        scored.append(clean_record)

    return scored


def build_state_summaries(scored_facilities: list[dict[str, Any]]) -> list[dict[str, Any]]:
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
        total_exposure = round(sum(float(x.get("estimatedSubsidyExposure") or 0) for x in items), 2)

        tiers_present = {x.get("coverageTier") for x in items}
        if "tier1_full" in tiers_present:
            cov_tier = "tier1_full"
        elif "tier2_licensing" in tiers_present:
            cov_tier = "tier2_licensing"
        elif items:
            cov_tier = "tier3_baseline"
        else:
            cov_tier = "pending"

        summaries.append({
            **meta,
            "coverageTier": cov_tier,
            "facilityCount": len(items),
            "criticalCount": crit,
            "highCount": high,
            "elevatedCount": elev,
            "lowCount": low,
            "avgScore": avg_score,
            "multiAddressClusters": clusters,
            "totalCapacity": total_cap,
            "totalVerifiedFunding": total_funding,
            "totalSubsidyExposure": total_exposure,
            "updatedAt": now_iso,
        })

    return summaries
