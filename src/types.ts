export type RiskTier = 'low' | 'elevated' | 'high' | 'critical';
export type CoverageTier = 'tier1_full' | 'tier2_licensing' | 'tier3_baseline' | 'pending';
export type SortMode = 'score' | 'verifiedFunding' | 'subsidyExposure' | 'capacity' | 'violations';

export interface PillarScores {
  funding: number;
  compliance: number;
  clustering: number;
  physical: number;
  digital: number;
  crosscheck: number;
}

export interface RiskSignal {
  pillar: keyof PillarScores;
  severity: 'info' | 'medium' | 'high' | 'critical';
  label: string;
}

export interface CitationLink {
  category: 'licensing' | 'portal' | 'funding' | 'business' | 'irs' | 'healthcare';
  label: string;
  url: string;
}

export interface AiVisualAssessment {
  playgroundVisible: 'unknown' | 'yes' | 'no' | 'park_nearby';
  signageMatches: 'unknown' | 'yes' | 'no' | 'covered_or_misspelled';
  buildingLooksLikeDaycare: 'unknown' | 'yes' | 'no';
  suggestedStatus: 'unreviewed' | 'needs_field_check' | 'escalated' | 'cleared';
  confidence: 'high' | 'medium' | 'low';
  reasoning: string;
  assessedBy: string;
  assessedAt: string;
}

export interface Facility {
  id: string;
  domain: string;
  name: string;
  legalName?: string;
  licenseNumber: string;
  facilityType: string;
  licenseStatus: string;
  address: string;
  normalizedAddress: string;
  city: string;
  county: string;
  state: string;
  zipCode: string;
  lat: number;
  lng: number;
  phone: string;
  website: string;
  capacity: number;
  capacityBreakdown?: string;
  acceptsSubsidy: boolean;
  estimatedAnnualFunding: number;
  verifiedTotalFunding?: number;
  fundingFiscalYear?: string;
  estimatedSubsidyExposure?: number;
  stateAvgCcdfRate?: number;
  fundingPrograms: string[];
  lastInspectionDate: string;
  inspectionCount: number;
  violationCount: number;
  severeViolationCount?: number;
  highRiskViolationHits: string[];
  violationSummary?: string[];
  childrenObservedInInspection?: boolean;
  childrenObservedEvidence?: string[];
  isPublicInstitution?: boolean;
  coLocatedCount: number;
  sharedPhoneCount: number;
  linkedEntityIds: string[];
  hasWebsite: boolean;
  hasWorkingPhone: boolean;
  websiteStatus: string;
  requiredIndoorSqFt?: number;
  requiredOutdoorSqFt?: number;
  stateMinSqFtPerChild?: number;
  compositeScore: number;
  riskTier: RiskTier;
  coverageTier: CoverageTier;
  pillarScores: PillarScores;
  signals: RiskSignal[];
  citations?: CitationLink[];
  aiAssessment?: AiVisualAssessment;
  federalEnrichment?: {
    nppesCoLocated?: {
      npi: string;
      providerName: string;
      taxonomy: string;
      matchReason: string;
      citationUrl: string;
    }[];
    irs990?: {
      ein: string;
      name: string;
      nteeCode: string;
      taxYear: number;
      totalRevenue: number;
      citationUrl: string;
    } | null;
    checkedAt: string;
  };
  sourceName: string;
  sourceUrl: string;
  updatedAt: string;
}

export interface StateSummary {
  state: string;
  stateName: string;
  lat: number;
  lng: number;
  coverageTier: CoverageTier;
  dataDifficulty: string;
  facilityCount: number;
  criticalCount: number;
  highCount: number;
  elevatedCount: number;
  lowCount: number;
  avgScore: number;
  multiAddressClusters: number;
  totalCapacity: number;
  totalVerifiedFunding?: number;
  totalSubsidyExposure?: number;
  avgAnnualCcdfPerSlot?: number;
  minIndoorSqFtPerChild: number;
  minOutdoorSqFtPerChild: number;
  inspectionCadenceMonths: number;
  portalUrl: string;
  sosUrl?: string;
  foiaStatute: string;
  updatedAt: string;
}

export interface AuditReview {
  id?: string;
  ownerId: string;
  reviewerLabel: string;
  facilityId: string;
  facilityName: string;
  state: string;
  status: 'unreviewed' | 'needs_field_check' | 'escalated' | 'cleared';
  isPublic: boolean;
  playgroundVisible: 'unknown' | 'yes' | 'no' | 'park_nearby';
  signageMatches: 'unknown' | 'yes' | 'no' | 'covered_or_misspelled';
  buildingLooksLikeDaycare: 'unknown' | 'yes' | 'no';
  websiteVerified: 'unknown' | 'active' | 'none_or_broken';
  phoneVerified: 'unknown' | 'answered' | 'disconnected_or_voip';
  notes: string;
  createdAt: string;
  updatedAt: string;
}

export interface PillarWeights {
  funding: number;
  compliance: number;
  clustering: number;
  physical: number;
  digital: number;
  crosscheck: number;
}

export type ReviewVerdict = 'ruled_out' | 'flagged_no_reviews';

export interface FilterState {
  state: string;
  search: string;
  sortBy: SortMode;
  minScore: number;
  onlySubsidy: boolean;
  onlyMultiAddress: boolean;
  onlyViolations: boolean;
  onlyNoInspections: boolean;
  onlyNoWebsite: boolean;
  onlySharedPhone: boolean;
  onlyAiAssessed: boolean;
  hideRuledOut: boolean;
  riskTiers: Record<RiskTier, boolean>;
}

export const DEFAULT_PILLAR_WEIGHTS: PillarWeights = {
  funding: 25,
  compliance: 20,
  clustering: 20,
  physical: 15,
  digital: 10,
  crosscheck: 10,
};

export function recomputeScore(scores: PillarScores, weights: PillarWeights): number {
  const totalWeight =
    weights.funding +
    weights.compliance +
    weights.clustering +
    weights.physical +
    weights.digital +
    weights.crosscheck;
  if (totalWeight <= 0) return 0;
  const raw =
    (scores.funding * weights.funding +
      scores.compliance * weights.compliance +
      scores.clustering * weights.clustering +
      scores.physical * weights.physical +
      scores.digital * weights.digital +
      scores.crosscheck * weights.crosscheck) /
    totalWeight;
  return Math.round(raw * 10) / 10;
}

export function tierForScore(score: number): RiskTier {
  if (score >= 60) return 'critical';
  if (score >= 42) return 'high';
  if (score >= 24) return 'elevated';
  return 'low';
}
