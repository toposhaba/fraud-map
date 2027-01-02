import React, { useEffect, useRef, useState } from 'react';
import { useMapsLibrary } from '@vis.gl/react-google-maps';
import {
  Star,
  CheckCircle2,
  AlertTriangle,
  ExternalLink,
  Loader2,
  ShieldCheck,
  SearchX,
} from 'lucide-react';
import type { Facility } from '../types';

export interface GoogleReviewVerdictAction {
  verdict: 'ruled_out' | 'flagged_no_reviews';
  observedRating: string;
  observedReviewCount: string;
}

interface GoogleReviewsPanelProps {
  facility: Facility;
  currentVerdict: 'ruled_out' | 'flagged_no_reviews' | null;
  savingVerdict: boolean;
  onApplyVerdict: (action: GoogleReviewVerdictAction) => void;
}

export function GoogleReviewsPanel({
  facility,
  currentVerdict,
  savingVerdict,
  onApplyVerdict,
}: GoogleReviewsPanelProps) {
  const placesLib = useMapsLibrary('places');
  const searchRef = useRef<google.maps.places.PlaceSearchElement | null>(null);
  const searchReqRef = useRef<google.maps.places.PlaceTextSearchRequestElement | null>(null);
  const detailsReqRef = useRef<google.maps.places.PlaceDetailsPlaceRequestElement | null>(null);

  const [loadState, setLoadState] = useState<'loading' | 'loaded' | 'empty' | 'error'>('loading');
  const [matchCount, setMatchCount] = useState<number>(0);
  const [selectedPlaceReady, setSelectedPlaceReady] = useState(false);
  const [observedRating, setObservedRating] = useState('');
  const [observedCount, setObservedCount] = useState('');

  const googleMapsSearchUrl = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(
    `${facility.name} ${facility.address} ${facility.city} ${facility.state}`
  )}`;

  useEffect(() => {
    setLoadState('loading');
    setMatchCount(0);
    setSelectedPlaceReady(false);
    setObservedRating('');
    setObservedCount('');
  }, [facility.id]);

  useEffect(() => {
    if (!placesLib) return;
    const searchEl = searchRef.current;
    const reqEl = searchReqRef.current;
    const detailsReqEl = detailsReqRef.current;
    if (!searchEl || !reqEl) return;

    const handleLoad = () => {
      const found = searchEl.places || [];
      setMatchCount(found.length);
      if (found.length > 0) {
        setLoadState('loaded');
        if (detailsReqEl) {
          detailsReqEl.place = found[0];
          setSelectedPlaceReady(true);
        }
      } else {
        setLoadState('empty');
        setSelectedPlaceReady(false);
      }
    };

    const handleSelect = (ev: Event) => {
      const place = (ev as Event & { place?: google.maps.places.Place | string }).place;
      if (place && detailsReqEl) {
        detailsReqEl.place = place;
        setSelectedPlaceReady(true);
      }
    };

    const handleError = () => {
      setLoadState('error');
    };

    searchEl.addEventListener('gmp-load', handleLoad);
    searchEl.addEventListener('gmp-select', handleSelect);
    searchEl.addEventListener('gmp-error', handleError);

    // Configure Places UI Kit text search request biased around the facility's coordinates
    try {
      reqEl.locationBias = {
        center: { lat: facility.lat, lng: facility.lng },
        radius: 1500,
      };
      reqEl.textQuery = `${facility.name} ${facility.city} ${facility.state}`.trim();
    } catch {
      setLoadState('error');
    }

    return () => {
      searchEl.removeEventListener('gmp-load', handleLoad);
      searchEl.removeEventListener('gmp-select', handleSelect);
      searchEl.removeEventListener('gmp-error', handleError);
    };
  }, [placesLib, facility.id, facility.name, facility.city, facility.state, facility.lat, facility.lng]);

  return (
    <div className="rounded-xl bg-slate-900 border border-emerald-500/30 p-3.5 space-y-3">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-bold uppercase tracking-wider text-emerald-300 flex items-center gap-1.5">
            <Star className="w-3.5 h-3.5 fill-amber-400 text-amber-400" />
            <span>Google Reviews &amp; Legitimacy Rule-Out</span>
          </h3>
          <p className="text-[11px] text-slate-400">
            Live Google Maps reviews, parent feedback, hours, and photos — use to rule out legitimate daycares or flag zero-review anomalies.
          </p>
        </div>
        <a
          href={googleMapsSearchUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="flex items-center gap-1 px-2.5 py-1 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sky-300 text-[11px] font-semibold flex-shrink-0"
        >
          <span>Open Maps</span>
          <ExternalLink className="w-3 h-3" />
        </a>
      </div>

      {/* Status Banner */}
      {currentVerdict === 'ruled_out' && (
        <div className="rounded-lg bg-emerald-950/50 border border-emerald-500/40 px-3 py-2 text-[11px] text-emerald-200 flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-emerald-400 flex-shrink-0" />
          <span>
            <strong>Ruled Out via Google Reviews:</strong> Marked as corroborated by active parent reviews &amp; public business presence.
          </span>
        </div>
      )}

      {currentVerdict === 'flagged_no_reviews' && (
        <div className="rounded-lg bg-rose-950/50 border border-rose-500/40 px-3 py-2 text-[11px] text-rose-200 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-rose-400 flex-shrink-0" />
          <span>
            <strong>Flagged on Review Check:</strong> Zero legitimate Google reviews, business mismatch, or closed status logged.
          </span>
        </div>
      )}

      {loadState === 'loading' && (
        <div className="flex items-center gap-2 text-[11px] text-slate-400 py-2">
          <Loader2 className="w-3.5 h-3.5 animate-spin text-sky-400" />
          <span>Querying live Google Maps listings &amp; reviews near {facility.city}, {facility.state}...</span>
        </div>
      )}

      {loadState === 'empty' && (
        <div className="rounded-lg bg-amber-950/45 border border-amber-500/40 px-3 py-2 text-[11px] text-amber-200 flex items-start gap-2">
          <SearchX className="w-4 h-4 text-amber-400 flex-shrink-0 mt-0.5" />
          <span>
            <strong>No Google Maps listing matched near this address.</strong> High-capacity subsidized centers with 0 Google reviews or no public listing warrant closer Street View and records review.
          </span>
        </div>
      )}

      {loadState === 'error' && (
        <div className="rounded-lg bg-slate-950 border border-slate-800 px-3 py-2 text-[11px] text-slate-300 flex items-center justify-between gap-2">
          <span>Inline Places widget unavailable for this query. Inspect reviews directly on Google Maps.</span>
          <a
            href={googleMapsSearchUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="text-sky-400 hover:underline font-semibold flex-shrink-0"
          >
            Check Reviews →
          </a>
        </div>
      )}

      {/* Live Google Maps Places UI Kit Search & Details */}
      {placesLib && (
        <div className="space-y-2">
          <div className={loadState === 'loaded' ? 'rounded-lg overflow-hidden border border-slate-700 bg-white' : 'hidden'}>
            <div className="px-2.5 py-1 bg-slate-900 border-b border-slate-700 text-[10px] font-semibold text-slate-300 flex items-center justify-between">
              <span>Matched Google Maps Listings ({matchCount}) — Click a match to inspect full reviews</span>
              <span className="text-emerald-400">Live Places UI Kit</span>
            </div>
            <div className="max-h-44 overflow-y-auto">
              <gmp-place-search
                ref={searchRef}
                selectable={true}
                style={{ width: '100%', display: 'block', colorScheme: 'light' }}
              >
                <gmp-place-all-content />
                <gmp-place-text-search-request
                  ref={searchReqRef}
                  max-result-count="3"
                />
              </gmp-place-search>
            </div>
          </div>

          <div
            className={
              selectedPlaceReady && loadState === 'loaded'
                ? 'rounded-lg overflow-hidden border border-slate-700 bg-white max-h-80 overflow-y-auto'
                : 'hidden'
            }
          >
            <gmp-place-details style={{ width: '100%', display: 'block', colorScheme: 'light' }}>
              <gmp-place-details-place-request ref={detailsReqRef} />
              <gmp-place-media lightbox-preferred={true} />
              <gmp-place-name />
              <gmp-place-rating />
              <gmp-place-address />
              <gmp-place-opening-hours />
              <gmp-place-website />
              <gmp-place-phone-number />
              <gmp-place-review-summary />
              <gmp-place-reviews />
              <gmp-place-attribution light-scheme-color="gray" dark-scheme-color="white" />
            </gmp-place-details>
          </div>
        </div>
      )}

      {/* 1-Click Rule-Out / Flag Controls */}
      <div className="pt-2 border-t border-slate-800 space-y-2">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs sm:text-[11px]">
          <input
            type="text"
            value={observedRating}
            onChange={(e) => setObservedRating(e.target.value)}
            placeholder="Observed ★ rating (e.g. 4.8)"
            className="rounded-md bg-slate-950 border border-slate-700 px-2.5 py-2 sm:py-1.5 text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-emerald-500"
          />
          <input
            type="text"
            value={observedCount}
            onChange={(e) => setObservedCount(e.target.value)}
            placeholder="Review count (e.g. 42 or 0)"
            className="rounded-md bg-slate-950 border border-slate-700 px-2.5 py-2 sm:py-1.5 text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-emerald-500"
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <button
            type="button"
            disabled={savingVerdict}
            onClick={() =>
              onApplyVerdict({
                verdict: 'ruled_out',
                observedRating: observedRating.trim(),
                observedReviewCount: observedCount.trim(),
              })
            }
            className="flex items-center justify-center gap-1.5 px-2.5 py-2.5 sm:py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs sm:text-[11px] font-semibold cursor-pointer transition"
          >
            <CheckCircle2 className="w-3.5 h-3.5 flex-shrink-0" />
            <span>Rule Out (Legit Reviews)</span>
          </button>

          <button
            type="button"
            disabled={savingVerdict}
            onClick={() =>
              onApplyVerdict({
                verdict: 'flagged_no_reviews',
                observedRating: observedRating.trim(),
                observedReviewCount: observedCount.trim(),
              })
            }
            className="flex items-center justify-center gap-1.5 px-2.5 py-2.5 sm:py-2 rounded-lg bg-rose-600/90 hover:bg-rose-500 disabled:opacity-50 text-white text-xs sm:text-[11px] font-semibold cursor-pointer transition"
          >
            <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
            <span>Flag (0 Reviews / Mismatch)</span>
          </button>
        </div>
      </div>
    </div>
  );
}
