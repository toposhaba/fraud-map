import React, { useState } from 'react';
import { Search, SlidersHorizontal, RotateCcw, Building2, AlertCircle, DollarSign, Globe, Phone } from 'lucide-react';
import {
  DEFAULT_PILLAR_WEIGHTS,
  type Facility,
  type FilterState,
  type PillarWeights,
  type RiskTier,
  type StateSummary,
} from '../types';

interface ScoredFacility extends Facility {
  liveScore: number;
  liveTier: RiskTier;
}

interface FilterSidebarProps {
  filters: FilterState;
  weights: PillarWeights;
  states: StateSummary[];
  facilities: ScoredFacility[];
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

export function FilterSidebar({
  filters,
  weights,
  states,
  facilities,
  selectedId,
  onFiltersChange,
  onWeightsChange,
  onSelectFacility,
  onSelectState,
}: FilterSidebarProps) {
  const [showWeights, setShowWeights] = useState(false);

  const sortedStates = [...states].sort((a, b) => {
    if (b.facilityCount !== a.facilityCount) return b.facilityCount - a.facilityCount;
    return a.stateName.localeCompare(b.stateName);
  });

  return (
    <aside className="w-full lg:w-[360px] xl:w-[390px] flex-shrink-0 border-r border-slate-800 bg-slate-900/95 flex flex-col h-full overflow-hidden">
      {/* Controls Header */}
      <div className="p-3.5 border-b border-slate-800 space-y-3 overflow-y-auto max-h-[54%] flex-shrink-0">
        {/* State Selector */}
        <div>
          <label htmlFor="state-filter" className="block text-[11px] font-semibold uppercase tracking-wider text-slate-400 mb-1">
            US Jurisdiction (50 States + DC)
          </label>
          <select
            id="state-filter"
            value={filters.state}
            onChange={(e) => onSelectState(e.target.value)}
            className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-2 text-xs text-slate-100 focus:outline-none focus:border-sky-500"
          >
            <option value="ALL">All United States ({facilities.length} matched)</option>
            {sortedStates.map((st) => (
              <option key={st.state} value={st.state}>
                {st.stateName} ({st.state}) — {st.facilityCount > 0 ? `${st.facilityCount} live` : 'FOIA / Import Ready'}
              </option>
            ))}
          </select>
        </div>

        {/* Search */}
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={filters.search}
            onChange={(e) => onFiltersChange({ ...filters, search: e.target.value })}
            placeholder="Search daycare, street, city, license #..."
            className="w-full rounded-lg bg-slate-950 border border-slate-700 pl-8 pr-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-sky-500"
          />
        </div>

        {/* Risk Tier Pills */}
        <div className="grid grid-cols-4 gap-1.5">
          {(['critical', 'high', 'elevated', 'low'] as RiskTier[]).map((tier) => {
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
                className={`px-2 py-1 rounded text-[11px] font-semibold capitalize border transition cursor-pointer ${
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
            onClick={() => onFiltersChange({ ...filters, onlyViolations: !filters.onlyViolations })}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border text-left transition cursor-pointer ${
              filters.onlyViolations
                ? 'bg-orange-500/20 border-orange-500/50 text-orange-200'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <AlertCircle className="w-3.5 h-3.5 flex-shrink-0" />
            <span className="truncate">Has Violations</span>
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
            className={`col-span-2 flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border text-left transition cursor-pointer ${
              filters.onlySharedPhone
                ? 'bg-rose-500/20 border-rose-500/50 text-rose-200'
                : 'bg-slate-950 border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            <Phone className="w-3.5 h-3.5 flex-shrink-0" />
            <span>Shared Phone Across Multiple Facilities</span>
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
            <div className="mt-2.5 space-y-2 bg-slate-950/80 p-2.5 rounded-lg border border-slate-800">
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

      {/* Ranked Audit Leads List */}
      <div className="px-3.5 py-2 border-b border-slate-800 bg-slate-950/60 flex items-center justify-between text-[11px] text-slate-400">
        <span className="font-semibold uppercase tracking-wider">Priority Audit Leads</span>
        <span>Showing {Math.min(facilities.length, 150)} of {facilities.length}</span>
      </div>

      <div className="flex-1 overflow-y-auto divide-y divide-slate-800/70">
        {facilities.length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-400">
            No facilities match the active filters. Try selecting another state or relaxing a flag toggle.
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
                    <div className="text-xs font-semibold text-white truncate">{fac.name}</div>
                    <div className="text-[11px] text-slate-400 truncate">
                      {fac.address}, {fac.city}, {fac.state}
                    </div>
                  </div>
                  <span
                    className={`flex-shrink-0 px-2 py-0.5 rounded text-[11px] font-bold border ${TIER_STYLES[fac.liveTier]}`}
                  >
                    {fac.liveScore.toFixed(0)}
                  </span>
                </div>

                <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[10px]">
                  {fac.acceptsSubsidy && (
                    <span className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30">
                      Gov Funded
                    </span>
                  )}
                  {fac.estimatedAnnualFunding > 0 && (
                    <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                      ${Math.round(fac.estimatedAnnualFunding).toLocaleString()}
                    </span>
                  )}
                  {fac.violationCount > 0 && (
                    <span className="px-1.5 py-0.5 rounded bg-orange-500/15 text-orange-300 border border-orange-500/30">
                      {fac.violationCount} citations
                    </span>
                  )}
                  {fac.coLocatedCount >= 2 && (
                    <span className="px-1.5 py-0.5 rounded bg-purple-500/20 text-purple-300 border border-purple-500/40">
                      {fac.coLocatedCount} at 1 address
                    </span>
                  )}
                  {fac.sharedPhoneCount >= 2 && (
                    <span className="px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-300 border border-rose-500/30">
                      Shared phone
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
