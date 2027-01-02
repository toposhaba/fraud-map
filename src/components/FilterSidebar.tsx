import React, { useState } from 'react';
import {
  Search,
  SlidersHorizontal,
  RotateCcw,
  Building2,
  AlertCircle,
  DollarSign,
  Globe,
  Phone,
  Users,
  ArrowUpDown,
  Sparkles,
  ShieldCheck,
} from 'lucide-react';
import {
  DEFAULT_PILLAR_WEIGHTS,
  type Facility,
  type FilterState,
  type PillarWeights,
  type ReviewVerdict,
  type RiskTier,
  type SortMode,
  type StateSummary,
} from '../types';

interface ScoredFacility extends Facility {
  liveScore: number;
  liveTier: RiskTier;
  reviewVerdict?: ReviewVerdict | null;
}

interface FilterSidebarProps {
  className?: string;
  filters: FilterState;
  weights: PillarWeights;
  states: StateSummary[];
  facilities: ScoredFacility[];
  totalAnomalyCount: number;
  hiddenLegitCount: number;
  stateAnomalyCounts: Record<string, number>;
  selectedId: string | null;
  onFiltersChange: (next: FilterState) => void;
  onWeightsChange: (next: PillarWeights) => void;
  onSelectFacility: (facility: ScoredFacility) => void;
  onSelectState: (stateCode: string) => void;
}

const TIER_STYLES: Record<RiskTier, string> = {
  critical: 'bg-red-500/20 text-red-300 border-red-500/40',
  high: 'bg-orange-500/20 text-orange-300 border-orange-500/40',
  elevated: 'bg-amber-500/20 text-amber-300 border-amber-500/40',
  low: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40',
};

const PILLAR_LABELS: { key: keyof PillarWeights; label: string }[] = [
  { key: 'funding', label: 'Gov Funding & Subsidies' },
  { key: 'compliance', label: 'Inspections & Violations' },
  { key: 'clustering', label: 'Multi-Address / Entity Graph' },
  { key: 'physical', label: 'Physical / Space Mismatch' },
  { key: 'digital', label: 'Website & Phone Footprint' },
  { key: 'crosscheck', label: 'Compounding Cross-Checks' },
];

function formatCompactMoney(amount: number): string {
  if (amount >= 1_000_000) return `$${(amount / 1_000_000).toFixed(2)}M`;
  if (amount >= 1_000) return `$${Math.round(amount / 1_000)}k`;
  return `$${Math.round(amount)}`;
}

export function FilterSidebar({
  className = '',
  filters,
  weights,
  states,
  facilities,
  totalAnomalyCount,
  hiddenLegitCount,
  stateAnomalyCounts,
  selectedId,
  onFiltersChange,
  onWeightsChange,
  onSelectFacility,
  onSelectState,
}: FilterSidebarProps) {
  const [showWeights, setShowWeights] = useState(false);
  const [showMobileFilters, setShowMobileFilters] = useState(false);

  const activeFlagCount = [
    filters.onlySubsidy,
    filters.onlyNoInspections,
    filters.onlyMultiAddress,
    filters.onlyNoWebsite,
    filters.onlySharedPhone,
    filters.onlyAiAssessed,
    !filters.riskTiers.critical || !filters.riskTiers.high || !filters.riskTiers.elevated,
  ].filter(Boolean).length;

  const statesWithAnomalies = states.filter((s) => (stateAnomalyCounts[s.state] || 0) > 0);
  // Show top states with active anomalies (+ MN & selected state) as 1-click quick chips
  const quickStates = states
    .filter((s) => (stateAnomalyCounts[s.state] || 0) > 0 && (s.coverageTier === 'tier1_full' || s.state === 'MN' || s.state === filters.state))
    .sort((a, b) => (stateAnomalyCounts[b.state] || 0) - (stateAnomalyCounts[a.state] || 0) || a.state.localeCompare(b.state));

  const sortedStates = [...states].sort((a, b) => {
    const ca = stateAnomalyCounts[a.state] || 0;
    const cb = stateAnomalyCounts[b.state] || 0;
    if (cb !== ca) return cb - ca;
    return a.stateName.localeCompare(b.stateName);
  });

  return (
    <aside className={`w-full lg:w-[375px] xl:w-[405px] flex-shrink-0 border-r border-slate-800 bg-slate-900/95 flex-col h-full overflow-hidden ${className}`}>
      {/* Controls Header */}
      <div className="p-3 sm:p-3.5 border-b border-slate-800 space-y-2.5 overflow-y-auto max-h-[65vh] lg:max-h-[58%] flex-shrink-0">
        {/* Always-Visible Compact Search + Mobile Filter Toggle */}
        <div className="flex items-center gap-2 lg:hidden">
          <div className="relative flex-1">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={filters.search}
              onChange={(e) => onFiltersChange({ ...filters, search: e.target.value })}
              placeholder="Search daycare, city, street..."
              className="w-full rounded-lg bg-slate-950 border border-slate-700 pl-8 pr-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-sky-500"
            />
          </div>
          <button
            type="button"
            onClick={() => setShowMobileFilters((v) => !v)}
            className={`flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold border transition cursor-pointer flex-shrink-0 ${
              showMobileFilters || activeFlagCount > 0
                ? 'bg-sky-600/20 border-sky-500/60 text-sky-200'
                : 'bg-slate-950 border-slate-700 text-slate-200'
            }`}
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
            <span>Filters{activeFlagCount > 0 ? ` (${activeFlagCount})` : ''}</span>
          </button>
        </div>

        {/* All 50 States + DC Dropdown & Sort (Always visible on mobile & desktop) */}
        <div className="grid grid-cols-2 gap-1.5">
          <select
            aria-label="Filter by US state"
            value={filters.state}
            onChange={(e) => onSelectState(e.target.value)}
            className="rounded-lg bg-slate-950 border border-slate-700 px-2 py-2 sm:py-1.5 text-[11px] text-slate-100 focus:outline-none focus:border-sky-500"
          >
            <option value="ALL">All States ({totalAnomalyCount} anomalies)</option>
            {sortedStates.map((st) => {
              const cnt = stateAnomalyCounts[st.state] || 0;
              return (
                <option key={st.state} value={st.state}>
                  {st.state} — {st.stateName} ({cnt > 0 ? `${cnt} anomalies` : '0 anomalies'})
                </option>
              );
            })}
          </select>

          <div className="relative flex items-center">
            <ArrowUpDown className="w-3 h-3 text-slate-400 absolute left-2 pointer-events-none" />
            <select
              aria-label="Sort priority leads"
              value={filters.sortBy}
              onChange={(e) => onFiltersChange({ ...filters, sortBy: e.target.value as SortMode })}
              className="w-full rounded-lg bg-slate-950 border border-slate-700 pl-6 pr-2 py-2 sm:py-1.5 text-[11px] text-slate-100 focus:outline-none focus:border-sky-500"
            >
              <option value="score">Sort: Anomaly Score</option>
              <option value="verifiedFunding">Sort: Verified Funding $</option>
              <option value="subsidyExposure">Sort: Est. Max Subsidy $</option>
              <option value="capacity">Sort: Max Child Capacity</option>
              <option value="violations">Sort: Violation Count</option>
            </select>
          </div>
        </div>

        {/* Collapsible Filter Body on Mobile, Always Open on Desktop */}
        <div className={`${showMobileFilters ? 'block' : 'hidden'} lg:block space-y-2.5`}>
          {/* 1-Click Quick State Chips (Anomalies Only) */}
          <div>
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
              <span>States w/ Anomalies ({statesWithAnomalies.length}/51)</span>
              <span className="text-[10px] font-normal text-amber-400">Legit sites excluded</span>
            </div>
            <div className="flex flex-wrap gap-1">
              <button
                type="button"
                onClick={() => onSelectState('ALL')}
                className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border transition cursor-pointer ${
                  filters.state === 'ALL'
                    ? 'bg-sky-600 text-white border-sky-400'
                    : 'bg-slate-950 text-slate-300 border-slate-700 hover:border-slate-500'
                }`}
              >
                All Anomalies ({totalAnomalyCount})
              </button>
              {quickStates.map((st) => {
                const cnt = stateAnomalyCounts[st.state] || 0;
                return (
                  <button
                    key={st.state}
                    type="button"
                    onClick={() => onSelectState(st.state)}
                    title={`${st.stateName}: ${cnt} flagged anomalies`}
                    className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border transition cursor-pointer ${
                      filters.state === st.state
                        ? 'bg-sky-600 text-white border-sky-400'
                        : 'bg-slate-950 text-slate-300 border-slate-700 hover:border-sky-500/60'
                    }`}
                  >
                    {st.state} <span className="opacity-70">{cnt}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Desktop Search */}
          <div className="relative hidden lg:block">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={filters.search}
              onChange={(e) => onFiltersChange({ ...filters, search: e.target.value })}
              placeholder="Search anomalous daycare, street, city, license #..."
              className="w-full rounded-lg bg-slate-950 border border-slate-700 pl-8 pr-3 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-sky-500"
            />
          </div>

          {/* Anomaly Severity Pills (Critical, High, Elevated only) */}
          <div className="grid grid-cols-3 gap-1.5">
            {(['critical', 'high', 'elevated'] as RiskTier[]).map((tier) => {
              const active = filters.riskTiers[tier];
              return (
                <button
                  key={tier}
                  type="button"
                  onClick={() =>
                    onFiltersChange({
                      ...filters,
                      riskTiers: { ...filters.riskTiers, [tier]: !active },
                    })
                  }
                  className={`px-2 py-1.5 sm:py-1 rounded text-[11px] font-semibold capitalize border transition cursor-pointer ${
                    active ? TIER_STYLES[tier] : 'bg-slate-950 text-slate-500 border-slate-800'
                  }`}
                >
                  {tier}
                </button>
              );
            })}
          </div>

        {/* Key Investigative Flag Toggles */}
        <div className="grid grid-cols-2 gap-1.5 text-[11px]">
          <button
            type="button"
            onClick={() => onFiltersChange({ ...filters, onlySubsidy: !filters.onlySubsidy })}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border text-left transition cursor-pointer ${
              filters.onlySubsidy
                ? 'bg-sky-500/20 border-sky-500/50 text-sky-200'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <DollarSign className="w-3.5 h-3.5 flex-shrink-0" />
            <span className="truncate">Gov Funded</span>
          </button>

          <button
            type="button"
            onClick={() => onFiltersChange({ ...filters, onlyNoInspections: !filters.onlyNoInspections })}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border text-left transition cursor-pointer ${
              filters.onlyNoInspections
                ? 'bg-red-500/20 border-red-500/50 text-red-200'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <AlertCircle className="w-3.5 h-3.5 flex-shrink-0 text-red-400" />
            <span className="truncate">No Inspections</span>
          </button>

          <button
            type="button"
            onClick={() => onFiltersChange({ ...filters, onlyMultiAddress: !filters.onlyMultiAddress })}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border text-left transition cursor-pointer ${
              filters.onlyMultiAddress
                ? 'bg-purple-500/20 border-purple-500/50 text-purple-200'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <Building2 className="w-3.5 h-3.5 flex-shrink-0" />
            <span className="truncate">Multi at 1 Addr</span>
          </button>

          <button
            type="button"
            onClick={() => onFiltersChange({ ...filters, onlyNoWebsite: !filters.onlyNoWebsite })}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border text-left transition cursor-pointer ${
              filters.onlyNoWebsite
                ? 'bg-amber-500/20 border-amber-500/50 text-amber-200'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <Globe className="w-3.5 h-3.5 flex-shrink-0" />
            <span className="truncate">No Website</span>
          </button>

          <button
            type="button"
            onClick={() => onFiltersChange({ ...filters, onlySharedPhone: !filters.onlySharedPhone })}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border text-left transition cursor-pointer ${
              filters.onlySharedPhone
                ? 'bg-rose-500/20 border-rose-500/50 text-rose-200'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <Phone className="w-3.5 h-3.5 flex-shrink-0" />
            <span className="truncate">Shared Phone</span>
          </button>

          <button
            type="button"
            onClick={() => onFiltersChange({ ...filters, onlyAiAssessed: !filters.onlyAiAssessed })}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border text-left transition cursor-pointer ${
              filters.onlyAiAssessed
                ? 'bg-indigo-500/25 border-indigo-400/60 text-indigo-200'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <Sparkles className="w-3.5 h-3.5 flex-shrink-0 text-indigo-400" />
            <span className="truncate">AI Visual Done</span>
          </button>

          <button
            type="button"
            onClick={() =>
              onFiltersChange({
                ...filters,
                hideRuledOut: !filters.hideRuledOut,
                riskTiers: { ...filters.riskTiers, low: filters.hideRuledOut },
              })
            }
            className={`col-span-2 flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded-md border transition cursor-pointer ${
              filters.hideRuledOut
                ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-200 font-semibold'
                : 'bg-slate-950 border-slate-700 text-slate-300 hover:text-white'
            }`}
            title="Map always shows anomalies only; toggle this only if you need to inspect ruled-out or low-risk records in the list."
          >
            <ShieldCheck className="w-3.5 h-3.5 flex-shrink-0 text-emerald-400" />
            <span>
              {filters.hideRuledOut
                ? `Hiding ${hiddenLegitCount.toLocaleString()} Legit / Cleared Sites`
                : `Showing Legit in List Only (Map = Anomalies Only)`}
            </span>
          </button>
        </div>

        {/* Live Scoring Weight Sliders */}
        <div className="pt-1 border-t border-slate-800">
          <button
            type="button"
            onClick={() => setShowWeights((v) => !v)}
            className="w-full flex items-center justify-between text-[11px] font-semibold text-slate-300 hover:text-white cursor-pointer"
          >
            <span className="flex items-center gap-1.5">
              <SlidersHorizontal className="w-3.5 h-3.5 text-sky-400" />
              <span>Customize 6-Pillar Weights</span>
            </span>
            <span className="text-slate-500">{showWeights ? 'Hide' : 'Tune'}</span>
          </button>

          {showWeights && (
            <div className="mt-2 space-y-2 bg-slate-950/80 p-2.5 rounded-lg border border-slate-800">
              {PILLAR_LABELS.map(({ key, label }) => (
                <div key={key} className="space-y-0.5">
                  <div className="flex justify-between text-[11px]">
                    <span className="text-slate-300">{label}</span>
                    <span className="font-mono text-sky-300">{weights[key]}%</span>
                  </div>
                  <input
                    type="range"
                    min={0}
                    max={50}
                    step={5}
                    value={weights[key]}
                    onChange={(e) => onWeightsChange({ ...weights, [key]: Number(e.target.value) })}
                    className="w-full accent-sky-500 h-1.5 bg-slate-800 rounded-lg cursor-pointer"
                  />
                </div>
              ))}
              <button
                type="button"
                onClick={() => onWeightsChange(DEFAULT_PILLAR_WEIGHTS)}
                className="flex items-center gap-1 text-[11px] text-slate-400 hover:text-white pt-1 cursor-pointer"
              >
                <RotateCcw className="w-3 h-3" />
                <span>Reset default weights</span>
              </button>
            </div>
          )}
        </div>
        </div>
      </div>

      {/* Ranked Audit Leads List */}
      <div className="px-3.5 py-2 border-b border-slate-800 bg-slate-950/60 flex items-center justify-between text-[11px] text-slate-400">
        <span className="font-semibold uppercase tracking-wider">Priority Audit Leads</span>
        <span>Showing {Math.min(facilities.length, 150)} of {facilities.length}</span>
      </div>

      <div className="flex-1 overflow-y-auto divide-y divide-slate-800/70">
        {facilities.length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-400">
            No facilities match the active filters. Try selecting another state chip above or relaxing a toggle.
          </div>
        ) : (
          facilities.slice(0, 150).map((fac) => {
            const isSelected = fac.id === selectedId;
            return (
              <button
                key={fac.id}
                type="button"
                onClick={() => onSelectFacility(fac)}
                className={`w-full text-left px-3.5 py-2.5 transition cursor-pointer ${
                  isSelected
                    ? 'bg-sky-950/50 border-l-2 border-sky-400'
                    : 'hover:bg-slate-800/60 border-l-2 border-transparent'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="text-[10px] font-bold px-1.5 py-0.2 rounded bg-slate-800 text-sky-300 flex-shrink-0">
                        {fac.state}
                      </span>
                      <span className="text-xs font-semibold text-white truncate">{fac.name}</span>
                    </div>
                    <div className="text-[11px] text-slate-400 truncate mt-0.5">
                      {fac.address}, {fac.city}, {fac.state}
                    </div>
                  </div>
                  <span
                    className={`flex-shrink-0 px-2 py-0.5 rounded text-[11px] font-bold border ${TIER_STYLES[fac.liveTier]}`}
                  >
                    {fac.liveScore.toFixed(0)}
                  </span>
                </div>

                {/* Capacity + Funding + Risk + AI Badges */}
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[10px]">
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-800 text-slate-200 border border-slate-700 font-medium">
                    <Users className="w-2.5 h-2.5 text-sky-400" />
                    {fac.capacity > 0 ? `${fac.capacity} kids` : 'Cap N/A'}
                  </span>

                  {fac.estimatedAnnualFunding > 0 ? (
                    <span
                      className="px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-semibold"
                      title="Verified reported government grant disbursement"
                    >
                      {formatCompactMoney(fac.estimatedAnnualFunding)}/yr grant
                    </span>
                  ) : fac.estimatedSubsidyExposure && fac.estimatedSubsidyExposure > 0 ? (
                    <span
                      className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30"
                      title="Estimated maximum annual subsidy exposure at state CCDF rate"
                    >
                      Est. {formatCompactMoney(fac.estimatedSubsidyExposure)}/yr max
                    </span>
                  ) : null}

                  {fac.inspectionCount === 0 ? (
                    <span className="px-1.5 py-0.5 rounded bg-red-500/20 text-red-300 border border-red-500/40 font-semibold">
                      0 Inspections
                    </span>
                  ) : fac.inspectionCount < 0 ? (
                    <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30">
                      No Inspections Found
                    </span>
                  ) : null}
                  {fac.violationCount > 0 && (
                    <span className="px-1.5 py-0.5 rounded bg-orange-500/15 text-orange-300 border border-orange-500/30">
                      {fac.violationCount} citations
                    </span>
                  )}
                  {fac.coLocatedCount >= 2 && (
                    <span className="px-1.5 py-0.5 rounded bg-purple-500/20 text-purple-300 border border-purple-500/40">
                      {fac.coLocatedCount} at 1 addr
                    </span>
                  )}
                  {fac.reviewVerdict === 'ruled_out' && (
                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-200 border border-emerald-400/50 font-semibold">
                      <ShieldCheck className="w-2.5 h-2.5" />
                      Ruled Out (Reviews)
                    </span>
                  )}
                  {fac.reviewVerdict === 'flagged_no_reviews' && (
                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-rose-500/20 text-rose-200 border border-rose-400/50 font-semibold">
                      0 Reviews Flag
                    </span>
                  )}
                  {fac.federalEnrichment?.nppesCoLocated && fac.federalEnrichment.nppesCoLocated.length > 0 && (
                    <span
                      className="px-1.5 py-0.5 rounded bg-fuchsia-500/20 text-fuchsia-200 border border-fuchsia-400/50 font-semibold"
                      title="Federal CMS NPPES healthcare provider registered at same address or phone"
                    >
                      CMS NPI Co-Located ({fac.federalEnrichment.nppesCoLocated.length})
                    </span>
                  )}
                  {fac.aiAssessment && (
                    <span
                      className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded border font-semibold ${
                        fac.aiAssessment.suggestedStatus === 'escalated'
                          ? 'bg-red-500/20 text-red-200 border-red-500/40'
                          : fac.aiAssessment.suggestedStatus === 'cleared'
                            ? 'bg-emerald-500/20 text-emerald-200 border-emerald-500/40'
                            : 'bg-indigo-500/20 text-indigo-200 border-indigo-400/40'
                      }`}
                    >
                      <Sparkles className="w-2.5 h-2.5" />
                      {fac.aiAssessment.suggestedStatus === 'escalated'
                        ? 'AI: Escalate'
                        : fac.aiAssessment.suggestedStatus === 'cleared'
                          ? 'AI: Looks Legit'
                          : 'AI: Check'}
                    </span>
                  )}
                </div>
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
}
