import React, { useState } from 'react';
import { X, Globe2, Upload, Copy, Check, ExternalLink, FileSpreadsheet, Loader2 } from 'lucide-react';
import type { User } from 'firebase/auth';
import type { StateSummary } from '../types';

interface StateCoverageModalProps {
  states: StateSummary[];
  user: User | null;
  onClose: () => void;
  onSelectState: (stateCode: string) => void;
  onRequireSignIn: () => Promise<User | null>;
  onImportSuccess: () => void;
}

export function StateCoverageModal({
  states,
  user,
  onClose,
  onSelectState,
  onRequireSignIn,
  onImportSuccess,
}: StateCoverageModalProps) {
  const [tab, setTab] = useState<'matrix' | 'import'>('matrix');
  const [foiaState, setFoiaState] = useState<StateSummary | null>(null);
  const [copied, setCopied] = useState(false);

  // CSV Importer state
  const [importState, setImportState] = useState('MN');
  const [datasetType, setDatasetType] = useState<'ccdf_payments' | 'cacfp_nutrition' | 'inspections'>('ccdf_payments');
  const [csvText, setCsvText] = useState(
    'licenseNumber,facilityName,annualFunding,fundingProgram,violationCount\n'
  );
  const [fileName, setFileName] = useState('state_foia_export.csv');
  const [importing, setImporting] = useState(false);
  const [importMsg, setImportMsg] = useState<string | null>(null);

  const sorted = [...states].sort((a, b) => {
    if (b.facilityCount !== a.facilityCount) return b.facilityCount - a.facilityCount;
    return a.dataDifficulty.localeCompare(b.dataDifficulty);
  });

  function buildFoiaLetter(st: StateSummary): string {
    return `Subject: Public Records Request — Aggregate CCDF Child Care Subsidy Payments to Licensed Centers (${st.stateName})

Dear Public Records Officer,

Pursuant to the ${st.foiaStatute}, I respectfully request electronic copies (CSV or XLSX) of total aggregate Child Care and Development Fund (CCDF / child care assistance) reimbursement payments disbursed to each licensed commercial child care center in ${st.stateName} for Fiscal Years 2023–2026 year-to-date.

Requested fields: State License Number, Facility Name, Street Address, City, ZIP, Fiscal Year, Total Subsidy Dollars Disbursed, and Licensed Capacity.

No personally identifiable information (PII) of children, parents, or in-home family caregivers is requested.

Thank you for your assistance.`;
  }

  async function handleCopyFoia(text: string) {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  async function handleCsvUpload(e: React.FormEvent) {
    e.preventDefault();
    setImportMsg(null);
    let activeUser = user;
    if (!activeUser) {
      activeUser = await onRequireSignIn();
      if (!activeUser) return;
    }

    const lines = csvText
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    if (lines.length < 2) {
      setImportMsg('Paste or upload a CSV with a header row plus at least one data row.');
      return;
    }

    const headers = lines[0].split(',').map((h) => h.trim().toLowerCase());
    const rows = lines.slice(1, 201).map((line) => {
      const cols = line.split(',').map((c) => c.trim().replace(/^"|"$/g, ''));
      const obj: Record<string, string> = {};
      headers.forEach((h, i) => {
        obj[h] = cols[i] || '';
      });
      return {
        licenseNumber: obj.licensenumber || obj.license_number || obj.license || '',
        facilityName: obj.facilityname || obj.facility_name || obj.name || '',
        annualFunding: Number(obj.annualfunding || obj.annual_funding || obj.funding || 0),
        fundingProgram: obj.fundingprogram || obj.funding_program || '',
        violationCount: obj.violationcount !== undefined ? Number(obj.violationcount) : undefined,
      };
    });

    setImporting(true);
    try {
      const token = await activeUser.getIdToken();
      const resp = await fetch('/api/import-csv', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ state: importState, datasetType, fileName, rows }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        setImportMsg(data.error || 'Import failed.');
      } else {
        setImportMsg(`Imported batch (${data.matchedCount} of ${data.totalRows} rows matched existing ${importState} facilities).`);
        onImportSuccess();
      }
    } catch {
      setImportMsg('Network error submitting CSV import.');
    } finally {
      setImporting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-2 sm:p-4">
      <div className="w-full max-w-5xl max-h-[92dvh] rounded-2xl bg-slate-950 border border-slate-700 shadow-2xl flex flex-col overflow-hidden">
        <div className="px-3.5 sm:px-5 py-3 sm:py-3.5 border-b border-slate-800 flex items-center justify-between gap-2 bg-slate-900">
          <div className="flex items-center gap-2.5 sm:gap-3 min-w-0">
            <Globe2 className="w-5 h-5 text-sky-400 shrink-0" />
            <div className="min-w-0">
              <h2 className="text-xs sm:text-sm font-bold text-white truncate">
                50-State + DC Data Matrix &amp; FOIA Importer
              </h2>
              <p className="hidden sm:block text-[11px] text-slate-400">
                Ordered from easiest &amp; most complete live open-data APIs (Tier 1) to bulk portals &amp; FOIA disclosures
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="p-2 sm:p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 cursor-pointer shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="px-3.5 sm:px-5 pt-2 sm:pt-3 border-b border-slate-800 flex gap-2 overflow-x-auto">
          <button
            type="button"
            onClick={() => setTab('matrix')}
            className={`px-3 py-2 text-xs font-semibold border-b-2 transition whitespace-nowrap cursor-pointer ${
              tab === 'matrix'
                ? 'border-sky-400 text-sky-300'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            All 51 US Jurisdictions ({states.filter((s) => s.facilityCount > 0).length} Live)
          </button>
          <button
            type="button"
            onClick={() => setTab('import')}
            className={`px-3 py-2 text-xs font-semibold border-b-2 transition flex items-center gap-1.5 whitespace-nowrap cursor-pointer ${
              tab === 'import'
                ? 'border-emerald-400 text-emerald-300'
                : 'border-transparent text-slate-400 hover:text-slate-200'
            }`}
          >
            <Upload className="w-3.5 h-3.5" />
            <span>Import FOIA CSV</span>
          </button>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto overscroll-contain p-3.5 sm:p-5">
          {tab === 'matrix' ? (
            <div className="space-y-4">
              {foiaState && (
                <div className="rounded-xl bg-slate-900 border border-sky-500/40 p-4 space-y-2">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-bold text-sky-300">
                      FOIA / Public Records Request Draft — {foiaState.stateName}
                    </h3>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => handleCopyFoia(buildFoiaLetter(foiaState))}
                        className="flex items-center gap-1 px-2.5 py-1 rounded bg-sky-600 hover:bg-sky-500 text-white text-[11px] font-semibold cursor-pointer"
                      >
                        {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                        <span>{copied ? 'Copied' : 'Copy Letter'}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setFoiaState(null)}
                        className="text-xs text-slate-400 hover:text-white cursor-pointer"
                      >
                        Close
                      </button>
                    </div>
                  </div>
                  <pre className="text-[11px] text-slate-200 whitespace-pre-wrap font-sans bg-slate-950 p-3 rounded-lg border border-slate-800">
                    {buildFoiaLetter(foiaState)}
                  </pre>
                </div>
              )}

              <div className="overflow-x-auto rounded-xl border border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-900 text-[11px] uppercase text-slate-400 border-b border-slate-800">
                    <tr>
                      <th className="px-3 py-2.5">State</th>
                      <th className="px-3 py-2.5">Data Tier (Easiest → Hardest)</th>
                      <th className="px-3 py-2.5 text-right">Live Centers</th>
                      <th className="px-3 py-2.5 text-right">High/Crit</th>
                      <th className="px-3 py-2.5 text-right">Sq-Ft Rule</th>
                      <th className="px-3 py-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {sorted.map((st) => (
                      <tr key={st.state} className="hover:bg-slate-900/60">
                        <td className="px-3 py-2 font-semibold text-white">
                          {st.stateName} <span className="text-slate-500">({st.state})</span>
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`inline-block px-2 py-0.5 rounded text-[11px] ${
                              st.facilityCount > 0
                                ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                                : st.dataDifficulty.startsWith('Tier 1') || st.dataDifficulty.startsWith('Tier 2')
                                  ? 'bg-sky-500/15 text-sky-300 border border-sky-500/30'
                                  : 'bg-slate-800 text-slate-400 border border-slate-700'
                            }`}
                          >
                            {st.dataDifficulty}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-slate-200">
                          {st.facilityCount > 0 ? st.facilityCount.toLocaleString() : '—'}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-orange-300">
                          {st.highCount + st.criticalCount > 0 ? st.highCount + st.criticalCount : '—'}
                        </td>
                        <td className="px-3 py-2 text-right text-slate-400">
                          {st.minIndoorSqFtPerChild}/{st.minOutdoorSqFtPerChild} ft²
                        </td>
                        <td className="px-3 py-2 text-right">
                          <div className="flex items-center justify-end gap-2">
                            {st.facilityCount > 0 && (
                              <button
                                type="button"
                                onClick={() => {
                                  onSelectState(st.state);
                                  onClose();
                                }}
                                className="text-[11px] font-semibold text-sky-400 hover:underline cursor-pointer"
                              >
                                View Map
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => setFoiaState(st)}
                              className="text-[11px] text-amber-300 hover:underline cursor-pointer"
                            >
                              FOIA Draft
                            </button>
                            <a
                              href={st.portalUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-slate-400 hover:text-white"
                              title="Open official state portal"
                            >
                              <ExternalLink className="w-3.5 h-3.5" />
                            </a>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <form onSubmit={handleCsvUpload} className="max-w-2xl space-y-4">
              <div className="rounded-xl bg-slate-900 border border-slate-800 p-4 text-xs text-slate-300 space-y-1">
                <div className="font-semibold text-white flex items-center gap-1.5">
                  <FileSpreadsheet className="w-4 h-4 text-emerald-400" />
                  <span>Enrich Existing State Facilities with FOIA Subsidy or Inspection Spreadsheets</span>
                </div>
                <p className="text-slate-400">
                  Paste or load a CSV containing <code>licenseNumber</code> (or <code>facilityName</code>) plus{' '}
                  <code>annualFunding</code>, <code>fundingProgram</code>, or <code>violationCount</code>. Matched
                  facilities are updated immediately.
                </p>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="space-y-1 text-xs">
                  <span className="text-slate-400">Target State</span>
                  <select
                    value={importState}
                    onChange={(e) => setImportState(e.target.value)}
                    className="w-full rounded-lg bg-slate-900 border border-slate-700 px-3 py-2 text-slate-100"
                  >
                    {states.map((s) => (
                      <option key={s.state} value={s.state}>
                        {s.stateName} ({s.state})
                      </option>
                    ))}
                  </select>
                </label>

                <label className="space-y-1 text-xs">
                  <span className="text-slate-400">Dataset Type</span>
                  <select
                    value={datasetType}
                    onChange={(e) => setDatasetType(e.target.value as typeof datasetType)}
                    className="w-full rounded-lg bg-slate-900 border border-slate-700 px-3 py-2 text-slate-100"
                  >
                    <option value="ccdf_payments">CCDF / CCAP Subsidy Payments</option>
                    <option value="cacfp_nutrition">USDA CACFP Nutrition Claims</option>
                    <option value="inspections">Inspection / Violation Supplement</option>
                  </select>
                </label>
              </div>

              <div className="space-y-1.5 text-xs">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1.5">
                  <span className="text-slate-400">CSV Content (max 200 rows per batch)</span>
                  <input
                    type="file"
                    accept=".csv,text/csv"
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (!file) return;
                      setFileName(file.name);
                      file.text().then((txt) => setCsvText(txt));
                    }}
                    className="text-[11px] text-slate-400 max-w-full"
                  />
                </div>
                <textarea
                  rows={8}
                  value={csvText}
                  onChange={(e) => setCsvText(e.target.value)}
                  className="w-full rounded-lg bg-slate-900 border border-slate-700 p-3 font-mono text-[11px] text-slate-100"
                />
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <span className="text-xs text-slate-400">
                  {user ? `Uploading as ${user.email}` : 'Requires Google Sign-In'}
                </span>
                <button
                  type="submit"
                  disabled={importing}
                  className="flex items-center justify-center gap-1.5 px-4 py-2.5 sm:py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold cursor-pointer"
                >
                  {importing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
                  <span>{importing ? 'Importing...' : 'Match & Update Facilities'}</span>
                </button>
              </div>

              {importMsg && (
                <div className="rounded-lg bg-slate-900 border border-slate-700 px-3 py-2 text-xs text-emerald-300">
                  {importMsg}
                </div>
              )}
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
