import express from 'express';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { initializeApp, getApps, getApp } from 'firebase-admin/app';
import { getAuth as getAdminAuth } from 'firebase-admin/auth';
import { getFirestore as getAdminFirestore } from 'firebase-admin/firestore';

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

app.get('/api/health', (_req, res) => {
  res.json({ status: 'ok', service: 'fraud-map' });
});

app.post('/api/verify-digital', async (req, res) => {
  const { website, lat, lng } = req.body || {};
  const result = {
    websiteCheck: null,
    nearbyParks: [],
    parkCheckStatus: 'skipped',
  };

  // 1. Live Website Reachability Check (SSRF-safe public hosts only)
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

  // 2. Nearby Public Park / Playground Check (OpenStreetMap Overpass API within 400m)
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
