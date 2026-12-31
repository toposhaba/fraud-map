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
        self.assertEqual(mn["criticalCount"], 1)


if __name__ == "__main__":
    unittest.main()
