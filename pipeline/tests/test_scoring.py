"""Unit tests for the 6-pillar daycare anomaly scoring & clustering engine."""

import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ingest_tier1
from scoring import build_state_summaries, extract_high_risk_hits, normalize_address, normalize_building_address, normalize_phone, score_facilities
from seed_firestore import find_stale_ids


class ScoringEngineTests(unittest.TestCase):
    def test_address_and_phone_normalization(self):
        self.assertEqual(
            normalize_address("1234 Nicollet Avenue, Suite 100", "Minneapolis", "MN", "55403-1234"),
            "1234 NICOLLET AVE STE 100 MINNEAPOLIS MN 55403",
        )
        self.assertEqual(
            normalize_building_address("1234 Nicollet Ave Ste 100", "Minneapolis", "MN"),
            normalize_building_address("1234 NICOLLET AVENUE SUITE 204", "Minneapolis", "MN"),
        )
        self.assertEqual(normalize_phone("+1 (612) 555-0199"), "6125550199")
        self.assertEqual(normalize_phone("invalid"), "")

    def test_compounding_fraud_risk_profile_outscores_clean_center(self):
        fixtures = [
            {
                "id": "TEST-RISK-1",
                "name": "Example High-Anomaly Center A",
                "licenseNumber": "1001",
                "licenseStatus": "Conditional License",
                "address": "500 Plaza Drive Suite 101",
                "city": "Minneapolis",
                "state": "MN",
                "zipCode": "55404",
                "lat": 44.96,
                "lng": -93.26,
                "phone": "(612) 555-0100",
                "website": "",
                "capacity": 95,
                "acceptsSubsidy": True,
                "estimatedAnnualFunding": 480000.0,
                "fundingPrograms": ["CCAP", "USDA CACFP"],
                "inspectionCount": 2,
                "violationCount": 14,
                "severeViolationCount": 4,
                "violationTexts": ["Missing attendance sign-in records for 16 children", "Background study violation"],
            },
            {
                "id": "TEST-RISK-2",
                "name": "Example Co-Located Center B",
                "licenseNumber": "1002",
                "licenseStatus": "Active",
                "address": "500 Plaza Dr Ste 102",
                "city": "Minneapolis",
                "state": "MN",
                "zipCode": "55404",
                "lat": 44.96,
                "lng": -93.26,
                "phone": "612-555-0100",
                "website": "",
                "capacity": 60,
                "acceptsSubsidy": True,
                "estimatedAnnualFunding": 0.0,
                "fundingPrograms": ["CCAP"],
                "inspectionCount": 0,
                "violationCount": 0,
                "severeViolationCount": 0,
                "violationTexts": [],
            },
            {
                "id": "TEST-CLEAN-1",
                "name": "Example Baseline Community Preschool",
                "licenseNumber": "2001",
                "licenseStatus": "Active",
                "address": "820 Oak Street",
                "city": "Minneapolis",
                "state": "MN",
                "zipCode": "55414",
                "lat": 44.98,
                "lng": -93.22,
                "phone": "(612) 555-0199",
                "website": "https://example.org",
                "capacity": 40,
                "acceptsSubsidy": False,
                "estimatedAnnualFunding": 0.0,
                "fundingPrograms": [],
                "inspectionCount": 5,
                "violationCount": 0,
                "severeViolationCount": 0,
                "violationTexts": [],
            },
        ]

        scored = {item["id"]: item for item in score_facilities(fixtures)}
        high_risk = scored["TEST-RISK-1"]
        colocated = scored["TEST-RISK-2"]
        clean = scored["TEST-CLEAN-1"]

        self.assertEqual(high_risk["coLocatedCount"], 2)
        self.assertEqual(high_risk["sharedPhoneCount"], 2)
        self.assertIn("TEST-RISK-2", high_risk["linkedEntityIds"])
        self.assertEqual(high_risk["riskTier"], "critical")
        self.assertGreater(high_risk["compositeScore"], colocated["compositeScore"])
        self.assertGreater(colocated["compositeScore"], clean["compositeScore"])
        self.assertEqual(clean["riskTier"], "low")

        summaries = build_state_summaries(list(scored.values()))
        self.assertEqual(len(summaries), 51)
        mn = next(s for s in summaries if s["state"] == "MN")
        self.assertEqual(mn["facilityCount"], 3)
        self.assertEqual(mn["criticalCount"], 1)

    def test_active_children_citation_is_ruled_out_as_non_ghost_fraud(self):
        """A real operating daycare with classroom supervision & immunization citations is NOT Minnesota-style ghost fraud."""
        fixtures = [
            {
                "id": "TEST-OPERATING-KIDS",
                "name": "Real Operating Kids Center",
                "licenseNumber": "3001",
                "licenseStatus": "Active",
                "address": "410 Main Street",
                "city": "Wilmington",
                "state": "DE",
                "zipCode": "19801",
                "lat": 39.74,
                "lng": -75.55,
                "phone": "(302) 555-0144",
                "website": "",
                "capacity": 80,
                "acceptsSubsidy": True,
                "estimatedAnnualFunding": 0.0,
                "fundingPrograms": ["DE Purchase of Care (CCDF)", "USDA CACFP"],
                "inspectionCount": 4,
                "violationCount": 5,
                "severeViolationCount": 2,
                "violationTexts": [
                    "Ratios, Group Size, and Supervision: Upon arrival, a staff person was observed exiting the classroom of eight children to answer the door. Retrain Staff #5.",
                    "Child Files: Two children need an updated health appraisal and immunizations.",
                    "Parents Right to Know: Ensure log is signed by each newly enrolled family.",
                ],
            },
            {
                "id": "TEST-GHOST-NO-KIDS",
                "name": "Suspected Empty Suite Daycare",
                "licenseNumber": "3002",
                "licenseStatus": "Active",
                "address": "900 Industrial Pkwy Suite 210",
                "city": "Minneapolis",
                "state": "MN",
                "zipCode": "55404",
                "lat": 44.96,
                "lng": -93.26,
                "phone": "",
                "website": "",
                "capacity": 120,
                "acceptsSubsidy": True,
                "estimatedAnnualFunding": 420000.0,
                "fundingPrograms": ["MN CCAP", "USDA CACFP"],
                "inspectionCount": 0,
                "violationCount": 1,
                "severeViolationCount": 1,
                "violationTexts": [
                    "Unannounced visit: Site locked, no children present and unable to gain entry.",
                ],
            },
        ]
        scored = {item["id"]: item for item in score_facilities(fixtures)}
        operating = scored["TEST-OPERATING-KIDS"]
        ghost = scored["TEST-GHOST-NO-KIDS"]

        self.assertTrue(operating["childrenObservedInInspection"])
        self.assertEqual(operating["riskTier"], "low")
        self.assertFalse(ghost["childrenObservedInInspection"])
        self.assertIn(ghost["riskTier"], ("high", "critical"))
        self.assertGreater(ghost["compositeScore"], operating["compositeScore"] + 30)

    def test_routine_inspection_text_is_not_a_ghost_indicator(self):
        for text in (
            "3. MANAGEMENT, FOOD EMPLOYEE AND CONDITIONAL EMPLOYEE; KNOWLEDGE, RESPONSIBILITIES AND REPORTING",
            "Classroom had 10 children with one staff member",
            "No children were injured",
            "Refrigerator not operating at required temperature",
            "Stained suspended ceiling tiles",
            "Keep children indoors in adverse weather",
            "Both staff members were placed on a strict probation period",
            "Police officers were denied access to video footage",
        ):
            self.assertEqual(extract_high_risk_hits([text]), [], text)

    def test_real_ghost_and_enforcement_text_is_still_flagged(self):
        for text in (
            "Conditional restrictions active on permit",
            "License placed on probation",
            "Probationary license issued",
            "Inspector was denied access to the building",
            "Adverse enforcement action recorded",
            "License was suspended",
            "License revoked",
            "0 children present at time of visit",
            "No children present",
            "Facility was not operating",
            "PA OCDEL Negative Sanction: yes",
        ):
            self.assertEqual(len(extract_high_risk_hits([text])), 1, text)

    def test_delaware_center_without_citations_is_not_called_uninspected(self):
        """The DE feed lists only non-compliance, so no rows means no citations on file."""
        provider = {
            "resource_id": "1", "resource_name": "Clean Center", "capacity": "80",
            "financial_arrangements": "Purchase of Care", "phone_number": "3025550100",
            "site_street_address": "1 Main St", "site_city": "Dover",
            "geocoded_location": {"coordinates": [-75.5, 39.1]},
        }
        with mock.patch.object(ingest_tier1, "fetch_json", side_effect=[[], [provider]]):
            scored = score_facilities(ingest_tier1.ingest_delaware(limit=1))[0]
        self.assertEqual(scored["inspectionCount"], -1)
        self.assertFalse([s for s in scored["signals"] if "inspection" in s["label"].lower()])

    def test_prune_selects_only_stale_and_refuses_truncated_dataset(self):
        self.assertEqual(find_stale_ids({"A", "B", "C"}, {"A", "B", "NEW"}), ["C"])
        with self.assertRaises(RuntimeError):
            find_stale_ids({"A", "B", "C"}, {"A"})


if __name__ == "__main__":
    unittest.main()
