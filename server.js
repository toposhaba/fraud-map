import express from 'express';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { initializeApp, getApps, getApp } from 'firebase-admin/app';
import { getAuth as getAdminAuth } from 'firebase-admin/auth';
import { getFirestore as getAdminFirestore } from 'firebase-admin/firestore';
import { isImportAdmin } from './importAccess.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
try {
  process.loadEnvFile?.(path.join(__dirname, '.env'));
} catch (err) {
  if (err?.code !== 'ENOENT') throw err;
}

const firebaseConfig = JSON.parse(
  fs.readFileSync(path.join(__dirname, 'firebase-applet-config.json'), 'utf8')
);

const adminApp = getApps().length
  ? getApp()
  : initializeApp({ projectId: firebaseConfig.projectId });
const adminDb = getAdminFirestore(adminApp, firebaseConfig.firestoreDatabaseId);
const adminAuth = getAdminAuth(adminApp);

const app = express();
app.use(express.json({ limit: '512kb' }));

const STATE_RE = /^[A-Z]{2}$/;
const DATASET_TYPES = new Set(['ccdf_payments', 'cacfp_nutrition', 'inspections', 'licensing']);

function isPublicHttpUrl(raw) {
  if (typeof raw !== 'string' || !raw.trim()) return null;
  let candidate = raw.trim();
  if (!/^https?:\/\//i.test(candidate)) candidate = `https://${candidate}`;
  try {
    const u = new URL(candidate);
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
    const host = u.hostname.toLowerCase();
    if (
      host === 'localhost' ||
      host.endsWith('.local') ||
      host.endsWith('.internal') ||
      /^(\d{1,3}\.){3}\d{1,3}$/.test(host) ||
      host.includes(':')
    ) {
      return null;
    }
    return u.toString();
  } catch {
    return null;
  }
}

function cleanQueryName(name) {
  return String(name || '')
    .replace(/\b(INC|LLC|CORP|CORPORATION|LTD|CO|LP|LLP)\b\.?/gi, '')
    .replace(/[^a-zA-Z0-9\s&'-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 80);
}

function extractStreetNumber(addr) {
  const m = String(addr || '').trim().match(/^(\d+[A-Z]?)\b/i);
  return m ? m[1].toUpperCase() : '';
}

function digitsOnly(phone) {
  const d = String(phone || '').replace(/\D/g, '');
  return d.length === 11 && d.startsWith('1') ? d.slice(1) : d;
}

async function fetchJsonWithTimeout(url, options = {}, timeoutMs = 6000) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const resp = await fetch(url, {
      ...options,
      signal: ctrl.signal,
      headers: {
        'User-Agent': 'FraudMap-FederalValidator/1.1 (+https://github.com/toposhaba/fraud-map)',
        ...(options.headers || {}),
      },
    });
    if (!resp.ok) return { ok: false, status: resp.status, data: null };
    return { ok: true, status: resp.status, data: await resp.json() };
  } catch {
    return { ok: false, status: 0, data: null };
  } finally {
    clearTimeout(timer);
  }
}

app.get('/api/health', (_req, res) => {
  res.json({ status: 'ok', service: 'fraud-map' });
});

/**
 * Live Federal Cross-Validation:
 * 1. IRS Form 990 / Exempt Organizations (ProPublica Nonprofit Explorer API)
 * 2. USAspending.gov Federal Grants & Awards API
 * 3. CMS NPPES Federal Healthcare / Autism / Medicaid NPI Co-Location Registry
 */
app.post('/api/validate-federal', async (req, res) => {
  const { name, legalName, address, city, state, zipCode, phone } = req.body || {};
  const st = String(state || '').toUpperCase().trim();
  const primaryQuery = cleanQueryName(legalName && legalName.length >= 5 ? legalName : name);
  const fallbackQuery = cleanQueryName(name);
  const zip5 = String(zipCode || '').replace(/\D/g, '').slice(0, 5);
  const streetNum = extractStreetNumber(address);
  const targetPhone = digitsOnly(phone);

  if (!STATE_RE.test(st) || (!primaryQuery && !fallbackQuery)) {
    return res.status(400).json({ error: 'Valid state and facility name are required.' });
  }

  // Run all 3 federal cross-checks concurrently
  const irsPromise = (async () => {
    const q = primaryQuery || fallbackQuery;
    const searchUrl = `https://projects.propublica.org/nonprofits/api/v2/search.json?q=${encodeURIComponent(q)}&state%5Bid%5D=${st}`;
    let searchRes = await fetchJsonWithTimeout(searchUrl, {}, 6500);
    let orgs = searchRes.data?.organizations || [];

    if (orgs.length === 0 && fallbackQuery && fallbackQuery !== q) {
      const fbUrl = `https://projects.propublica.org/nonprofits/api/v2/search.json?q=${encodeURIComponent(fallbackQuery)}&state%5Bid%5D=${st}`;
      searchRes = await fetchJsonWithTimeout(fbUrl, {}, 6500);
      orgs = searchRes.data?.organizations || [];
    }

    if (!searchRes.ok) {
      return { status: 'unavailable', matches: [], searchUrl: `https://projects.propublica.org/nonprofits/search?q=${encodeURIComponent(q)}&state%5Bid%5D=${st}` };
    }

    const topOrgs = orgs.slice(0, 3);
    const enriched = await Promise.all(
      topOrgs.map(async (org) => {
        const ein = String(org.ein || '').replace(/\D/g, '');
        let latestFiling = null;
        if (ein) {
          const detail = await fetchJsonWithTimeout(`https://projects.propublica.org/nonprofits/api/v2/organizations/${ein}.json`, {}, 5500);
          const filings = detail.data?.filings_with_data || [];
          if (filings.length > 0) {
            const f = filings[0];
            latestFiling = {
              taxYear: f.tax_prd_yr,
              totalRevenue: Number(f.totrevenue) || 0,
              totalExpenses: Number(f.totfuncexpns) || 0,
              totalAssets: Number(f.totassetsend) || 0,
              pdfUrl: f.pdf_url || null,
            };
          }
        }
        return {
          ein,
          name: org.name,
          city: org.city,
          state: org.state,
          nteeCode: org.ntee_code || '',
          subsectionCode: org.subseccd || '',
          latestFiling,
          citationUrl: `https://projects.propublica.org/nonprofits/organizations/${ein}`,
        };
      })
    );

    return {
      status: enriched.length > 0 ? 'matched' : 'no_nonprofit_match',
      matches: enriched,
      searchUrl: `https://projects.propublica.org/nonprofits/search?q=${encodeURIComponent(q)}&state%5Bid%5D=${st}`,
    };
  })();

  const usaSpendingPromise = (async () => {
    const q = primaryQuery || fallbackQuery;
    const resp = await fetchJsonWithTimeout(
      'https://api.usaspending.gov/api/v2/search/spending_by_award/',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          fields: ['Award ID', 'Recipient Name', 'Award Amount', 'Awarding Agency', 'Description', 'generated_internal_id'],
          filters: {
            recipient_search_text: [q],
            recipient_locations: [{ country: 'USA', state: st }],
            award_type_codes: ['02', '03', '04', '05'],
          },
          limit: 5,
          sort: 'Award Amount',
          order: 'desc',
        }),
      },
      7500
    );

    if (!resp.ok) {
      return { status: 'unavailable', totalAwardAmount: 0, awards: [] };
    }
    const awards = (resp.data?.results || []).map((a) => ({
      awardId: a['Award ID'] || '',
      recipientName: a['Recipient Name'] || '',
      amount: Number(a['Award Amount']) || 0,
      agency: a['Awarding Agency'] || '',
      description: String(a['Description'] || '').slice(0, 140),
      citationUrl: a.generated_internal_id
        ? `https://www.usaspending.gov/award/${encodeURIComponent(a.generated_internal_id)}`
        : `https://www.usaspending.gov/search?keyword=${encodeURIComponent(q)}`,
    }));
    const totalAwardAmount = awards.reduce((sum, a) => sum + (a.amount > 0 ? a.amount : 0), 0);
    return {
      status: awards.length > 0 ? 'matched' : 'none_found',
      totalAwardAmount,
      awards,
    };
  })();

  const nppesPromise = (async () => {
    if (!zip5) {
      return { status: 'skipped', coLocatedProviders: [], totalInZip: 0 };
    }
    const nppesUrl = `https://npiregistry.cms.hhs.gov/api/?version=2.1&state=${st}&postal_code=${zip5}&limit=100`;
    const resp = await fetchJsonWithTimeout(nppesUrl, {}, 7000);
    if (!resp.ok) {
      return { status: 'unavailable', coLocatedProviders: [], totalInZip: 0 };
    }

    const results = resp.data?.results || [];
    const coLocated = [];

    for (const r of results) {
      const addrs = r.addresses || [];
      let matchReason = '';
      let matchedAddr = '';
      for (const a of addrs) {
        const aStreetNum = extractStreetNumber(a.address_1);
        const aPhone = digitsOnly(a.telephone_number);
        const aStreetFirstWord = String(a.address_1 || '').toUpperCase().split(/\s+/)[1] || '';
        const targetFirstWord = String(address || '').toUpperCase().split(/\s+/)[1] || '';

        if (streetNum && aStreetNum === streetNum && aStreetFirstWord && aStreetFirstWord === targetFirstWord) {
          matchReason = 'Same street address';
          matchedAddr = `${a.address_1 || ''}, ${a.city || ''}, ${a.state || ''}`;
          break;
        }
        if (targetPhone && targetPhone.length === 10 && aPhone === targetPhone) {
          matchReason = 'Same phone number';
          matchedAddr = `${a.address_1 || ''}, ${a.city || ''}, ${a.state || ''}`;
          break;
        }
      }

      if (matchReason) {
        const basic = r.basic || {};
        const tax = (r.taxonomies || [])[0] || {};
        const providerName =
          basic.organization_name ||
          [basic.first_name, basic.last_name].filter(Boolean).join(' ') ||
          'Registered NPI Provider';
        coLocated.push({
          npi: String(r.number || ''),
          providerName,
          taxonomy: tax.desc || 'Healthcare / Medicaid Provider',
          matchReason,
          address: matchedAddr,
          citationUrl: `https://npiregistry.cms.hhs.gov/provider-view/${encodeURIComponent(String(r.number || ''))}`,
        });
      }
    }

    return {
      status: coLocated.length > 0 ? 'colocation_detected' : 'none_found',
      coLocatedProviders: coLocated.slice(0, 6),
      totalInZip: results.length,
    };
  })();

  const [irs, usaSpending, nppes] = await Promise.all([irsPromise, usaSpendingPromise, nppesPromise]);

  return res.json({
    checkedAt: new Date().toISOString(),
    irs,
    usaSpending,
    nppes,
  });
});

/**
 * AI Visual & Spatial Pre-Screening for the Analyst Verification Checklist:
 * - Uses Gemini 2.5 Flash Vision on live Esri World Imagery satellite + OSM building/park data when GEMINI_API_KEY is set
 * - Otherwise runs live OpenStreetMap spatial/building/playground + compliance triage so any facility gets instant structured pre-fill
 */
app.post('/api/ai-assess', async (req, res) => {
  const {
    id,
    name = '',
    address = '',
    city = '',
    state = '',
    lat,
    lng,
    capacity = 0,
    violationCount = 0,
    coLocatedCount = 1,
    acceptsSubsidy = false,
  } = req.body || {};

  const latNum = Number(lat);
  const lngNum = Number(lng);
  if (!Number.isFinite(latNum) || !Number.isFinite(lngNum)) {
    return res.status(400).json({ error: 'Valid lat and lng are required.' });
  }

  // 1. Live OpenStreetMap spatial & landuse context (playgrounds, parks, schools/churches/childcare POIs, industrial zoning)
  let onSitePlayground = false;
  let nearbyParks = [];
  let matchedAmenities = [];
  let industrialSignals = false;

  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 5500);
  try {
    const q = `[out:json][timeout:4];(
      node["leisure"~"playground|park"](around:400,${latNum},${lngNum});
      way["leisure"~"playground|park"](around:400,${latNum},${lngNum});
      node["amenity"~"childcare|kindergarten|school|place_of_worship|community_centre"](around:120,${latNum},${lngNum});
      way["amenity"~"childcare|kindergarten|school|place_of_worship|community_centre"](around:120,${latNum},${lngNum});
      way["landuse"~"industrial|commercial|retail"](around:80,${latNum},${lngNum});
    );out center tags 20;`;
    const osmResp = await fetch('https://overpass-api.de/api/interpreter', {
      method: 'POST',
      signal: ctrl.signal,
      headers: {
        'Content-Type': 'application/x-www-form-urlencoded',
        'User-Agent': 'FraudMap-AIVisualScreener/1.1',
      },
      body: `data=${encodeURIComponent(q)}`,
    });
    if (osmResp.ok) {
      const osmData = await osmResp.json();
      for (const el of osmData.elements || []) {
        const pLat = el.lat ?? el.center?.lat;
        const pLng = el.lon ?? el.center?.lon;
        const dMeters =
          Number.isFinite(pLat) && Number.isFinite(pLng)
            ? Math.round(
                Math.hypot(
                  (pLat - latNum) * 111320,
                  (pLng - lngNum) * 111320 * Math.cos((latNum * Math.PI) / 180)
                )
              )
            : 999;
        const tags = el.tags || {};
        if (tags.leisure === 'playground' && dMeters <= 80) onSitePlayground = true;
        if (tags.leisure === 'park' || tags.leisure === 'playground') {
          nearbyParks.push({ name: tags.name || tags.leisure, distanceMeters: dMeters });
        }
        if (tags.amenity) {
          matchedAmenities.push(`${tags.amenity}${tags.name ? ` (${tags.name})` : ''}`);
        }
        if (tags.landuse === 'industrial') industrialSignals = true;
      }
      nearbyParks.sort((a, b) => a.distanceMeters - b.distanceMeters);
    }
  } catch {
    // Non-fatal; continue with available signals
  } finally {
    clearTimeout(timer);
  }

  const nowIso = new Date().toISOString();

  // 2. If GEMINI_API_KEY is available, fetch Esri World Imagery satellite photo and run live Gemini 2.5 Flash Vision
  const geminiKey = process.env.GEMINI_API_KEY;
  if (geminiKey) {
    try {
      const dlat = 0.00075;
      const dlng = dlat / Math.max(0.2, Math.cos((latNum * Math.PI) / 180));
      const bbox = `${lngNum - dlng},${latNum - dlat},${lngNum + dlng},${latNum + dlat}`;
      const satUrl = `https://services.arcgisonline.com/arcgis/rest/services/World_Imagery/MapServer/export?bbox=${encodeURIComponent(bbox)}&bboxSR=4326&imageSR=4326&size=512,512&format=jpg&f=image`;
      const satResp = await fetch(satUrl);
      if (satResp.ok) {
        const satBase64 = Buffer.from(await satResp.arrayBuffer()).toString('base64');
        const prompt = `You are a civic oversight analyst visually inspecting satellite imagery for a licensed childcare center.
Facility: "${name}" at "${address}, ${city}, ${state}" (Licensed capacity: ${capacity} children; ${violationCount} citations; ${coLocatedCount} facilities at address).
OSM nearby context: onSitePlayground=${onSitePlayground}, nearbyParks=${JSON.stringify(nearbyParks.slice(0, 3))}, amenities=${JSON.stringify(matchedAmenities.slice(0, 4))}.
Inspect the center building in the satellite image and return STRICT JSON only with keys:
- playgroundVisible: one of "yes", "no", "park_nearby", "unknown"
- signageMatches: "unknown" (cannot read street signage from satellite alone)
- buildingLooksLikeDaycare: one of "yes", "no", "unknown"
- suggestedStatus: one of "needs_field_check", "escalated", "cleared", "unreviewed"
- confidence: one of "high", "medium", "low"
- reasoning: concise 2-sentence factual observation referencing the building layout, parking/drop-off, and outdoor play area.`;

        const gResp = await fetch(
          `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${encodeURIComponent(geminiKey)}`,
          {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              contents: [
                {
                  parts: [
                    { text: prompt },
                    { inline_data: { mime_type: 'image/jpeg', data: satBase64 } },
                  ],
                },
              ],
              generationConfig: { responseMimeType: 'application/json' },
            }),
          }
        );
        if (gResp.ok) {
          const gData = await gResp.json();
          const txt = gData?.candidates?.[0]?.content?.parts?.[0]?.text || '';
          const parsed = JSON.parse(txt);
          return res.json({
            playgroundVisible: ['yes', 'no', 'park_nearby', 'unknown'].includes(parsed.playgroundVisible)
              ? parsed.playgroundVisible
              : 'unknown',
            signageMatches: ['yes', 'no', 'covered_or_misspelled', 'unknown'].includes(parsed.signageMatches)
              ? parsed.signageMatches
              : 'unknown',
            buildingLooksLikeDaycare: ['yes', 'no', 'unknown'].includes(parsed.buildingLooksLikeDaycare)
              ? parsed.buildingLooksLikeDaycare
              : 'unknown',
            suggestedStatus: ['needs_field_check', 'escalated', 'cleared', 'unreviewed'].includes(parsed.suggestedStatus)
              ? parsed.suggestedStatus
              : 'needs_field_check',
            confidence: ['high', 'medium', 'low'].includes(parsed.confidence) ? parsed.confidence : 'medium',
            reasoning: String(parsed.reasoning || '').slice(0, 600),
            assessedBy: 'Gemini 2.5 Flash Vision (Live Satellite + OSM)',
            assessedAt: nowIso,
          });
        }
      }
    } catch (err) {
      console.warn('Gemini vision fallback to spatial screener:', err?.message || err);
    }
  }

  // 3. Deterministic Live Spatial + Records Pre-Screen (zero-key fallback using real OSM & facility metadata)
  const nameUpper = String(name).toUpperCase();
  const addrUpper = String(address).toUpperCase();
  const isInstitution =
    /\b(CHURCH|BAPTIST|METHODIST|LUTHERAN|CATHOLIC|YMCA|YWCA|BOYS & GIRLS|ELEMENTARY|SCHOOL|COMMUNITY CENTER|JCC|HEAD START|ACADEMY)\b/.test(
      nameUpper
    ) || matchedAmenities.some((a) => /school|kindergarten|childcare|place_of_worship|community_centre/.test(a));
  const isSuiteOrStrip = /\b(STE|SUITE|UNIT|PLAZA|MALL|BLDG|FLOOR|FL)\b/.test(addrUpper);

  let playgroundVisible = 'unknown';
  if (onSitePlayground) playgroundVisible = 'yes';
  else if (nearbyParks.length > 0) playgroundVisible = 'park_nearby';
  else if (isSuiteOrStrip || industrialSignals) playgroundVisible = 'no';

  let buildingLooksLikeDaycare = 'unknown';
  if (industrialSignals) buildingLooksLikeDaycare = 'no';
  else if (isInstitution) buildingLooksLikeDaycare = 'yes';

  let suggestedStatus = 'needs_field_check';
  if (industrialSignals || (coLocatedCount >= 2 && violationCount >= 4) || (isSuiteOrStrip && violationCount >= 5)) {
    suggestedStatus = 'escalated';
  } else if (isInstitution && violationCount === 0 && coLocatedCount === 1) {
    suggestedStatus = 'cleared';
  }

  const parts = [];
  if (onSitePlayground) parts.push('OpenStreetMap maps an on-site playground within 80m.');
  else if (nearbyParks.length > 0)
    parts.push(`Nearest mapped public park/playground is ${nearbyParks[0].name} (${nearbyParks[0].distanceMeters}m away).`);
  else parts.push('No mapped playground or public park detected within 400m on OpenStreetMap—inspect Satellite view.');

  if (isInstitution) parts.push(`Address/name aligns with an established institutional facility (${matchedAmenities[0] || 'school/church/community site'}).`);
  else if (industrialSignals) parts.push('OSM flags industrial landuse nearby—verify commercial suitability in Street View.');
  else if (isSuiteOrStrip) parts.push(`Commercial suite/building address (${address}) with ${capacity} licensed slots—confirm exterior daycare signage in Street View.`);

  if (coLocatedCount >= 2) parts.push(`Co-located with ${coLocatedCount} licensed facilities at this street address.`);
  if (acceptsSubsidy && violationCount >= 3) parts.push(`Subsidy-eligible site with ${violationCount} recorded citations.`);

  return res.json({
    id,
    playgroundVisible,
    signageMatches: 'unknown',
    buildingLooksLikeDaycare,
    suggestedStatus,
    confidence: onSitePlayground || isInstitution || industrialSignals ? 'medium' : 'low',
    reasoning: parts.join(' '),
    assessedBy: 'Spatial + OSM Pre-Screener (Inspect Satellite & Street View to confirm)',
    assessedAt: nowIso,
  });
});

app.post('/api/verify-digital', async (req, res) => {
  const { website, lat, lng } = req.body || {};
  const result = {
    websiteCheck: null,
    nearbyParks: [],
    parkCheckStatus: 'skipped',
  };

  const cleanUrl = isPublicHttpUrl(website);
  if (cleanUrl) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 4500);
    try {
      const resp = await fetch(cleanUrl, {
        method: 'GET',
        redirect: 'follow',
        signal: ctrl.signal,
        headers: { 'User-Agent': 'FraudMap-PublicVerifier/1.0' },
      });
      const text = (await resp.text()).slice(0, 12000);
      const titleMatch = text.match(/<title[^>]*>([^<]{1,120})<\/title>/i);
      result.websiteCheck = {
        reachable: resp.ok,
        statusCode: resp.status,
        finalUrl: resp.url,
        title: titleMatch ? titleMatch[1].replace(/\s+/g, ' ').trim() : '',
      };
    } catch (err) {
      result.websiteCheck = {
        reachable: false,
        statusCode: 0,
        finalUrl: cleanUrl,
        error: err?.name === 'AbortError' ? 'Timed out (4.5s)' : 'Connection failed / unreachable',
      };
    } finally {
      clearTimeout(timer);
    }
  } else {
    result.websiteCheck = {
      reachable: false,
      statusCode: 0,
      error: 'No valid public website URL listed in licensing record',
    };
  }

  const latNum = Number(lat);
  const lngNum = Number(lng);
  if (Number.isFinite(latNum) && Number.isFinite(lngNum) && Math.abs(latNum) <= 90 && Math.abs(lngNum) <= 180) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 5000);
    try {
      const query = `[out:json][timeout:4];(node["leisure"~"park|playground"](around:400,${latNum},${lngNum});way["leisure"~"park|playground"](around:400,${latNum},${lngNum}););out center 5;`;
      const resp = await fetch('https://overpass-api.de/api/interpreter', {
        method: 'POST',
        signal: ctrl.signal,
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded',
          'User-Agent': 'FraudMap-PublicVerifier/1.0',
        },
        body: `data=${encodeURIComponent(query)}`,
      });
      if (resp.ok) {
        const data = await resp.json();
        const parks = (data.elements || [])
          .map((el) => {
            const pLat = el.lat ?? el.center?.lat;
            const pLng = el.lon ?? el.center?.lon;
            if (!Number.isFinite(pLat) || !Number.isFinite(pLng)) return null;
            const dLat = (pLat - latNum) * 111320;
            const dLng = (pLng - lngNum) * 111320 * Math.cos((latNum * Math.PI) / 180);
            const meters = Math.round(Math.hypot(dLat, dLng));
            return {
              name: el.tags?.name || (el.tags?.leisure === 'playground' ? 'Public Playground' : 'Public Park'),
              type: el.tags?.leisure || 'park',
              distanceMeters: meters,
            };
          })
          .filter(Boolean)
          .sort((a, b) => a.distanceMeters - b.distanceMeters)
          .slice(0, 4);
        result.nearbyParks = parks;
        result.parkCheckStatus = 'ok';
      } else {
        result.parkCheckStatus = 'unavailable';
      }
    } catch {
      result.parkCheckStatus = 'unavailable';
    } finally {
      clearTimeout(timer);
    }
  }

  return res.json(result);
});

app.post('/api/import-csv', async (req, res) => {
  const authHeader = req.headers.authorization || '';
  const match = authHeader.match(/^Bearer\s+(.+)$/i);
  if (!match) {
    return res.status(401).json({ error: 'Authentication required. Please sign in with Google first.' });
  }

  let decoded;
  try {
    decoded = await adminAuth.verifyIdToken(match[1]);
  } catch {
    return res.status(401).json({ error: 'Invalid or expired authentication token.' });
  }
  if (!isImportAdmin(decoded)) {
    return res.status(403).json({ error: 'This account is not authorized to import data.' });
  }

  const state = String(req.body?.state || '').toUpperCase().trim();
  const datasetType = String(req.body?.datasetType || 'ccdf_payments').trim();
  const fileName = String(req.body?.fileName || 'upload.csv').slice(0, 200);
  const rows = Array.isArray(req.body?.rows) ? req.body.rows.slice(0, 200) : [];

  if (!STATE_RE.test(state) || !DATASET_TYPES.has(datasetType) || rows.length === 0) {
    return res.status(400).json({ error: 'Provide a valid 2-letter state, datasetType, and 1–200 CSV rows.' });
  }

  try {
    const snap = await adminDb.collection('facilities').where('state', '==', state).get();
    const byLicense = new Map();
    const byName = new Map();
    snap.forEach((docSnap) => {
      const d = docSnap.data();
      if (d.licenseNumber) byLicense.set(String(d.licenseNumber).trim().toUpperCase(), docSnap.ref);
      if (d.name) byName.set(String(d.name).replace(/[^A-Z0-9]/gi, '').toUpperCase(), docSnap.ref);
    });

    const batch = adminDb.batch();
    let matchedCount = 0;
    const nowIso = new Date().toISOString();

    for (const row of rows) {
      const licKey = String(row.licenseNumber || '').trim().toUpperCase();
      const nameKey = String(row.facilityName || '').replace(/[^A-Z0-9]/gi, '').toUpperCase();
      const ref = (licKey && byLicense.get(licKey)) || (nameKey && byName.get(nameKey));
      if (!ref) continue;

      const funding = Number(row.annualFunding);
      const violations = Number(row.violationCount);
      const program = String(row.fundingProgram || (datasetType === 'cacfp_nutrition' ? 'USDA CACFP (FOIA Import)' : 'CCDF Subsidy (FOIA Import)')).slice(0, 80);

      const updates = { updatedAt: nowIso };
      if (Number.isFinite(funding) && funding > 0) {
        updates.estimatedAnnualFunding = funding;
        updates.verifiedTotalFunding = funding;
        updates.acceptsSubsidy = true;
        updates.fundingPrograms = [program];
      }
      if (Number.isFinite(violations) && violations >= 0) {
        updates.violationCount = Math.round(violations);
      }

      batch.update(ref, updates);
      matchedCount += 1;
    }

    const importRef = adminDb.collection('importBatches').doc();
    batch.set(importRef, {
      ownerId: decoded.uid,
      ownerEmail: decoded.email || '',
      state,
      datasetType,
      fileName,
      totalRows: rows.length,
      matchedCount,
      createdAt: nowIso,
    });

    await batch.commit();
    return res.json({
      ok: true,
      batchId: importRef.id,
      totalRows: rows.length,
      matchedCount,
    });
  } catch (err) {
    console.error('CSV import failed:', err);
    return res.status(500).json({ error: 'Failed to process FOIA CSV import.' });
  }
});

const distDir = path.join(__dirname, 'dist');
app.use(express.static(distDir));
app.use((req, res, next) => {
  if (req.method !== 'GET' || req.path.startsWith('/api/')) return next();
  return res.sendFile(path.join(distDir, 'index.html'), (err) => {
    if (err) next();
  });
});

const portArg = process.argv.find((a) => a.startsWith('--port='))?.split('=')[1];
const port = Number(process.env.PORT || portArg) || 8080;
const host = process.env.K_SERVICE ? '0.0.0.0' : '127.0.0.1';
app.listen(port, host, () => {
  const displayHost = process.env.K_SERVICE ? host : 'localhost';
  console.log(`Fraud Map listening on http://${displayHost}:${port}`);
});
