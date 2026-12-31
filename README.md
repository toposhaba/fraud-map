# Fraud Map — Nationwide Public-Records Anomaly & Oversight Platform

**Fraud Map** is an open-source, nationwide geospatial screening platform built to identify public-records anomalies across taxpayer-funded programs across all **50 US states + Washington, D.C.**

## Phase 1: Suspected Daycare Fraud Screening
Calibrated against documented audit findings and enforcement cases from **Minneapolis / Minnesota** (2019 & 2026 MN OLA reports, May 2025 HHS-OIG audit `A-05-24-00001`, and 2025–2026 federal prosecutions), Phase 1 evaluates licensed childcare facilities across **six transparent, user-weightable risk pillars**:

1. **Government Funding & Billing Intensity (25%)** — Subsidy/voucher participation (CCDF/CCAP), USDA CACFP nutrition participation, Head Start, and verified grant/payment intensity per licensed capacity slot.
2. **Licensing, Inspections & Violations (20%)** — Severe/high-priority deficiencies, corrective/adverse actions, negative sanctions, inspection gaps, and high-risk violation keywords (missing attendance logs, missing child records, supervision/ratio failures).
3. **Address, Entity & Network Clustering (20%)** — Multiple licensed facilities sharing one normalized street address, shared phone numbers across unrelated facilities, and shared umbrella/legal entities.
4. **Physical, GIS & Imagery Verification (15%)** — Interactive side-by-side **Satellite** & **360° Street View** inspection, state statutory indoor/outdoor sq-ft-per-child benchmarks (from HHS ACF), and nearby public park checks.
5. **Digital & Operational Footprint (10%)** — Presence and live reachability of a facility website, phone number validity/sharing, and operating-status consistency.
6. **Independent Cross-Checks & Triage (10%)** — Cross-program enrollment/nutrition overlaps and human-in-the-loop analyst visual verification checklists.

> **Important Framing & Guardrail:** High scores reflect **public-records anomalies and audit leads**, not proof of criminal fraud. Every indicator links back to its official government source record and includes false-positive mitigations (such as urban park-waiver checks and state-normalized scoring).

## Easiest-to-Hardest Nationwide Rollout
Datasets are ingested strictly from **easiest & most complete** machine-readable government APIs to **hardest** (PDF portals & state public-records requests):
- **Tier 1 (Live Official Open-Data APIs):** Massachusetts (Licensing + **C3 Grant Dollars**), Delaware (Licensing + **CACFP/Subsidy** + **Full Inspection Violations**), Texas (Licensing + **Subsidies + Severity-Graded Deficiencies + Websites**), Pennsylvania (Licensing + **Subsidies + Sanctions + Legal Entities**), New York (Licensing + **CACFP Cross-Match**), Washington (Licensing + **Subsidy Provider IDs**), Vermont (Licensing + Capacity/Contacts).
- **Tier 2 (Bulk CSV / Structured State Portals):** California, Florida, Minnesota (Calibration Benchmark + MDH Immunization Excel), Colorado, Illinois, Ohio, North Carolina, Georgia, and remaining structured portals.
- **Tier 3 (FOIA / Public-Records Imports):** Self-service CSV importer + pre-drafted 50-state public-records request templates for provider-level CCDF subsidy and CACFP reimbursement spreadsheets.

## Repository Structure
```text
fraud-map/
├── src/                    # Interactive US Map, Filters, Facility Dossier & Analyst Triage UI
├── server.js               # Node.js / Express API (live digital probes, FOIA CSV importer)
├── pipeline/               # Python 3.12 ETL, 50-state registry, clustering & 6-pillar scorer
│   ├── state_registry.py   # All 50 states + DC regulatory rules & easiest->hardest metadata
│   ├── ingest_tier1.py     # Live official Socrata API ingestors
│   ├── scoring.py          # Explainable 6-pillar risk scoring & clustering engine
│   ├── seed_firestore.py   # Publishes facilities & state summaries to Firestore; removes stale records
│   └── tests/              # Unit tests for scoring & clustering
├── docs/
│   ├── METHODOLOGY.md      # Full Minneapolis benchmark research & scoring math
│   └── FOIA_TEMPLATES.md   # State public-records request templates for CCDF & CACFP data
├── firebase-blueprint.json # Canonical Firestore data model
└── firestore.rules         # Security rules for public data & authenticated analyst reviews
```

## Quick Start (Local Development)
```bash
# 1. Install web/server dependencies
bun install   # or npm install

# 2. Run the Python Tier 1 nationwide ETL pipeline (pulls live official state open data)
python3 pipeline/ingest_tier1.py --per-state 50 --hifld-per-state 18

# 3. Run Python scoring unit tests
python3 -m unittest discover -s pipeline/tests

# 4. Build & run locally
bun run build
npm start
```

## CSV Import Access
Imports overwrite public figures, so only listed admins can run them. Set `IMPORT_ADMIN_EMAILS` (comma-separated Google account emails) in `.env` locally and on the Cloud Run service. If it is unset, all imports are refused.

## Publishing Data
The live map reads from Firestore, so regenerated data is not visible until it is seeded (requires `gcloud auth login`):
```bash
python3 pipeline/seed_firestore.py --list-stale   # read-only: live facilities no longer in the dataset
python3 pipeline/seed_firestore.py --prune        # publish, then permanently delete those stale facilities
```
Without `--prune`, facilities dropped from the dataset stay on the public map with their old scores.
