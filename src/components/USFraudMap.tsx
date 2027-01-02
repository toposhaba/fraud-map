import React, { useEffect, useState } from 'react';
import { Map as GoogleMap, AdvancedMarker, Pin, InfoWindow, useMap } from '@vis.gl/react-google-maps';
import { Layers, Compass } from 'lucide-react';
import type { Facility, ReviewVerdict, RiskTier, StateSummary } from '../types';

export interface ScoredFacility extends Facility {
  liveScore: number;
  liveTier: RiskTier;
  reviewVerdict?: ReviewVerdict | null;
  isClearedLegit?: boolean;
}

interface USFraudMapProps {
  facilities: ScoredFacility[];
  hiddenLegitCount: number;
  states: StateSummary[];
  selectedState: string;
  selectedFacility: ScoredFacility | null;
  onSelectFacility: (facility: ScoredFacility | null) => void;
  onSelectState: (stateCode: string) => void;
}

const US_CENTER = { lat: 39.8283, lng: -98.5795 };

const TIER_COLORS: Record<RiskTier, { bg: string; border: string; glyph: string }> = {
  critical: { bg: '#dc2626', border: '#7f1d1d', glyph: '#ffffff' },
  high: { bg: '#f97316', border: '#9a3412', glyph: '#ffffff' },
  elevated: { bg: '#eab308', border: '#854d0e', glyph: '#0f172a' },
  low: { bg: '#10b981', border: '#065f46', glyph: '#ffffff' },
};

interface BoundsBox {
  north: number;
  south: number;
  east: number;
  west: number;
}

function MapCameraController({
  selectedFacility,
  selectedState,
  states,
}: {
  selectedFacility: ScoredFacility | null;
  selectedState: string;
  states: StateSummary[];
}) {
  const map = useMap();

  useEffect(() => {
    if (!map) return;
    if (selectedFacility) {
      map.panTo({ lat: selectedFacility.lat, lng: selectedFacility.lng });
      if ((map.getZoom() ?? 4) < 15) {
        map.setZoom(16);
      }
    }
  }, [map, selectedFacility]);

  useEffect(() => {
    if (!map || selectedFacility) return;
    if (selectedState === 'ALL') {
      map.panTo(US_CENTER);
      map.setZoom(4);
      return;
    }
    const target = states.find((s) => s.state === selectedState);
    if (target) {
      map.panTo({ lat: target.lat, lng: target.lng });
      map.setZoom(7);
    }
  }, [map, selectedState, states, selectedFacility]);

  return null;
}

export function USFraudMap({
  facilities,
  hiddenLegitCount,
  states,
  selectedState,
  selectedFacility,
  onSelectFacility,
  onSelectState,
}: USFraudMapProps) {
  const apiKey = import.meta.env.VITE_GOOGLE_MAPS_API_KEY || '';
  const mapId = import.meta.env.VITE_GOOGLE_MAPS_MAP_ID || 'DEMO_MAP_ID';

  const [mapTypeId, setMapTypeId] = useState<'roadmap' | 'hybrid' | 'satellite'>('roadmap');
  const [zoom, setZoom] = useState<number>(4);
  const [bounds, setBounds] = useState<BoundsBox | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);

  useEffect(() => {
    (window as unknown as { gm_authFailure?: () => void }).gm_authFailure = () => {
      setAuthError(
        'Google Maps authentication failed (gm_authFailure). Verify HTTP referrer restrictions and daily quota for your Maps API key.'
      );
    };
  }, []);

  if (!apiKey || authError) {
    return (
      <div
        role="alert"
        className="w-full h-full flex items-center justify-center p-6 bg-slate-950 text-amber-200"
      >
        <div className="max-w-lg rounded-xl border border-amber-500/40 bg-amber-950/50 p-5 text-sm space-y-2">
          <div className="font-bold text-amber-100">Map Rendering Error</div>
          <p>{authError ?? 'Missing VITE_GOOGLE_MAPS_API_KEY. Configure a restricted Maps Client Key.'}</p>
        </div>
      </div>
    );
  }

  // Strictly plot anomalies only on the map (never plot legit/low-risk or cleared/ruled-out sites)
  const anomalyPins = facilities.filter((f) => !f.isClearedLegit && f.liveTier !== 'low');

  // Compute live per-state anomaly counts for the national bubble overview
  const stateAnomalyStats = new Map<string, { total: number; highCrit: number }>();
  for (const fac of anomalyPins) {
    const cur = stateAnomalyStats.get(fac.state) || { total: 0, highCrit: 0 };
    cur.total += 1;
    if (fac.liveTier === 'critical' || fac.liveTier === 'high') cur.highCrit += 1;
    stateAnomalyStats.set(fac.state, cur);
  }

  const showStateOverview = selectedState === 'ALL' && zoom <= 5;
  const statesWithAnomalies = states.filter((s) => (stateAnomalyStats.get(s.state)?.total ?? 0) > 0);

  // Viewport-aware pin selection so panning to ANY state always shows that region's anomaly pins
  const inViewport =
    bounds && !showStateOverview
      ? anomalyPins.filter(
          (f) => f.lat <= bounds.north && f.lat >= bounds.south && f.lng <= bounds.east && f.lng >= bounds.west
        )
      : anomalyPins;
  const visibleFacilities = (inViewport.length > 0 ? inViewport : anomalyPins).slice(0, 260);

  const selectedIsAnomaly = Boolean(
    selectedFacility && !selectedFacility.isClearedLegit && selectedFacility.liveTier !== 'low'
  );

  return (
    <div className="relative w-full h-full">
      {/* Floating Map Mode & Reset Controls */}
      <div className="absolute top-2.5 left-2.5 right-2.5 sm:right-auto z-20 flex flex-wrap items-center gap-1.5 sm:gap-2 pointer-events-none">
        <div className="flex items-center rounded-lg bg-slate-950/90 backdrop-blur border border-slate-700 p-0.5 sm:p-1 shadow-lg pointer-events-auto">
          <Layers className="w-3.5 h-3.5 text-slate-400 mx-1 sm:mx-1.5 hidden sm:block" />
          {(['roadmap', 'hybrid', 'satellite'] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              onClick={() => setMapTypeId(mode)}
              className={`px-2 sm:px-2.5 py-1 rounded text-[11px] sm:text-xs font-medium capitalize transition cursor-pointer ${
                mapTypeId === mode
                  ? 'bg-sky-600 text-white'
                  : 'text-slate-300 hover:text-white hover:bg-slate-800'
              }`}
            >
              {mode === 'roadmap' ? 'Map' : mode === 'satellite' ? 'Sat' : 'Hybrid'}
            </button>
          ))}
        </div>

        {showStateOverview ? (
          <div className="px-2.5 sm:px-3 py-1 sm:py-1.5 rounded-lg bg-slate-950/90 backdrop-blur border border-amber-500/40 text-[11px] sm:text-xs text-amber-200 shadow-lg pointer-events-auto">
            <span className="sm:hidden">
              <strong>{anomalyPins.length.toLocaleString()}</strong> anomalies · Tap any state
            </span>
            <span className="hidden sm:inline">
              <strong>Anomalies Only:</strong> {anomalyPins.length.toLocaleString()} flagged sites in {statesWithAnomalies.length} states ·{' '}
              <span className="text-slate-400">{hiddenLegitCount.toLocaleString()} legit/cleared excluded</span>
            </span>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => {
              onSelectFacility(null);
              onSelectState('ALL');
            }}
            className="flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-lg bg-slate-950/90 backdrop-blur border border-slate-700 text-[11px] sm:text-xs font-medium text-slate-200 hover:text-white shadow-lg cursor-pointer pointer-events-auto"
          >
            <Compass className="w-3.5 h-3.5 text-sky-400" />
            <span>{selectedState !== 'ALL' ? `All US (${selectedState})` : 'Full US Map'}</span>
          </button>
        )}
      </div>

      {/* Legend (Anomalies Only) */}
      <div className="absolute bottom-3 left-2.5 z-20 rounded-lg bg-slate-950/90 backdrop-blur border border-slate-700 px-2.5 sm:px-3 py-1.5 sm:py-2 text-[10px] sm:text-[11px] text-slate-200 shadow-lg flex flex-wrap items-center gap-2 sm:gap-3">
        <span className="font-semibold text-slate-400 hidden sm:inline">Flagged Anomalies Only:</span>
        <span className="flex items-center gap-1"><span className="w-2 h-2 sm:w-2.5 sm:h-2.5 rounded-full bg-red-600" />Critical<span className="hidden sm:inline"> (60+)</span></span>
        <span className="flex items-center gap-1"><span className="w-2 h-2 sm:w-2.5 sm:h-2.5 rounded-full bg-orange-500" />High<span className="hidden sm:inline"> (42–59)</span></span>
        <span className="flex items-center gap-1"><span className="w-2 h-2 sm:w-2.5 sm:h-2.5 rounded-full bg-yellow-500" />Elevated<span className="hidden sm:inline"> (24–41)</span></span>
      </div>

      <GoogleMap
        defaultCenter={US_CENTER}
        defaultZoom={4}
        mapId={mapId}
        mapTypeId={mapTypeId}
        internalUsageAttributionIds={['gmp_git_agentskills_v1']}
        gestureHandling="greedy"
        streetViewControl={true}
        mapTypeControl={false}
        fullscreenControl={false}
        onCameraChanged={(ev) => {
          if (typeof ev.detail.zoom === 'number') setZoom(ev.detail.zoom);
          if (ev.detail.bounds) setBounds(ev.detail.bounds);
        }}
        style={{ width: '100%', height: '100%' }}
      >
        <MapCameraController
          selectedFacility={selectedIsAnomaly ? selectedFacility : null}
          selectedState={selectedState}
          states={states}
        />

          {/* Nationwide State Anomaly Bubbles when zoomed out across the US */}
          {showStateOverview &&
            statesWithAnomalies.map((st) => {
              const counts = stateAnomalyStats.get(st.state)!;
              const hasHighCrit = counts.highCrit > 0;
              return (
                <AdvancedMarker
                  key={`state-${st.state}`}
                  position={{ lat: st.lat, lng: st.lng }}
                  title={`${st.stateName}: ${counts.total} flagged anomalies (${counts.highCrit} high/critical)`}
                  onClick={() => onSelectState(st.state)}
                >
                  <div
                    className={`rounded-full font-bold shadow-md border transition hover:scale-110 cursor-pointer flex items-center gap-1 ${
                      hasHighCrit
                        ? 'px-2 py-0.5 text-[11px] bg-orange-600/95 text-white border-orange-200 ring-2 ring-orange-400/40'
                        : 'px-2 py-0.5 text-[10px] bg-amber-500/95 text-slate-950 border-amber-200 ring-1 ring-amber-300/40'
                    }`}
                  >
                    <span>{st.state}</span>
                    <span className={`text-[9px] px-1 rounded-full ${hasHighCrit ? 'bg-black/30 text-white' : 'bg-black/15 text-slate-950'}`}>
                      {counts.total}
                    </span>
                  </div>
                </AdvancedMarker>
              );
            })}

          {/* Individual Anomaly Pins (No Legit / Low-Risk / Cleared Pins) */}
          {!showStateOverview &&
            visibleFacilities.map((fac) => {
              const c = TIER_COLORS[fac.liveTier];
              const isMulti = fac.coLocatedCount >= 2;
              return (
                <AdvancedMarker
                  key={fac.id}
                  position={{ lat: fac.lat, lng: fac.lng }}
                  title={`${fac.name} (${fac.state}) — Cap ${fac.capacity} · Anomaly Score ${fac.liveScore.toFixed(0)}`}
                  onClick={() => onSelectFacility(fac)}
                >
                  <Pin
                    background={c.bg}
                    borderColor={c.border}
                    glyphColor={c.glyph}
                    glyph={isMulti ? `${fac.coLocatedCount}+` : String(Math.round(fac.liveScore))}
                    scale={selectedFacility?.id === fac.id ? 1.25 : 0.95}
                  />
                </AdvancedMarker>
              );
            })}

          {selectedIsAnomaly && selectedFacility && (
            <InfoWindow
              position={{ lat: selectedFacility.lat, lng: selectedFacility.lng }}
              onCloseClick={() => onSelectFacility(null)}
            >
              <div className="text-slate-900 max-w-[260px] space-y-1 p-0.5">
                <div className="font-bold text-xs leading-snug">{selectedFacility.name}</div>
                <div className="text-[11px] text-slate-600">
                  {selectedFacility.address}, {selectedFacility.city}, {selectedFacility.state}
                </div>
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 pt-1 text-[11px]">
                  <span className="font-semibold">Anomaly Score: {selectedFacility.liveScore.toFixed(1)}</span>
                  <span>·</span>
                  <span className="font-semibold">Capacity: {selectedFacility.capacity || 'N/A'} kids</span>
                </div>
                {selectedFacility.estimatedAnnualFunding > 0 ? (
                  <div className="text-[11px] font-semibold text-emerald-700">
                    Verified Subsidy/Grant: ${Math.round(selectedFacility.estimatedAnnualFunding).toLocaleString()}/yr
                  </div>
                ) : selectedFacility.estimatedSubsidyExposure && selectedFacility.estimatedSubsidyExposure > 0 ? (
                  <div className="text-[11px] text-sky-700">
                    Est. Max Subsidy: ~${Math.round(selectedFacility.estimatedSubsidyExposure).toLocaleString()}/yr
                  </div>
                ) : null}
              </div>
            </InfoWindow>
          )}
      </GoogleMap>
    </div>
  );
}
