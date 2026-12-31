# Methodology & Calibration Research

## 1. Empirical Calibration Benchmark: Minneapolis / Minnesota Daycare Fraud (2015–2026)

Phase 1 detection criteria were derived from public audits, legislative hearings, and federal prosecutions in Minnesota—the most extensively investigated childcare subsidy ecosystem in the United States:

* **May 2025 HHS-OIG Federal Audit (`A-05-24-00001`):** Sampled 200 Minnesota Child Care Assistance Program (CCAP) payments from 2023 and found attendance-record flaws in **38 of 200** claims (~11% error rate), affecting an estimated **$231.4M across 1,150+ providers** (missing daily logs, missing sign-in/out times, unbilled absences).
* **2025–2026 Federal & State Enforcement:** Federal agents executed warrants at ~20 Twin Cities childcare centers in April 2026 (state disclosures showed **$67M+ paid to 9 raided centers**), followed by federal wire-fraud indictments and guilty pleas in May–July 2026.
* **Recurring Typologies Generalized Nationwide:**
  1. **Phantom Attendance & Capacity Saturation:** Billing near 100% licensed capacity or across overlapping shifts without matching sign-in logs or child enrollment files.
  2. **Copayment Waivers & Kickbacks:** Certifying mandatory copayment collection while waiving fees or paying parents to supply enrolled names (e.g., *Future Leaders Early Learning Center*, $4.6M CCAP + $854K nutrition fraud).
  3. **Chronic Violations Without Payment Cutoff:** Facilities accumulating dozens of citations (e.g., *Quality Learning Center*, 95 violations 2019–2023 including missing records for 16 children and conditional licensing) while continuing to collect public subsidies.
  4. **Cross-Program Stacking & Shared Networks:** Entities linked across CCDF childcare subsidies, USDA CACFP child nutrition, Medicaid/autism/home-health (NPPES), and SBA PPP loans—sharing addresses, phones, officers, or landlords.
  5. **Physical Storefront Mismatches & Ghost Operations:** Commercial strip-mall or office suites lacking visible daycare signage, covered/blacked-out windows, or absent play space without a nearby public park exemption.
  6. **Thin Digital & Independent Footprint:** Missing/broken websites, shared or disconnected phone numbers, and enrollment mismatches against independent state records (e.g., annual immunization headcounts).

---

## 2. Six-Pillar Composite Anomaly Score (0–100)

Each facility is scored transparently from **0 to 100** across six independent pillars (weights customizable live in the UI):

| Pillar | Default Weight | Core Signals |
| :--- | :---: | :--- |
| **1. Funding & Subsidy Intensity** | 25% | Accepts CCDF/CCAP vouchers, USDA CACFP food program, Head Start, or documented state grants; dollars per licensed capacity slot vs. state median; multi-program funding stack. |
| **2. Licensing, Inspections & Violations** | 20% | High/severe deficiency counts, adverse or corrective actions, permit conditions, negative sanctions, inspection gaps exceeding state cadence (only where the state publishes a full visit log), and pattern matches on ghost-site or enforcement language (no children present, denied entry, falsified or missing attendance records, revoked/suspended/conditional license). Routine classroom citations showing children present count as evidence *against* a ghost site. |
| **3. Address & Entity Clustering** | 20% | Multiple licensed facilities at one normalized street address (`coLocatedCount >= 2`), same phone number shared across unrelated facilities (`sharedPhoneCount >= 2`), and multi-site umbrella/legal entity concentration. |
| **4. Physical & Spatial Signals** | 15% | High licensed capacity relative to typical commercial suite footprints, missing/unverified physical cues, combined with analyst-verified Satellite & 360° Street View checklist items (`no playground`, `building mismatch`, `missing/covered signage`) mitigated by nearby public park proximity. |
| **5. Digital & Contact Footprint** | 10% | Missing or unreachable website, missing/invalid/shared phone number, missing contact email on commercial centers. |
| **6. Cross-Checks & Status Anomalies** | 10% | Temporary closure / probation / conditional status while listed active for subsidies, cross-program funding overlap (e.g., CCDF + CACFP), or unverified large-capacity commercial operation. |

### Risk Tiers
* **Critical (`60–100`):** Multiple compounding public-records anomalies across funding, compliance, and clustering/physical pillars — highest priority for human visual audit and records verification.
* **High (`42–59`):** Significant elevated signals across 2+ pillars (e.g., subsidy-funded facility with severe deficiencies or multi-facility address clustering).
* **Elevated (`24–41`):** Notable single-pillar or moderate multi-pillar signals worth monitoring.
* **Low (`0–23`):** Baseline public-records profile with no major automated anomalies.

---

## 3. Easiest-to-Hardest Nationwide Dataset Strategy

Rather than waiting for all 50 disparate state portals before launching, Fraud Map prioritizes ingestion by **machine readability and field completeness**:

1. **Tier 1 (Live Open-Data APIs — Highest Completeness):**
   * **Massachusetts (`MA`):** Official Socrata API (`dn4d-tjbb`) joined by `provider_number` with **actual Commonwealth C3 government grant dollars (`5722-nbhm`)**, pre-geocoded coordinates, voucher contracts, and umbrella organizations.
   * **Delaware (`DE`):** Official Socrata API (`iuzd-3dbt`) joined by `license_number` with **unannounced compliance inspection violations (`wb83-pkcv`)**, CACFP & Purchase of Care subsidy flags, and injury logs.
   * **Texas (`TX`):** Official HHSC CCL Socrata API (`bc5r-88dy`) with subsidy acceptance, severity-graded deficiencies (`high`, `medium_high`, `medium`, `low`), total inspections, corrective/adverse actions, permit conditions, websites, and phones.
   * **Pennsylvania (`PA`):** Official OCDEL Socrata API (`ajn5-kaxt`) with pre-geocoded points, subsidy agreements, Head Start, negative sanctions, legal entity names/addresses, and STAR ratings.
   * **New York (`NY`):** Official OCFS Socrata API (`cb42-qumz`) cross-matched with **NY CACFP Child & Adult Care Food Program participation (`dmn7-mpa8`)**, pre-geocoded points, capacity breakdowns, and direct inspection URLs.
   * **Washington (`WA`):** Official DCYF Socrata API (`was8-3ni8`) with pre-geocoded points, subsidy provider IDs (`sspsprovidernumber`), capacity, and primary contacts.
   * **Vermont (`VT`):** Official AHS Socrata API (`ctdw-tmfz`) with pre-geocoded points, license dates, capacity, phones, and emails.
2. **Tier 2 (Bulk Downloads & Structured Portals):** California (CDSS), Florida (DCF), Minnesota (DHS Lookup + MDH Immunization Excel), Colorado (`a9rr-k8mu`), New Jersey (`cru5-4rmm`), Illinois, Ohio, North Carolina, Georgia, and remaining structured state directories.
3. **Tier 3 (FOIA / Public-Records Payment Disclosures):** Provider-level CCDF subsidy payments and USDA CACFP reimbursement totals obtained via state public-records laws and uploaded via the in-app **FOIA CSV Importer**.

---

## 4. Legal, Ethical & False-Positive Guardrails

1. **No Criminal Accusations:** Every score and badge represents *public-records anomaly screening*—never an allegation of illegal conduct.
2. **Commercial Focus & Privacy:** State laws commonly protect home addresses and subsidy amounts of in-home family caregivers. Where states redact addresses or privacy rules apply, records are excluded or anonymized.
3. **Human-in-the-Loop Verification:** Visual imagery cues (no visible playground, storefront appearance) require human review via the **Analyst Verification Checklist** and explicitly check for urban park waivers and multi-tenant office buildings.
4. **Missing Data Is Not Evidence:** The Delaware compliance, Connecticut investigation, and Chicago failed-inspection feeds list only adverse records. A facility absent from them has no citations on file; it is never reported as uninspected.
5. **Assumed vs. Confirmed Subsidy:** California, Connecticut, New Jersey, Maryland, and HIFLD records carry no subsidy field. Participation is assumed for scoring and labeled as not confirmed.
6. **Source Provenance:** Every record displays its official government source agency, license ID, and last refresh timestamp.
