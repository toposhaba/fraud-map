import React, { useEffect, useState } from 'react';
import {
  X,
  ExternalLink,
  Satellite,
  Eye,
  Building2,
  ShieldAlert,
  Globe,
  Phone,
  Trees,
  CheckCircle2,
  Loader2,
  Save,
} from 'lucide-react';
import { addDoc, collection, query, where, getDocs } from 'firebase/firestore';
import type { User } from 'firebase/auth';
import { db, handleFirestoreError, OperationType } from '../firebase';
import type { AuditReview, Facility, RiskTier } from '../types';

interface ScoredFacility extends Facility {
  liveScore: number;
  liveTier: RiskTier;
}

interface FacilityDossierProps {
  facility: ScoredFacility;
  allFacilities: ScoredFacility[];
  user: User | null;
  onClose: () => void;
  onSelectFacility: (facility: ScoredFacility) => void;
  onRequireSignIn: () => Promise<User | null>;
}

interface DigitalProbeResult {
  websiteCheck: {
    reachable: boolean;
    statusCode: number;
    finalUrl?: string;
    title?: string;
    error?: string;
  } | null;
  nearbyParks: { name: string; type: string; distanceMeters: number }[];
  parkCheckStatus: string;
}

const PILLAR_META = [
  { key: 'funding', label: 'Gov Funding & Subsidies' },
  { key: 'compliance', label: 'Inspections & Violations' },
  { key: 'clustering', label: 'Address / Entity Clustering' },
  { key: 'physical', label: 'Physical / Space Ratio' },
  { key: 'digital', label: 'Website & Phone Footprint' },
  { key: 'crosscheck', label: 'Compounding Cross-Checks' },
] as const;

export function FacilityDossier({
  facility,
  allFacilities,
  user,
  onClose,
  onSelectFacility,
  onRequireSignIn,
}: FacilityDossierProps) {
  const apiKey = import.meta.env.VITE_GOOGLE_MAPS_API_KEY || '';
  const [imageryTab, setImageryTab] = useState<'split' | 'satellite' | 'streetview'>('split');
  const [probing, setProbing] = useState(false);
  const [probeResult, setProbeResult] = useState<DigitalProbeResult | null>(null);

  // Analyst visual audit checklist state
  const [status, setStatus] = useState<AuditReview['status']>('needs_field_check');
  const [playgroundVisible, setPlaygroundVisible] = useState<AuditReview['playgroundVisible']>('unknown');
  const [signageMatches, setSignageMatches] = useState<AuditReview['signageMatches']>('unknown');
  const [buildingLooksLikeDaycare, setBuildingLooksLikeDaycare] =
    useState<AuditReview['buildingLooksLikeDaycare']>('unknown');
  const [websiteVerified, setWebsiteVerified] = useState<AuditReview['websiteVerified']>('unknown');
  const [phoneVerified, setPhoneVerified] = useState<AuditReview['phoneVerified']>('unknown');
  const [isPublic, setIsPublic] = useState(true);
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [existingReviews, setExistingReviews] = useState<AuditReview[]>([]);

  // Reset probe and fetch community/own audit reviews when facility changes
  useEffect(() => {
    setProbeResult(null);
    setSaveMessage(null);
    setNotes('');

    let cancelled = false;
    async function loadReviews() {
      try {
        const publicQuery = query(
          collection(db, 'audits'),
          where('facilityId', '==', facility.id),
          where('isPublic', '==', true)
        );
        const pubSnap = await getDocs(publicQuery);
        const list: AuditReview[] = pubSnap.docs.map((d) => ({ id: d.id, ...(d.data() as AuditReview) }));

        if (user) {
          const ownQuery = query(
            collection(db, 'audits'),
            where('facilityId', '==', facility.id),
            where('ownerId', '==', user.uid)
          );
          const ownSnap = await getDocs(ownQuery);
          const seen = new Set(list.map((r) => r.id));
          ownSnap.docs.forEach((d) => {
            if (!seen.has(d.id)) list.push({ id: d.id, ...(d.data() as AuditReview) });
          });
        }

        list.sort((a, b) => (b.updatedAt || '').localeCompare(a.updatedAt || ''));
        if (!cancelled) setExistingReviews(list);
      } catch (err) {
        if (!cancelled) console.warn('Could not load audit reviews:', err);
      }
    }
    loadReviews();
    return () => {
      cancelled = true;
    };
  }, [facility.id, user]);

  const linkedFacilities = facility.linkedEntityIds
    .map((id) => allFacilities.find((f) => f.id === id))
    .filter((f): f is ScoredFacility => Boolean(f));

  async function runLiveProbe() {
    setProbing(true);
    try {
      const resp = await fetch('/api/verify-digital', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          website: facility.website,
          lat: facility.lat,
          lng: facility.lng,
          facilityName: facility.name,
          city: facility.city,
          state: facility.state,
        }),
      });
      if (resp.ok) {
        const data = (await resp.json()) as DigitalProbeResult;
        setProbeResult(data);
        if (data.websiteCheck?.reachable) setWebsiteVerified('active');
        else setWebsiteVerified('none_or_broken');
        if (data.nearbyParks.length > 0 && playgroundVisible === 'unknown') {
          setPlaygroundVisible('park_nearby');
        }
      }
    } finally {
      setProbing(false);
    }
  }

  async function handleSaveAudit(e: React.FormEvent) {
    e.preventDefault();
    setSaveMessage(null);
    let activeUser = user;
    if (!activeUser) {
      activeUser = await onRequireSignIn();
      if (!activeUser) return;
    }

    setSaving(true);
    const nowIso = new Date().toISOString();
    const payload: AuditReview = {
      ownerId: activeUser.uid,
      reviewerLabel: (activeUser.displayName || 'Verified Analyst').slice(0, 80),
      facilityId: facility.id,
      facilityName: facility.name.slice(0, 240),
      state: facility.state,
      status,
      isPublic,
      playgroundVisible,
      signageMatches,
      buildingLooksLikeDaycare,
      websiteVerified,
      phoneVerified,
      notes: notes.trim().slice(0, 2000),
      createdAt: nowIso,
      updatedAt: nowIso,
    };

    try {
      const docRef = await addDoc(collection(db, 'audits'), payload);
      setExistingReviews((prev) => [{ id: docRef.id, ...payload }, ...prev]);
      setNotes('');
      setSaveMessage('Verification saved to analyst log.');
    } catch (err) {
      try {
        handleFirestoreError(err, OperationType.CREATE, 'audits');
      } catch (wrapped) {
        setSaveMessage(wrapped instanceof Error ? wrapped.message : 'Failed to save audit review.');
      }
    } finally {
      setSaving(false);
    }
  }

  const satEmbedUrl = apiKey
    ? `https://www.google.com/maps/embed/v1/view?key=${encodeURIComponent(apiKey)}&center=${facility.lat},${facility.lng}&zoom=19&maptype=satellite`
    : '';
  const svEmbedUrl = apiKey
    ? `https://www.google.com/maps/embed/v1/streetview?key=${encodeURIComponent(apiKey)}&location=${facility.lat},${facility.lng}&fov=85`
    : '';

  return (
    <section className="w-full lg:w-[480px] xl:w-[540px] flex-shrink-0 border-l border-slate-800 bg-slate-950 flex flex-col h-full overflow-hidden z-20 shadow-2xl">
      {/* Sticky Header */}
      <div className="p-4 border-b border-slate-800 flex items-start justify-between gap-3 bg-slate-900/90">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-[11px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
              {facility.state} · #{facility.licenseNumber || facility.id}
            </span>
            <span
              className={`text-[11px] font-bold uppercase px-2 py-0.5 rounded ${
                facility.liveTier === 'critical'
                  ? 'bg-red-500/20 text-red-300'
                  : facility.liveTier === 'high'
                    ? 'bg-orange-500/20 text-orange-300'
                    : facility.liveTier === 'elevated'
                      ? 'bg-amber-500/20 text-amber-300'
                      : 'bg-emerald-500/20 text-emerald-300'
              }`}
            >
              Score {facility.liveScore.toFixed(1)} · {facility.liveTier}
            </span>
          </div>
          <h2 className="mt-1 text-base font-bold text-white leading-snug">{facility.name}</h2>
          <p className="text-xs text-slate-400">
            {facility.address}, {facility.city}, {facility.state} {facility.zipCode}
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 cursor-pointer"
          aria-label="Close dossier"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      {/* Scrollable Body */}
      <div className="flex-1 overflow-y-auto p-4 space-y-5">
        {/* Guardrail Notice */}
        <div className="rounded-lg bg-amber-950/40 border border-amber-500/30 px-3 py-2 text-[11px] text-amber-200 flex items-start gap-2">
          <ShieldAlert className="w-4 h-4 text-amber-400 flex-shrink-0 mt-0.5" />
          <span>
            <strong>Audit Lead Screening Only:</strong> Scores reflect public-records patterns (funding, citations,
            shared addresses, or missing digital cues) and require visual &amp; field verification.
          </span>
        </div>

        {/* Visual Imagery Verification Studio (Satellite + 360° Street View) */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300 flex items-center gap-1.5">
              <Satellite className="w-3.5 h-3.5 text-sky-400" />
              <span>Satellite &amp; Street View Verification</span>
            </h3>
            <div className="flex items-center gap-1 text-[11px]">
              {(['split', 'satellite', 'streetview'] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => setImageryTab(t)}
                  className={`px-2 py-0.5 rounded capitalize cursor-pointer ${
                    imageryTab === t ? 'bg-sky-600 text-white' : 'bg-slate-800 text-slate-400 hover:text-white'
                  }`}
                >
                  {t}
                </button>
              ))}
            </div>
          </div>

          {apiKey ? (
            <div className={`grid gap-2 ${imageryTab === 'split' ? 'grid-cols-2' : 'grid-cols-1'}`}>
              {(imageryTab === 'split' || imageryTab === 'satellite') && (
                <div className="rounded-lg overflow-hidden border border-slate-700 bg-slate-900">
                  <div className="px-2 py-1 text-[10px] font-semibold text-slate-300 bg-slate-900 border-b border-slate-800 flex items-center gap-1">
                    <Satellite className="w-3 h-3 text-sky-400" />
                    <span>Satellite (Check Playground / Building)</span>
                  </div>
                  <iframe
                    title={`Satellite view of ${facility.name}`}
                    src={satEmbedUrl}
                    className="w-full h-44 border-0"
                    loading="lazy"
                    referrerPolicy="no-referrer-when-downgrade"
                  />
                </div>
              )}
              {(imageryTab === 'split' || imageryTab === 'streetview') && (
                <div className="rounded-lg overflow-hidden border border-slate-700 bg-slate-900">
                  <div className="px-2 py-1 text-[10px] font-semibold text-slate-300 bg-slate-900 border-b border-slate-800 flex items-center gap-1">
                    <Eye className="w-3 h-3 text-emerald-400" />
                    <span>360° Street View (Check Signage / Storefront)</span>
                  </div>
                  <iframe
                    title={`Street View of ${facility.name}`}
                    src={svEmbedUrl}
                    className="w-full h-44 border-0"
                    loading="lazy"
                    referrerPolicy="no-referrer-when-downgrade"
                  />
                </div>
              )}
            </div>
          ) : (
            <div className="text-xs text-slate-400 p-3 rounded border border-slate-800">
              Satellite and Street View embeds require a Maps API Client Key.
            </div>
          )}

          {/* Statutory Space Benchmark */}
          {facility.capacity > 0 && (
            <div className="text-[11px] bg-slate-900 border border-slate-800 rounded-lg px-3 py-2 text-slate-300">
              Licensed capacity <strong>{facility.capacity} children</strong> → {facility.state} statutory minimums
              typically require <strong>~{(facility.requiredIndoorSqFt || facility.capacity * 35).toLocaleString()} sq ft</strong> indoor
              space and <strong>~{(facility.requiredOutdoorSqFt || facility.capacity * 75).toLocaleString()} sq ft</strong> outdoor play
              area (or an approved nearby park).
            </div>
          )}
        </div>

        {/* Live Website, Phone & Nearby Park Verification Probe */}
        <div className="rounded-xl bg-slate-900 border border-slate-800 p-3.5 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300">
              Digital Footprint &amp; Park Proximity
            </h3>
            <button
              type="button"
              onClick={runLiveProbe}
              disabled={probing}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-white text-[11px] font-semibold cursor-pointer"
            >
              {probing ? <Loader2 className="w-3 h-3 animate-spin" /> : <Globe className="w-3 h-3" />}
              <span>{probing ? 'Checking...' : 'Run Live Web & Park Check'}</span>
            </button>
          </div>

          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="bg-slate-950 rounded-lg p-2.5 border border-slate-800">
              <div className="text-[10px] uppercase text-slate-500 flex items-center gap-1">
                <Globe className="w-3 h-3" /> Website
              </div>
              <div className="mt-1 font-medium text-slate-200 truncate">
                {facility.website ? (
                  <a
                    href={facility.website.startsWith('http') ? facility.website : `https://${facility.website}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-sky-400 hover:underline flex items-center gap-1"
                  >
                    <span className="truncate">{facility.website}</span>
                    <ExternalLink className="w-3 h-3 flex-shrink-0" />
                  </a>
                ) : (
                  <span className="text-amber-300">None listed in state record</span>
                )}
              </div>
            </div>

            <div className="bg-slate-950 rounded-lg p-2.5 border border-slate-800">
              <div className="text-[10px] uppercase text-slate-500 flex items-center gap-1">
                <Phone className="w-3 h-3" /> Contact Phone
              </div>
              <div className="mt-1 font-medium text-slate-200">
                {facility.phone || <span className="text-rose-300">Missing phone</span>}
              </div>
              {facility.sharedPhoneCount >= 2 && (
                <div className="text-[10px] text-rose-300 mt-0.5">
                  Shared across {facility.sharedPhoneCount} facilities
                </div>
              )}
            </div>
          </div>

          {probeResult && (
            <div className="space-y-2 pt-1 border-t border-slate-800 text-[11px]">
              <div className="flex items-center justify-between">
                <span className="text-slate-400">Live Website Probe:</span>
                {probeResult.websiteCheck?.reachable ? (
                  <span className="text-emerald-300 font-semibold">
                    Reachable (HTTP {probeResult.websiteCheck.statusCode})
                    {probeResult.websiteCheck.title ? ` — “${probeResult.websiteCheck.title.slice(0, 40)}”` : ''}
                  </span>
                ) : (
                  <span className="text-amber-300">
                    {probeResult.websiteCheck?.error || 'Unreachable'}
                  </span>
                )}
              </div>
              <div className="flex items-start justify-between gap-2">
                <span className="text-slate-400 flex items-center gap-1">
                  <Trees className="w-3.5 h-3.5 text-emerald-400" /> Parks &lt;400m:
                </span>
                {probeResult.nearbyParks.length > 0 ? (
                  <span className="text-emerald-300 text-right">
                    {probeResult.nearbyParks
                      .map((p) => `${p.name} (${p.distanceMeters}m)`)
                      .join(', ')}
                  </span>
                ) : (
                  <span className="text-slate-400">
                    {probeResult.parkCheckStatus === 'ok'
                      ? 'No mapped park/playground within 400m'
                      : 'OpenStreetMap park lookup busy'}
                  </span>
                )}
              </div>
            </div>
          )}
        </div>

        {/* 6-Pillar Breakdown & Signals */}
        <div className="space-y-2.5">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300">
            6-Pillar Anomaly Breakdown
          </h3>
          <div className="space-y-1.5">
            {PILLAR_META.map(({ key, label }) => {
              const val = facility.pillarScores[key] ?? 0;
              return (
                <div key={key} className="space-y-0.5">
                  <div className="flex justify-between text-[11px]">
                    <span className="text-slate-300">{label}</span>
                    <span className="font-mono text-slate-200">{val.toFixed(0)} / 100</span>
                  </div>
                  <div className="h-1.5 w-full rounded-full bg-slate-800 overflow-hidden">
                    <div
                      className={`h-full rounded-full ${
                        val >= 65 ? 'bg-red-500' : val >= 45 ? 'bg-orange-500' : val >= 25 ? 'bg-amber-400' : 'bg-emerald-500'
                      }`}
                      style={{ width: `${Math.min(100, val)}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>

          {facility.signals.length > 0 && (
            <div className="pt-2 space-y-1.5">
              {facility.signals.map((sig, idx) => (
                <div
                  key={idx}
                  className={`text-[11px] px-2.5 py-1.5 rounded-md border ${
                    sig.severity === 'critical'
                      ? 'bg-red-950/50 border-red-500/40 text-red-200'
                      : sig.severity === 'high'
                        ? 'bg-orange-950/40 border-orange-500/40 text-orange-200'
                        : sig.severity === 'medium'
                          ? 'bg-amber-950/40 border-amber-500/30 text-amber-200'
                          : 'bg-slate-900 border-slate-800 text-slate-300'
                  }`}
                >
                  {sig.label}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Public Records Summary (Funding, Inspections, Violations) */}
        <div className="rounded-xl bg-slate-900 border border-slate-800 p-3.5 space-y-2.5 text-xs">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300">
            Official Public Record Details
          </h3>
          <div className="grid grid-cols-2 gap-y-2 gap-x-3 text-[11px]">
            <div>
              <span className="text-slate-500 block">License Status</span>
              <span className="text-slate-100 font-medium">{facility.licenseStatus}</span>
            </div>
            <div>
              <span className="text-slate-500 block">Facility Type</span>
              <span className="text-slate-100 font-medium">{facility.facilityType}</span>
            </div>
            <div>
              <span className="text-slate-500 block">Gov Funding Programs</span>
              <span className="text-sky-300 font-medium">
                {facility.fundingPrograms.length > 0 ? facility.fundingPrograms.join(', ') : 'None recorded'}
              </span>
            </div>
            <div>
              <span className="text-slate-500 block">Verified Public Grant $</span>
              <span className="text-emerald-300 font-semibold">
                {facility.estimatedAnnualFunding > 0
                  ? `$${Math.round(facility.estimatedAnnualFunding).toLocaleString()}`
                  : 'Pending state FOIA import'}
              </span>
            </div>
            <div>
              <span className="text-slate-500 block">Recorded Inspections / Citations</span>
              <span className="text-slate-100 font-medium">
                {facility.inspectionCount >= 0 ? `${facility.inspectionCount} visits` : 'Portal lookup'} ·{' '}
                {facility.violationCount} citations
              </span>
            </div>
            <div>
              <span className="text-slate-500 block">Legal Entity / Director</span>
              <span className="text-slate-100 font-medium">{facility.legalName || 'Not disclosed'}</span>
            </div>
          </div>

          {facility.violationSummary && facility.violationSummary.length > 0 && (
            <div className="pt-2 border-t border-slate-800 space-y-1">
              <div className="text-[11px] font-semibold text-orange-300">Recent Recorded Citations:</div>
              <ul className="list-disc pl-4 space-y-1 text-[11px] text-slate-300">
                {facility.violationSummary.map((line, i) => (
                  <li key={i}>{line}</li>
                ))}
              </ul>
            </div>
          )}

          {facility.sourceUrl && (
            <div className="pt-2 border-t border-slate-800 flex items-center justify-between text-[11px]">
              <span className="text-slate-500 truncate">{facility.sourceName}</span>
              <a
                href={facility.sourceUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="text-sky-400 hover:underline flex items-center gap-1 flex-shrink-0"
              >
                <span>Source Record</span>
                <ExternalLink className="w-3 h-3" />
              </a>
            </div>
          )}
        </div>

        {/* Linked Co-Located / Shared-Phone Entities */}
        {linkedFacilities.length > 0 && (
          <div className="rounded-xl bg-purple-950/25 border border-purple-500/30 p-3.5 space-y-2">
            <h3 className="text-xs font-bold uppercase tracking-wider text-purple-300 flex items-center gap-1.5">
              <Building2 className="w-3.5 h-3.5" />
              <span>Linked Facilities (Same Address or Phone)</span>
            </h3>
            <div className="space-y-1.5">
              {linkedFacilities.map((peer) => (
                <button
                  key={peer.id}
                  type="button"
                  onClick={() => onSelectFacility(peer)}
                  className="w-full text-left px-2.5 py-2 rounded-lg bg-slate-950/80 hover:bg-slate-900 border border-slate-800 flex items-center justify-between gap-2 text-xs cursor-pointer"
                >
                  <div className="min-w-0">
                    <div className="font-semibold text-white truncate">{peer.name}</div>
                    <div className="text-[11px] text-slate-400 truncate">
                      {peer.address} · {peer.phone || 'No phone'}
                    </div>
                  </div>
                  <span className="text-[11px] font-bold text-purple-300">Score {peer.liveScore.toFixed(0)}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Analyst Human-in-the-Loop Visual Checklist */}
        <form onSubmit={handleSaveAudit} className="rounded-xl bg-slate-900 border border-slate-800 p-3.5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200 flex items-center gap-1.5">
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
              <span>Analyst Visual Verification Checklist</span>
            </h3>
            <label className="flex items-center gap-1.5 text-[11px] text-slate-400 cursor-pointer">
              <input
                type="checkbox"
                checked={isPublic}
                onChange={(e) => setIsPublic(e.target.checked)}
                className="accent-sky-500"
              />
              <span>Share publicly</span>
            </label>
          </div>

          <div className="grid grid-cols-2 gap-2.5 text-xs">
            <label className="space-y-1">
              <span className="text-[11px] text-slate-400">Outdoor Playground?</span>
              <select
                value={playgroundVisible}
                onChange={(e) => setPlaygroundVisible(e.target.value as AuditReview['playgroundVisible'])}
                className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1.5 text-xs text-slate-100"
              >
                <option value="unknown">Unverified</option>
                <option value="yes">Visible on Satellite</option>
                <option value="no">No Playground Visible</option>
                <option value="park_nearby">Nearby Public Park</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-[11px] text-slate-400">Street Signage?</span>
              <select
                value={signageMatches}
                onChange={(e) => setSignageMatches(e.target.value as AuditReview['signageMatches'])}
                className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1.5 text-xs text-slate-100"
              >
                <option value="unknown">Unverified</option>
                <option value="yes">Matches License</option>
                <option value="no">No Daycare Signage</option>
                <option value="covered_or_misspelled">Covered / Misspelled</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-[11px] text-slate-400">Looks Like Daycare?</span>
              <select
                value={buildingLooksLikeDaycare}
                onChange={(e) =>
                  setBuildingLooksLikeDaycare(e.target.value as AuditReview['buildingLooksLikeDaycare'])
                }
                className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1.5 text-xs text-slate-100"
              >
                <option value="unknown">Unverified</option>
                <option value="yes">Yes — Appropriate Facility</option>
                <option value="no">No — Industrial/Mismatch</option>
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-[11px] text-slate-400">Triage Status</span>
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value as AuditReview['status'])}
                className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1.5 text-xs text-slate-100"
              >
                <option value="needs_field_check">Needs Field Check</option>
                <option value="escalated">Escalate for OIG Review</option>
                <option value="cleared">Cleared / Verified Benign</option>
                <option value="unreviewed">Unreviewed</option>
              </select>
            </label>
          </div>

          <textarea
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            rows={2}
            maxLength={2000}
            placeholder="Add factual visual observations (e.g., 'Strip mall storefront, blacked-out windows, no play area visible on 2026 satellite')..."
            className="w-full rounded-lg bg-slate-950 border border-slate-700 p-2 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-sky-500"
          />

          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] text-slate-400">
              {user ? `Signed in as ${user.email}` : 'Sign in with Google to save'}
            </span>
            <button
              type="submit"
              disabled={saving}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
            >
              {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              <span>{saving ? 'Saving...' : 'Save Verification'}</span>
            </button>
          </div>

          {saveMessage && <div className="text-[11px] text-emerald-300">{saveMessage}</div>}
        </form>

        {/* Saved Analyst Audit History */}
        {existingReviews.length > 0 && (
          <div className="space-y-2">
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-400">
              Logged Analyst Verifications ({existingReviews.length})
            </h4>
            {existingReviews.map((rev) => (
              <div key={rev.id} className="rounded-lg bg-slate-900/80 border border-slate-800 p-2.5 text-[11px] space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-200">{rev.status.replace(/_/g, ' ')}</span>
                  <span className="text-slate-500">{rev.updatedAt.slice(0, 10)}</span>
                </div>
                <div className="text-slate-400">
                  Playground: <strong className="text-slate-200">{rev.playgroundVisible}</strong> · Signage:{' '}
                  <strong className="text-slate-200">{rev.signageMatches}</strong> · Building:{' '}
                  <strong className="text-slate-200">{rev.buildingLooksLikeDaycare}</strong>
                </div>
                {rev.notes && <p className="text-slate-300">{rev.notes}</p>}
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
