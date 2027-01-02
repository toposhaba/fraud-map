import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { collection, getDocs, query, where } from 'firebase/firestore';
import { onAuthStateChanged, type User } from 'firebase/auth';
import { APIProvider } from '@vis.gl/react-google-maps';
import { Loader2, Map as MapIcon, ListFilter } from 'lucide-react';
import { auth, db, handleFirestoreError, OperationType, signInWithGoogle, signOutUser } from './firebase';
import {
  DEFAULT_PILLAR_WEIGHTS,
  recomputeScore,
  tierForScore,
  type AuditReview,
  type Facility,
  type FilterState,
  type PillarWeights,
  type ReviewVerdict,
  type StateSummary,
} from './types';
import { HeaderBar } from './components/HeaderBar';
import { FilterSidebar } from './components/FilterSidebar';
import { USFraudMap, type ScoredFacility } from './components/USFraudMap';
import { FacilityDossier } from './components/FacilityDossier';
import { StateCoverageModal } from './components/StateCoverageModal';

function parseVerdictFromAudit(audit: AuditReview): ReviewVerdict | null {
  const n = audit.notes || '';
  if (n.includes('[Google Reviews Verified') || audit.status === 'cleared') {
    return 'ruled_out';
  }
  if (n.includes('[Google Reviews Flag')) {
    return 'flagged_no_reviews';
  }
  return null;
}

export default function App() {
  const mapsApiKey = import.meta.env.VITE_GOOGLE_MAPS_API_KEY || '';
  const [facilities, setFacilities] = useState<Facility[]>([]);
  const [states, setStates] = useState<StateSummary[]>([]);
  const [reviewVerdicts, setReviewVerdicts] = useState<Record<string, ReviewVerdict>>({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [user, setUser] = useState<User | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [authPromptUrl, setAuthPromptUrl] = useState<string | null>(null);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showCoverage, setShowCoverage] = useState(false);
  const [mobileTab, setMobileTab] = useState<'map' | 'list'>('map');

  const [weights, setWeights] = useState<PillarWeights>(DEFAULT_PILLAR_WEIGHTS);
  const [filters, setFilters] = useState<FilterState>({
    state: 'ALL',
    search: '',
    sortBy: 'score',
    minScore: 0,
    onlySubsidy: false,
    onlyMultiAddress: false,
    onlyViolations: false,
    onlyNoInspections: false,
    onlyNoWebsite: false,
    onlySharedPhone: false,
    onlyAiAssessed: false,
    hideRuledOut: true,
    riskTiers: { critical: true, high: true, elevated: true, low: false },
  });

  useEffect(() => {
    const unsub = onAuthStateChanged(auth, (u) => {
      setUser(u);
      if (u) {
        setAuthError(null);
        setAuthPromptUrl(null);
      }
    });
    return () => unsub();
  }, []);

  const fetchCatalog = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [facSnap, stateSnap, pubAuditsSnap] = await Promise.all([
        getDocs(collection(db, 'facilities')),
        getDocs(collection(db, 'stateStats')),
        getDocs(query(collection(db, 'audits'), where('isPublic', '==', true))).catch(() => null),
      ]);
      const facList = facSnap.docs.map((d) => ({ id: d.id, ...(d.data() as Omit<Facility, 'id'>) }));
      const stateList = stateSnap.docs.map((d) => d.data() as StateSummary);
      setFacilities(facList);
      setStates(stateList);

      if (pubAuditsSnap) {
        const verdicts: Record<string, { verdict: ReviewVerdict; updatedAt: string }> = {};
        pubAuditsSnap.docs.forEach((d) => {
          const a = d.data() as AuditReview;
          const v = parseVerdictFromAudit(a);
          if (v && a.facilityId) {
            const prev = verdicts[a.facilityId];
            if (!prev || (a.updatedAt || '') > prev.updatedAt) {
              verdicts[a.facilityId] = { verdict: v, updatedAt: a.updatedAt || '' };
            }
          }
        });
        const flat: Record<string, ReviewVerdict> = {};
        Object.entries(verdicts).forEach(([k, val]) => {
          flat[k] = val.verdict;
        });
        setReviewVerdicts(flat);
      }
    } catch (err) {
      try {
        handleFirestoreError(err, OperationType.LIST, 'facilities');
      } catch (wrapped) {
        setLoadError(wrapped instanceof Error ? wrapped.message : 'Unable to load nationwide facility records.');
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchCatalog();
  }, [fetchCatalog]);

  const handleSignIn = useCallback(async (): Promise<User | null> => {
    setAuthError(null);
    setAuthPromptUrl(null);
    const res = await signInWithGoogle();
    if (res.user) return res.user;
    if (res.errorMessage) setAuthError(res.errorMessage);
    if (res.needsStandaloneTab && res.standaloneUrl) setAuthPromptUrl(res.standaloneUrl);
    return null;
  }, []);

  const handleReviewVerdictChange = useCallback((facilityId: string, verdict: ReviewVerdict) => {
    setReviewVerdicts((prev) => ({ ...prev, [facilityId]: verdict }));
  }, []);

  const scoredFacilities: ScoredFacility[] = useMemo(() => {
    return facilities.map((fac) => {
      const baseScore = recomputeScore(fac.pillarScores, weights);
      const verdict = reviewVerdicts[fac.id] || null;
      const aiCleared = fac.aiAssessment?.suggestedStatus === 'cleared' && verdict !== 'flagged_no_reviews';
      const inspectorSawChildren = Boolean(
        fac.childrenObservedInInspection &&
          fac.coLocatedCount < 2 &&
          verdict !== 'flagged_no_reviews'
      );
      const publicInst = Boolean(fac.isPublicInstitution && verdict !== 'flagged_no_reviews');
      const isClearedLegit = verdict === 'ruled_out' || aiCleared || inspectorSawChildren || publicInst;

      const mitigation =
        (verdict === 'ruled_out' || aiCleared ? 25 : 0) +
        (inspectorSawChildren ? 22 : 0) +
        (publicInst ? 18 : 0);

      let adjusted = isClearedLegit
        ? Math.max(0, Math.round((baseScore - mitigation) * 10) / 10)
        : verdict === 'flagged_no_reviews'
          ? Math.min(100, Math.round((baseScore + 10) * 10) / 10)
          : baseScore;
      if (fac.inspectionCount === 0 && !isClearedLegit) {
        adjusted = Math.max(adjusted, 26);
      }
      return {
        ...fac,
        liveScore: adjusted,
        liveTier: isClearedLegit ? 'low' : tierForScore(adjusted),
        reviewVerdict: verdict,
        isClearedLegit,
      };
    });
  }, [facilities, weights, reviewVerdicts]);

  const allAnomalies = useMemo(
    () => scoredFacilities.filter((f) => !f.isClearedLegit && f.liveTier !== 'low'),
    [scoredFacilities]
  );

  const hiddenLegitCount = scoredFacilities.length - allAnomalies.length;

  const stateAnomalyCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const f of allAnomalies) {
      counts[f.state] = (counts[f.state] || 0) + 1;
    }
    return counts;
  }, [allAnomalies]);

  const filteredFacilities = useMemo(() => {
    const q = filters.search.trim().toLowerCase();
    const list = scoredFacilities.filter((fac) => {
      if (filters.state !== 'ALL' && fac.state !== filters.state) return false;
      if (filters.hideRuledOut && (fac.isClearedLegit || fac.liveTier === 'low')) return false;
      if (!filters.riskTiers[fac.liveTier]) return false;
      if (fac.liveScore < filters.minScore) return false;
      if (filters.onlySubsidy && !fac.acceptsSubsidy) return false;
      if (filters.onlyMultiAddress && fac.coLocatedCount < 2) return false;
      if (filters.onlyViolations && fac.violationCount <= 0) return false;
      if (filters.onlyNoInspections && fac.inspectionCount > 0) return false;
      if (filters.onlyNoWebsite && fac.hasWebsite) return false;
      if (filters.onlySharedPhone && fac.sharedPhoneCount < 2) return false;
      if (filters.onlyAiAssessed && !fac.aiAssessment) return false;
      if (q) {
        const hay = `${fac.name} ${fac.address} ${fac.city} ${fac.county} ${fac.licenseNumber} ${fac.legalName || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    return list.sort((a, b) => {
      if (filters.sortBy === 'verifiedFunding') {
        return (b.estimatedAnnualFunding || 0) - (a.estimatedAnnualFunding || 0) || b.liveScore - a.liveScore;
      }
      if (filters.sortBy === 'subsidyExposure') {
        return (b.estimatedSubsidyExposure || 0) - (a.estimatedSubsidyExposure || 0) || b.liveScore - a.liveScore;
      }
      if (filters.sortBy === 'capacity') {
        return (b.capacity || 0) - (a.capacity || 0) || b.liveScore - a.liveScore;
      }
      if (filters.sortBy === 'violations') {
        return (b.violationCount || 0) - (a.violationCount || 0) || b.liveScore - a.liveScore;
      }
      return b.liveScore - a.liveScore || (b.estimatedAnnualFunding || 0) - (a.estimatedAnnualFunding || 0);
    });
  }, [scoredFacilities, filters]);

  const selectedFacility = useMemo(
    () => scoredFacilities.find((f) => f.id === selectedId) || null,
    [scoredFacilities, selectedId]
  );

  const highPriorityCount = useMemo(
    () => allAnomalies.filter((f) => f.liveTier === 'critical' || f.liveTier === 'high').length,
    [allAnomalies]
  );

  const multiAddressCount = useMemo(
    () => allAnomalies.filter((f) => f.coLocatedCount >= 2).length,
    [allAnomalies]
  );

  const activeStatesCount = useMemo(
    () => states.filter((s) => s.facilityCount > 0).length,
    [states]
  );

  function handleSelectState(stateCode: string) {
    setSelectedId(null);
    setFilters((prev) => ({ ...prev, state: stateCode }));
    setShowCoverage(false);
    setMobileTab('map');
  }

  function handleExportCsv() {
    const headers = [
      'id', 'state', 'name', 'licenseNumber', 'address', 'city', 'zipCode', 'capacity',
      'capacityBreakdown', 'acceptsSubsidy', 'verifiedAnnualFunding', 'verifiedTotalFunding',
      'estimatedSubsidyExposure', 'violationCount', 'coLocatedCount', 'sharedPhoneCount',
      'phone', 'website', 'anomalyScore', 'riskTier', 'googleReviewsVerdict', 'sourceName', 'sourceUrl',
    ];
    const escape = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const rows = filteredFacilities.map((f) =>
      [
        f.id, f.state, f.name, f.licenseNumber, f.address, f.city, f.zipCode, f.capacity,
        f.capacityBreakdown || '', f.acceptsSubsidy, f.estimatedAnnualFunding,
        f.verifiedTotalFunding || 0, f.estimatedSubsidyExposure || 0, f.violationCount,
        f.coLocatedCount, f.sharedPhoneCount, f.phone, f.website, f.liveScore, f.liveTier,
        f.reviewVerdict || '', f.sourceName, f.sourceUrl,
      ]
        .map(escape)
        .join(',')
    );
    const blob = new Blob([[headers.join(','), ...rows].join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `fraud-map-${filters.state.toLowerCase()}-anomalies.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  const mainContent = (
    <main className="flex-1 flex flex-row min-h-0 overflow-hidden relative">
      <FilterSidebar
        className={mobileTab === 'list' ? 'flex lg:flex' : 'hidden lg:flex'}
        filters={filters}
        weights={weights}
        states={states}
        facilities={filteredFacilities}
        totalAnomalyCount={allAnomalies.length}
        hiddenLegitCount={hiddenLegitCount}
        stateAnomalyCounts={stateAnomalyCounts}
        selectedId={selectedId}
        onFiltersChange={setFilters}
        onWeightsChange={setWeights}
        onSelectFacility={(fac) => setSelectedId(fac.id)}
        onSelectState={(st) => {
          setSelectedId(null);
          setFilters((prev) => ({ ...prev, state: st }));
        }}
      />

      <div className={mobileTab === 'map' ? 'flex-1 relative h-full w-full' : 'hidden lg:block lg:flex-1 relative h-full'}>
        {loading ? (
          <div className="w-full h-full flex flex-col items-center justify-center gap-3 text-slate-400">
            <Loader2 className="w-7 h-7 animate-spin text-sky-400" />
            <span className="text-xs">Loading nationwide 50-state public childcare anomalies...</span>
          </div>
        ) : (
          <USFraudMap
            facilities={filteredFacilities}
            hiddenLegitCount={hiddenLegitCount}
            states={states}
            selectedState={filters.state}
            selectedFacility={selectedFacility}
            onSelectFacility={(fac) => setSelectedId(fac ? fac.id : null)}
            onSelectState={handleSelectState}
          />
        )}
      </div>

      {selectedFacility && (
        <FacilityDossier
          facility={selectedFacility}
          allFacilities={scoredFacilities}
          user={user}
          onClose={() => setSelectedId(null)}
          onSelectFacility={(fac) => setSelectedId(fac.id)}
          onRequireSignIn={handleSignIn}
          onReviewVerdictChange={handleReviewVerdictChange}
        />
      )}
    </main>
  );

  return (
    <div className="h-[100dvh] w-full flex flex-col bg-slate-950 text-slate-100 overflow-hidden">
      <HeaderBar
        anomalyCount={allAnomalies.length}
        hiddenLegitCount={hiddenLegitCount}
        activeStatesCount={activeStatesCount}
        highPriorityCount={highPriorityCount}
        multiAddressCount={multiAddressCount}
        user={user}
        authPromptUrl={authPromptUrl}
        authError={authError}
        onSignIn={handleSignIn}
        onSignOut={signOutUser}
        onOpenCoverage={() => setShowCoverage(true)}
        onExportCsv={handleExportCsv}
      />

      {loadError && (
        <div
          role="alert"
          className="px-4 py-2 bg-red-950/80 border-b border-red-500/40 text-red-200 text-xs flex items-center justify-between flex-shrink-0"
        >
          <span>Data load error: {loadError}</span>
          <button type="button" onClick={fetchCatalog} className="underline font-semibold cursor-pointer">
            Retry
          </button>
        </div>
      )}

      {mapsApiKey ? (
        <APIProvider apiKey={mapsApiKey} language="en" region="US">
          {mainContent}
        </APIProvider>
      ) : (
        mainContent
      )}

      {/* Docked Mobile Bottom View Switcher (Map vs Anomalies & Filters) */}
      <nav
        aria-label="Mobile view switcher"
        className="lg:hidden flex-shrink-0 border-t border-slate-800 bg-slate-950/95 backdrop-blur grid grid-cols-2 pb-[env(safe-area-inset-bottom)] z-30"
      >
        <button
          type="button"
          onClick={() => setMobileTab('map')}
          className={`flex items-center justify-center gap-2 py-3 text-xs font-semibold transition cursor-pointer ${
            mobileTab === 'map'
              ? 'text-sky-400 bg-sky-500/10 border-t-2 border-sky-400'
              : 'text-slate-400 hover:text-slate-200 border-t-2 border-transparent'
          }`}
        >
          <MapIcon className="w-4 h-4" />
          <span>Map{filters.state !== 'ALL' ? ` (${filters.state})` : ''}</span>
        </button>

        <button
          type="button"
          onClick={() => setMobileTab('list')}
          className={`flex items-center justify-center gap-2 py-3 text-xs font-semibold transition cursor-pointer ${
            mobileTab === 'list'
              ? 'text-sky-400 bg-sky-500/10 border-t-2 border-sky-400'
              : 'text-slate-400 hover:text-slate-200 border-t-2 border-transparent'
          }`}
        >
          <ListFilter className="w-4 h-4" />
          <span>Anomalies &amp; Filters ({filteredFacilities.length})</span>
        </button>
      </nav>

      {showCoverage && (
        <StateCoverageModal
          states={states}
          user={user}
          onClose={() => setShowCoverage(false)}
          onSelectState={handleSelectState}
          onRequireSignIn={handleSignIn}
          onImportSuccess={fetchCatalog}
        />
      )}
    </div>
  );
}
