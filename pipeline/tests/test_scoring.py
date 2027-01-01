"""Unit tests for the 6-pillar daycare anomaly scoring & clustering engine."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scoring import build_state_summaries, normalize_address, normalize_building_address, normalize_phone, score_facilities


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
        self.assertGreaterEqual(mn["criticalCount"], 1)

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

    def test_zero_and_missing_inspections_flagged_questionable(self):
        fixtures = [
            {
                "id": "TEST-ZERO-INSP-UNSUB",
                "name": "Zero Inspections Center",
                "licenseNumber": "4001",
                "licenseStatus": "Active",
                "address": "100 Main St",
                "city": "Dover",
                "state": "DE",
                "zipCode": "19901",
                "lat": 39.15,
                "lng": -75.52,
                "phone": "(302) 555-0101",
                "website": "",
                "capacity": 65,
                "acceptsSubsidy": False,
                "estimatedAnnualFunding": 0.0,
                "fundingPrograms": [],
                "inspectionCount": 0,
                "violationCount": 0,
                "severeViolationCount": 0,
                "violationTexts": [],
            },
            {
                "id": "TEST-MISSING-INSP-SUB",
                "name": "No Public Inspections Subsidized Center",
                "licenseNumber": "4002",
                "licenseStatus": "Active",
                "address": "200 Oak Ave",
                "city": "Boston",
                "state": "MA",
                "zipCode": "02110",
                "lat": 42.36,
                "lng": -71.05,
                "phone": "(617) 555-0102",
                "website": "",
                "capacity": 90,
                "acceptsSubsidy": True,
                "estimatedAnnualFunding": 200000.0,
                "fundingPrograms": ["MA C3 Grant"],
                "inspectionCount": None,
                "violationCount": 0,
                "severeViolationCount": 0,
                "violationTexts": [],
            },
        ]
        scored = {item["id"]: item for item in score_facilities(fixtures)}
        zero_insp = scored["TEST-ZERO-INSP-UNSUB"]
        missing_insp = scored["TEST-MISSING-INSP-SUB"]

        self.assertGreaterEqual(zero_insp["pillarScores"]["compliance"], 55.0)
        self.assertNotEqual(zero_insp["riskTier"], "low")
        self.assertGreaterEqual(missing_insp["pillarScores"]["compliance"], 30.0)
        self.assertTrue(any("No public inspection records found" in s["label"] for s in missing_insp["signals"]))


if __name__ == "__main__":
    unittest.main()
