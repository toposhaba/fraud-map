import React from 'react';
import { ShieldAlert, Globe2, Download, LogIn, LogOut, MapPin, AlertTriangle, Building2 } from 'lucide-react';
import type { User } from 'firebase/auth';

interface HeaderBarProps {
  anomalyCount: number;
  hiddenLegitCount: number;
  activeStatesCount: number;
  highPriorityCount: number;
  multiAddressCount: number;
  user: User | null;
  authPromptUrl?: string | null;
  authError?: string | null;
  onSignIn: () => void;
  onSignOut: () => void;
  onOpenCoverage: () => void;
  onExportCsv: () => void;
}

export function HeaderBar({
  anomalyCount,
  hiddenLegitCount,
  activeStatesCount,
  highPriorityCount,
  multiAddressCount,
  user,
  authPromptUrl,
  authError,
  onSignIn,
  onSignOut,
  onOpenCoverage,
  onExportCsv,
}: HeaderBarProps) {
  return (
    <header className="border-b border-slate-800 bg-slate-950/95 backdrop-blur px-3 sm:px-4 py-2 sm:py-2.5 flex flex-wrap items-center justify-between gap-2 sm:gap-3 z-30 flex-shrink-0">
      <div className="flex items-center gap-2 sm:gap-3 min-w-0">
        <div className="flex items-center justify-center w-8 h-8 sm:w-9 sm:h-9 rounded-lg bg-red-500/15 border border-red-500/40 text-red-400 flex-shrink-0">
          <ShieldAlert className="w-4 h-4 sm:w-5 sm:h-5" />
        </div>
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 sm:gap-2">
            <h1 className="text-sm sm:text-base font-bold tracking-tight text-white truncate">Fraud Map</h1>
            <span className="text-[10px] sm:text-[11px] font-medium px-1.5 sm:px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30 whitespace-nowrap">
              <span className="sm:hidden">{anomalyCount.toLocaleString()} Flags</span>
              <span className="hidden sm:inline">Anomalies Only · US Daycare Oversight</span>
            </span>
          </div>
          <p className="hidden sm:block text-[11px] text-slate-400 truncate">
            Showing flagged anomalies only ({hiddenLegitCount.toLocaleString()} legit/low-risk sites excluded) · Audit leads, not proof of wrongdoing
          </p>
        </div>
      </div>

      {/* Live National KPI Strip */}
      <div className="hidden xl:flex items-center gap-3 text-xs">
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-slate-900 border border-slate-800">
          <MapPin className="w-3.5 h-3.5 text-amber-400" />
          <span className="text-slate-400">Anomalies:</span>
          <span className="font-semibold text-white">{anomalyCount.toLocaleString()}</span>
        </div>
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-slate-900 border border-slate-800">
          <Globe2 className="w-3.5 h-3.5 text-emerald-400" />
          <span className="text-slate-400">States Scanned:</span>
          <span className="font-semibold text-white">{activeStatesCount} / 51</span>
        </div>
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-slate-900 border border-slate-800">
          <AlertTriangle className="w-3.5 h-3.5 text-orange-400" />
          <span className="text-slate-400">High/Critical:</span>
          <span className="font-semibold text-orange-300">{highPriorityCount.toLocaleString()}</span>
        </div>
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-slate-900 border border-slate-800">
          <Building2 className="w-3.5 h-3.5 text-purple-400" />
          <span className="text-slate-400">Shared Addresses:</span>
          <span className="font-semibold text-purple-300">{multiAddressCount.toLocaleString()}</span>
        </div>
      </div>

      {/* Actions */}
      <div className="flex items-center gap-1.5 sm:gap-2 flex-shrink-0">
        <button
          type="button"
          onClick={onOpenCoverage}
          className="flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-100 border border-slate-700 transition cursor-pointer"
          title="50-State Matrix & FOIA Import"
        >
          <Globe2 className="w-3.5 h-3.5 text-sky-400" />
          <span className="sm:hidden">States</span>
          <span className="hidden sm:inline">50-State Matrix &amp; FOIA Import</span>
        </button>

        <button
          type="button"
          onClick={onExportCsv}
          className="flex items-center gap-1.5 px-2 sm:px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-900 hover:bg-slate-800 text-slate-200 border border-slate-700 transition cursor-pointer"
          title="Export currently filtered audit leads to CSV"
          aria-label="Export CSV"
        >
          <Download className="w-3.5 h-3.5 text-emerald-400" />
          <span className="hidden md:inline">Export CSV</span>
        </button>

        {user ? (
          <div className="flex items-center gap-1.5 sm:gap-2 pl-1.5 sm:pl-2 border-l border-slate-800">
            <span className="text-xs text-slate-300 hidden md:inline max-w-[140px] truncate" title={user.email || ''}>
              {user.displayName || user.email}
            </span>
            <button
              type="button"
              onClick={onSignOut}
              className="flex items-center gap-1 px-2 sm:px-2.5 py-1.5 rounded-lg text-xs font-medium bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-700 transition cursor-pointer"
              aria-label="Sign out"
            >
              <LogOut className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Sign out</span>
            </button>
          </div>
        ) : (
          <button
            type="button"
            onClick={onSignIn}
            className="flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition cursor-pointer"
          >
            <LogIn className="w-3.5 h-3.5" />
            <span className="sm:hidden">Sign in</span>
            <span className="hidden sm:inline">Sign in with Google</span>
          </button>
        )}
      </div>

      {(authError || authPromptUrl) && (
        <div
          role="alert"
          className="w-full mt-1 px-3 py-2 rounded-lg bg-amber-950/70 border border-amber-500/40 text-amber-200 text-xs flex flex-wrap items-center justify-between gap-2"
        >
          <span>{authError}</span>
          {authPromptUrl && (
            <a
              href={authPromptUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="underline font-semibold text-amber-100 hover:text-white"
            >
              Open in Browser to Sign In
            </a>
          )}
        </div>
      )}
    </header>
  );
}
