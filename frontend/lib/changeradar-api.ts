/**
 * ChangeRadar FastAPI Integration Layer (/api/v1/*)
 * Maps real ChangeRadar backend schemas to the frontend workspace types.
 */

import { getApiBaseUrl } from "./api-config";
import {
  ChangeAnalysisResult,
  GraphEdge,
  GraphNode,
  RepoKnowledgeGraph,
  Repository,
  RiskBreakdownItem,
  RiskLevel,
} from "@/types/api";

// ---------------------------------------------------------------------------
// Raw ChangeRadar Backend Types
// ---------------------------------------------------------------------------

export interface BackendRepository {
  id: string;
  name: string;
  owner?: string | null;
  url: string;
  branch: string;
  commit_sha?: string | null;
  user_id?: string | null;
  local_path?: string | null;
  language?: string;
  status: string;
  files_count?: number;
  functions_count?: number;
  classes_count?: number;
  dependencies_count?: number;
  last_indexed_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface BackendRepositorySummary {
  repository_id: string;
  name: string;
  url: string;
  branch: string;
  commit_sha?: string | null;
  status: string;
  files_count: number;
  functions_count: number;
  classes_count: number;
  dependencies_count: number;
  top_functions: string[];
  top_classes: string[];
  test_files: string[];
}

export interface BackendRepositoryFiles {
  repository_id: string;
  name: string;
  total_files: number;
  files: Array<{
    file_path: string;
    language?: string | null;
    commit_sha?: string | null;
    size_bytes?: number | null;
  }>;
}

export interface BackendAnalysisReport {
  job_id?: string;
  status?: string;
  repository_id: string;
  repository_name: string;
  branch: string;
  base_commit: string;
  head_commit: string;
  base_commit_sha?: string;
  head_commit_sha?: string;
  overall_risk: RiskLevel;
  risk_score: number; // 0.0 - 1.0 (or 0-100)
  score_breakdown?: {
    modified_symbols?: number;
    affected_components?: number;
    dependency_depth?: number;
    public_api?: number;
    critical_modules?: number;
    configuration?: number;
    test_coverage_discount?: number;
    total_score?: number;
  };
  risk_factors?: string[];
  summary_explanation?: string;
  diff_summary?: {
    total_files: number;
    python_files?: number;
    configuration_files?: number;
    modified_files: string[];
    added_files: string[];
    deleted_files: string[];
    renamed_files: string[];
    non_python_files?: string[];
  };
  configuration_changes?: Array<{
    file_path: string;
    change_type: string;
    category: string;
    category_label: string;
    risk_level: string;
    impact_summary: string;
  }>;
  modified_symbols?: Array<{
    id: string;
    name: string;
    symbol_type?: string;
    file_path: string;
    start_line?: number;
    end_line?: number;
    change_type?: string;
    is_public?: boolean;
    signature_changed?: boolean;
  }>;
  affected_components?: Array<{
    symbol_id: string;
    symbol_name: string;
    file_path: string;
    symbol_type?: string;
    distance: number;
    risk_level: RiskLevel;
    confidence?: string;
    relationship?: string;
    call_chain?: string[];
    explanation?: string;
    start_line?: number;
    end_line?: number;
  }>;
  recommended_tests?: Array<{
    symbol_id?: string;
    test_name: string;
    file_path: string;
    distance?: number;
    risk_level: RiskLevel;
    confidence?: string;
    relationship?: string;
    source?: string;
    call_chain?: string[];
    associated_source_symbol?: string;
    status?: string;
    executed?: boolean;
    result?: string | null;
    explanation?: string;
  }>;
  suggested_verification?: string[];
  graph?: {
    nodes: Array<{
      id: string;
      name: string;
      label?: string;
      file?: string;
      path?: string;
      language?: string;
      type?: string;
      symbol_type?: string;
      change_type?: string;
      role?: string;
      impact_status?: string;
      risk?: string;
      risk_level?: string;
      risk_score?: number;
      distance?: number;
      confidence?: string;
      relationship?: string;
      explanation?: string;
      is_test?: boolean;
      start_line?: number;
      end_line?: number;
      lines?: string;
      source_location?: string;
      direct_callers?: string[];
      direct_dependencies?: string[];
      indirect_dependencies?: string[];
      call_chain?: string[];
      code_preview?: string | null;
      metadata?: Record<string, string>;
    }>;
    edges: Array<{
      id?: string;
      from?: string;
      to?: string;
      source?: string;
      target?: string;
      source_label?: string;
      target_label?: string;
      relationship?: string;
      edge_type?: string;
      confidence?: string;
      status?: "added" | "removed" | "unchanged";
    }>;
    summary?: any;
    filters_meta?: any;
  };
  validation_metrics?: {
    evidence_validity_score?: number;
    evidence_validity_percent?: number;
    unsupported_claim_rate?: number;
    execution_latency_ms?: number;
  };
}

// Extended frontend type preserving raw ChangeRadar backend details
export interface EnrichedAnalysisResult extends ChangeAnalysisResult {
  base_commit?: string;
  head_commit?: string;
  raw_report?: BackendAnalysisReport;
}

// ---------------------------------------------------------------------------
// Safe HTTP helper
// ---------------------------------------------------------------------------

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  const res = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    ...init,
  });

  if (res.status === 204) {
    return undefined as T;
  }

  const text = await res.text();
  let parsed: any = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { detail: text };
    }
  }

  if (!res.ok) {
    const detail =
      parsed?.detail ||
      parsed?.message ||
      `Request failed (${res.status} ${res.statusText})`;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }

  return parsed as T;
}

// ---------------------------------------------------------------------------
// Repositories
// ---------------------------------------------------------------------------

export function mapBackendRepository(r: BackendRepository): Repository & BackendRepository {
  return {
    ...r,
    owner: r.owner ?? undefined,
    default_branch: r.branch || "main",
    source: "github",
  };
}

export async function fetchRepositories(): Promise<Array<Repository & BackendRepository>> {
  const data = await apiRequest<BackendRepository[]>("/api/v1/repositories");
  return (data || []).map(mapBackendRepository);
}

export async function registerRepository(params: {
  url: string;
  branch?: string;
  name?: string;
}): Promise<Repository & BackendRepository> {
  const created = await apiRequest<BackendRepository>("/api/v1/repositories", {
    method: "POST",
    body: JSON.stringify({
      url: params.url.trim(),
      branch: params.branch?.trim() || "main",
      name: params.name?.trim() || undefined,
    }),
  });
  return mapBackendRepository(created);
}

export async function triggerRepositoryIndex(repoId: string): Promise<{ message: string; repo_id: string }> {
  return apiRequest(`/api/v1/repositories/${repoId}/index`, {
    method: "POST",
  });
}

export async function deleteRepositoryById(repoId: string): Promise<void> {
  await apiRequest<void>(`/api/v1/repositories/${repoId}`, {
    method: "DELETE",
  });
}

export async function fetchRepositorySummary(repoId: string): Promise<BackendRepositorySummary> {
  return apiRequest<BackendRepositorySummary>(`/api/v1/repositories/${repoId}/summary`);
}

export async function fetchRepositoryFiles(repoId: string): Promise<BackendRepositoryFiles> {
  return apiRequest<BackendRepositoryFiles>(`/api/v1/repositories/${repoId}/files`);
}

/**
 * Build a RepoKnowledgeGraph from ChangeRadar's real /summary and /files endpoints.
 */
export async function fetchRepositoryKnowledgeGraph(repoId: string): Promise<RepoKnowledgeGraph> {
  const [summary, filesResp] = await Promise.all([
    fetchRepositorySummary(repoId),
    fetchRepositoryFiles(repoId),
  ]);

  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];
  const modSet = new Set<string>();

  for (const f of filesResp.files || []) {
    const norm = f.file_path.replace(/\\/g, "/");
    const parts = norm.split("/");
    const mod = parts.length > 1 ? parts[0] : "root";
    modSet.add(mod);

    nodes.push({
      id: `file:${norm}`,
      label: parts[parts.length - 1] || norm,
      kind: "file",
      path: norm,
      module: mod,
      language: f.language || "python",
    });
  }

  return {
    id: `kg-${repoId}`,
    repository_id: repoId,
    commit_sha: summary.commit_sha || "",
    graph_hash: summary.commit_sha || repoId,
    nodes,
    edges,
    health_metrics: {
      status: summary.status === "indexed" ? "AVAILABLE" : "DEGRADED",
      total_files: summary.files_count,
      total_classes: summary.classes_count,
      total_functions: summary.functions_count,
      total_dependencies: summary.dependencies_count,
      circular_dependencies: [],
      orphan_modules: [],
      potential_test_gaps: [],
      quality_gate: {
        analysis_quality: summary.status === "indexed" ? "FULL" : "DEGRADED",
        graph_status: summary.status === "indexed" ? "VALID" : "DEGRADED",
        evidence_completeness: summary.files_count > 0 ? 1.0 : 0.0,
        health_status: summary.status === "indexed" ? "AVAILABLE" : "DEGRADED",
        parser_health: summary.functions_count > 0 ? "PASS" : "PARTIAL",
        diff_status: "READY",
        inventory_status: summary.files_count > 0 ? "PASS" : "PENDING",
        blast_radius_status: "READY",
        test_analysis_status: summary.test_files.length > 0 ? "AVAILABLE" : "NONE",
        coverage_status: "NOT_ANALYZED",
      },
    },
    created_at: new Date().toISOString(),
  };
}

// ---------------------------------------------------------------------------
// Analysis Execution & Mapping
// ---------------------------------------------------------------------------

export function mapReportToAnalysisResult(
  report: BackendAnalysisReport,
  idOverride?: string
): EnrichedAnalysisResult {
  const diff = report.diff_summary;
  const changedFiles = Array.from(
    new Set([
      ...(diff?.modified_files || []),
      ...(diff?.added_files || []),
      ...(diff?.deleted_files || []),
      ...(diff?.renamed_files || []),
    ])
  );

  const impactedModules = Array.from(
    new Set(
      [
        ...changedFiles,
        ...(report.affected_components || []).map((c) => c.file_path),
      ]
        .filter(Boolean)
        .map((p) => {
          const norm = p.replace(/\\/g, "/");
          const parts = norm.split("/");
          return parts.length > 1 ? parts[0] : norm;
        })
    )
  );

  // Map score_breakdown dict -> RiskBreakdownItem[]
  const sb = report.score_breakdown || {};
  const totalScore =
    typeof sb.total_score === "number"
      ? sb.total_score
      : report.risk_score > 1
      ? Math.round(report.risk_score)
      : Math.round((report.risk_score || 0) * 100);

  const breakdownItems: RiskBreakdownItem[] = [];
  const breakdownDefs: Array<{
    key: keyof NonNullable<BackendAnalysisReport["score_breakdown"]>;
    name: string;
    category: string;
    rec: string;
  }> = [
    { key: "public_api", name: "Public API & Breaking Changes", category: "api", rec: "Verify all callers of modified or deleted public interfaces." },
    { key: "affected_components", name: "Downstream Blast Radius", category: "architecture", rec: "Inspect downstream affected components before merge." },
    { key: "dependency_depth", name: "Transitive Dependency Depth", category: "architecture", rec: "Run integration tests across multi-hop dependency chains." },
    { key: "critical_modules", name: "Critical Path Modules", category: "security", rec: "Require thorough code review for core/auth/api/db modules." },
    { key: "modified_symbols", name: "Modified Code Symbols", category: "architecture", rec: "Review modified functions and classes for edge-case regressions." },
    { key: "configuration", name: "Configuration & Manifests", category: "infrastructure", rec: "Validate workflow, dependency manifest, or config changes." },
  ];

  for (const def of breakdownDefs) {
    const pts = sb[def.key];
    if (typeof pts === "number" && pts > 0) {
      breakdownItems.push({
        rule: def.key,
        name: def.name,
        category: def.category,
        points: pts,
        evidence:
          (report.risk_factors || []).find((f) =>
            f.toLowerCase().includes(def.category) || f.toLowerCase().includes(def.name.split(" ")[0].toLowerCase())
          ) || `${def.name} contributed +${pts} risk points.`,
        affected_files: changedFiles,
        recommendation: def.rec,
        recommendation_type: "EVIDENCE_BACKED",
      });
    }
  }

  // Map graph nodes & edges
  const graphNodes: GraphNode[] = (report.graph?.nodes || []).map((n: any) => {
    const rawKind = n.symbol_type || n.type || (n.role === "test" ? "test" : "function");
    const rawPath = n.path || n.file || "";
    const rawRole = n.role || (n.distance === 0 ? "modified" : n.distance === 1 ? "directly_affected" : "indirectly_affected");
    return {
      id: n.id,
      label: n.label || n.name || n.id,
      name: n.name || n.label || n.id,
      kind: rawKind,
      symbol_type: rawKind,
      path: rawPath,
      file: rawPath,
      module: rawPath ? rawPath.replace(/\\/g, "/").split("/")[0] : undefined,
      language: n.language || "python",
      role: rawRole,
      impact_status: n.impact_status || rawRole,
      change_type: n.change_type || (rawRole === "modified" ? "modified" : "unchanged"),
      risk_level: n.risk_level || n.risk || "none",
      risk: n.risk || n.risk_level || "none",
      risk_score: typeof n.risk_score === "number" ? n.risk_score : 0,
      distance: typeof n.distance === "number" ? n.distance : 0,
      start_line: n.start_line,
      end_line: n.end_line,
      lines: n.lines || (n.start_line ? `Lines ${n.start_line}-${n.end_line}` : ""),
      source_location: n.source_location || (rawPath && n.start_line ? `${rawPath}:${n.start_line}-${n.end_line}` : rawPath),
      confidence: n.confidence || "confirmed",
      relationship: n.relationship,
      explanation: n.explanation,
      is_test: n.is_test || rawRole === "test",
      direct_callers: n.direct_callers || [],
      direct_dependencies: n.direct_dependencies || [],
      indirect_dependencies: n.indirect_dependencies || [],
      call_chain: n.call_chain || [],
      code_preview: n.code_preview,
      is_critical: n.risk === "high" || n.risk === "critical" || n.risk_level === "high",
      metadata: {
        ...(n.metadata || {}),
        ...(rawRole ? { role: rawRole } : {}),
        ...(n.lines ? { lines: n.lines } : {}),
        ...(n.distance !== undefined ? { distance: String(n.distance) } : {}),
        ...(n.confidence ? { confidence: n.confidence } : {}),
        ...(n.change_type ? { change_type: n.change_type } : {}),
        ...(n.language ? { language: n.language } : {}),
      },
    };
  });

  const graphEdges: GraphEdge[] = (report.graph?.edges || []).map((e: any, idx: number) => ({
    id: e.id || `edge-${idx}-${e.from || e.source}-${e.to || e.target}`,
    source: e.source || e.from,
    target: e.target || e.to,
    from: e.from || e.source,
    to: e.to || e.target,
    source_label: e.source_label,
    target_label: e.target_label,
    relationship: e.relationship || "CALLS",
    edge_type: e.edge_type || e.relationship || "CALLS",
    confidence: e.confidence || "confirmed",
    status: e.status || "unchanged",
  }));

  // Map statements (FACT vs INFERENCE vs RECOMMENDATION)
  const statements = [
    ...(report.affected_components || []).map((c, idx) => ({
      id: `DEP-${idx + 1}`,
      statement_type: (c.confidence === "confirmed" ? "FACT" : "INFERENCE") as "FACT" | "INFERENCE",
      claim: `${c.symbol_name} (${c.file_path}) — ${c.explanation || `${c.relationship || "depends"} at distance ${c.distance}`}`,
      source_evidence: c.call_chain?.join(" -> "),
      affected_files: [c.file_path],
    })),
    ...(report.suggested_verification || []).map((v, idx) => ({
      id: `REC-${idx + 1}`,
      statement_type: "RECOMMENDATION" as const,
      claim: v,
      recommendation_type: "EVIDENCE_BACKED" as const,
    })),
  ];

  const directCount = (report.affected_components || []).filter((c) => c.distance === 1).length;
  const transitiveCount = (report.affected_components || []).filter((c) => c.distance > 1).length;

  return {
    id: idOverride || report.job_id || `${report.base_commit}..${report.head_commit}`,
    repository_id: report.repository_id,
    trigger: `${report.base_commit} → ${report.head_commit}`,
    base_commit: report.base_commit,
    head_commit: report.head_commit,
    changed_files: changedFiles,
    impacted_modules: impactedModules,
    impact_metrics: {
      changed_files: changedFiles.length,
      direct_dependents: directCount,
      transitive_dependents: transitiveCount,
      unique_affected_components: (report.affected_components || []).length,
      total_blast_radius: (report.affected_components || []).length,
      dependency_edges: graphEdges.length,
      affected_modules: impactedModules,
    },
    dependency_graph: {
      nodes: graphNodes,
      edges: graphEdges,
      summary: report.graph?.summary,
      filters_meta: report.graph?.filters_meta,
      graph_health: {
        node_count: graphNodes.length,
        edge_count: graphEdges.length,
        self_edge_count: 0,
        duplicate_edge_count: 0,
        unresolved_imports: 0,
        circular_dependency_count: 0,
        orphan_candidates: 0,
        invalid_paths: 0,
        warnings: [],
        graph_quality_status:
          (report.validation_metrics?.evidence_validity_score ?? 1) >= 0.9 ? "VERIFIED" : "DEGRADED",
        resolution_rate: report.validation_metrics?.evidence_validity_score ?? 1.0,
      },
    },
    risk: {
      score: totalScore,
      level: report.overall_risk || "low",
      confidence: report.validation_metrics?.evidence_validity_score ?? 1.0,
      evidence_completeness: report.validation_metrics?.evidence_validity_score ?? 1.0,
      is_calibrated: false,
      score_description: report.summary_explanation,
      evidence: (report.risk_factors || []).map((rf, i) => ({
        signal: `factor_${i + 1}`,
        description: rf,
        weight: 1,
        score: totalScore,
        file_paths: changedFiles,
      })),
      statements,
      reasons: report.risk_factors || [],
      risk_breakdown: breakdownItems,
    },
    ai_report: report.summary_explanation,
    created_at: new Date().toISOString(),
    raw_report: report,
  };
}

export async function runDirectAnalysis(params: {
  repoId: string;
  baseCommit: string;
  headCommit: string;
}): Promise<EnrichedAnalysisResult> {
  const report = await apiRequest<BackendAnalysisReport>("/api/v1/analysis/direct", {
    method: "POST",
    body: JSON.stringify({
      repo_id: params.repoId,
      base_commit: params.baseCommit.trim(),
      head_commit: params.headCommit.trim(),
    }),
  });

  let ragExplanationText: string | undefined;
  if (report.job_id) {
    try {
      const ragResp = await apiRequest<{
        rag_explanation?: {
          analysis_explanation?: string;
          provider_used?: string;
          uncertainty_notes?: string[];
        };
      }>(`/api/v1/rag/analysis/${report.job_id}/explain`);
      if (ragResp?.rag_explanation?.analysis_explanation) {
        ragExplanationText = ragResp.rag_explanation.analysis_explanation;
      }
    } catch {
      // Gracefully fall back to deterministic summary_explanation
    }
  }

  const result = mapReportToAnalysisResult(
    report,
    report.job_id || `${params.baseCommit}..${params.headCommit}`
  );

  if (ragExplanationText) {
    result.ai_report = ragExplanationText;
  }

  return result;
}

// ---------------------------------------------------------------------------
// RAG Pipeline Endpoints (/api/v1/rag/*)
// ---------------------------------------------------------------------------

export interface BackendRagStatus {
  repository_id: string;
  sqlite_chunks_count: number;
  chromadb_collection_count: number;
  embedding_model: string;
  embedding_dimension: number;
  status: string;
}

export interface BackendRagExplanation {
  job_id: string;
  repository_id: string;
  rag_explanation: {
    analysis_explanation: string;
    provider_used: string;
    uncertainty_notes: string[];
    suggested_verification: string[];
  };
  semantic_candidates: Array<{
    symbol_name: string;
    file_path: string;
    similarity_score: number;
    relationship_source: string;
  }>;
}

export async function fetchRagStatus(repoId: string): Promise<BackendRagStatus> {
  return apiRequest<BackendRagStatus>(`/api/v1/rag/repositories/${repoId}/status`);
}

export async function fetchRagExplanation(jobId: string): Promise<BackendRagExplanation> {
  return apiRequest<BackendRagExplanation>(`/api/v1/rag/analysis/${jobId}/explain`);
}

// ---------------------------------------------------------------------------
// Local persistence of completed analysis runs per repository
// ---------------------------------------------------------------------------

const STORAGE_PREFIX = "changeradar_analyses_";

export function loadStoredAnalyses(repoId: string): EnrichedAnalysisResult[] {
  if (typeof window === "undefined" || !repoId) return [];
  try {
    const raw = localStorage.getItem(`${STORAGE_PREFIX}${repoId}`);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

export function saveStoredAnalysis(repoId: string, analysis: EnrichedAnalysisResult): EnrichedAnalysisResult[] {
  if (typeof window === "undefined" || !repoId) return [analysis];
  const existing = loadStoredAnalyses(repoId).filter((a) => a.id !== analysis.id);
  const updated = [analysis, ...existing].slice(0, 20);
  try {
    localStorage.setItem(`${STORAGE_PREFIX}${repoId}`, JSON.stringify(updated));
  } catch {
    // ignore quota errors
  }
  return updated;
}

export async function deleteAnalysisJob(jobId: string): Promise<void> {
  await apiRequest<void>(`/api/v1/analysis/${jobId}`, {
    method: "DELETE",
  });
}

export async function fetchAnalysisReport(jobId: string): Promise<EnrichedAnalysisResult> {
  const report = await apiRequest<BackendAnalysisReport>(`/api/v1/analysis/${jobId}/report`);
  return mapReportToAnalysisResult(report, report.job_id || jobId);
}

interface BackendAnalysisJobRow {
  id: string;
  repository_id: string;
  status: string;
  base_commit: string;
  head_commit: string;
  created_at: string;
  completed_at?: string | null;
  error_message?: string | null;
}

export async function fetchAnalysisHistory(repoId: string): Promise<EnrichedAnalysisResult[]> {
  const cached = loadStoredAnalyses(repoId);
  const cachedById = new Map(cached.map((a) => [a.id, a]));

  const rows = await apiRequest<BackendAnalysisJobRow[]>(
    `/api/v1/analysis?repository_id=${encodeURIComponent(repoId)}&limit=30`
  );

  const merged: EnrichedAnalysisResult[] = [];
  const seen = new Set<string>();

  for (const row of rows || []) {
    seen.add(row.id);
    const existing = cachedById.get(row.id);
    if (existing) {
      merged.push(existing);
    } else {
      const placeholder = mapReportToAnalysisResult(
        {
          repository_id: row.repository_id,
          repository_name: "",
          branch: "",
          base_commit: row.base_commit,
          head_commit: row.head_commit,
          overall_risk: "low",
          risk_score: 0,
          summary_explanation: row.error_message || `Persisted analysis (${row.status}). Click to open full report.`,
          job_id: row.id,
        },
        row.id
      );
      placeholder.created_at = row.created_at;
      placeholder.raw_report = undefined;
      merged.push(placeholder);
    }
  }

  for (const c of cached) {
    if (!seen.has(c.id)) {
      merged.push(c);
    }
  }

  return merged;
}

export function removeStoredAnalysis(repoId: string, analysisId: string): EnrichedAnalysisResult[] {
  if (typeof window === "undefined" || !repoId) return [];
  const updated = loadStoredAnalyses(repoId).filter((a) => a.id !== analysisId);
  try {
    localStorage.setItem(`${STORAGE_PREFIX}${repoId}`, JSON.stringify(updated));
  } catch {
    // ignore
  }
  return updated;
}

// ---------------------------------------------------------------------------
// Dedicated Phase 14 Dependency Graph Endpoints
// ---------------------------------------------------------------------------

export async function fetchJobDependencyGraph(
  jobId: string,
  options?: { maxDepth?: number; language?: string; impactOnly?: boolean }
): Promise<{
  job_id: string;
  repository_id: string;
  repository_name: string;
  base_commit: string;
  head_commit: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  summary: any;
  filters_meta?: any;
}> {
  const query = new URLSearchParams();
  if (options?.maxDepth !== undefined) query.set("max_depth", String(options.maxDepth));
  if (options?.language) query.set("language", options.language);
  if (options?.impactOnly !== undefined) query.set("impact_only", String(options.impactOnly));
  const qs = query.toString() ? `?${query.toString()}` : "";
  return apiRequest(`/api/v1/analysis/${jobId}/graph${qs}`);
}

export async function fetchRepositoryGraph(
  repoId: string,
  options?: { language?: string; maxNodes?: number }
): Promise<{
  repository_id: string;
  name: string;
  total_nodes: number;
  total_edges: number;
  nodes: GraphNode[];
  edges: GraphEdge[];
}> {
  const query = new URLSearchParams();
  if (options?.language) query.set("language", options.language);
  if (options?.maxNodes !== undefined) query.set("max_nodes", String(options.maxNodes));
  const qs = query.toString() ? `?${query.toString()}` : "";
  return apiRequest(`/api/v1/repositories/${repoId}/graph${qs}`);
}

// ---------------------------------------------------------------------------
// Dedicated Phase 16 Architecture & Code Quality Endpoints
// ---------------------------------------------------------------------------

export interface DirectoryTreeNode {
  name: string;
  type: "directory" | "file";
  path: string;
  children?: DirectoryTreeNode[];
  language?: string;
  size?: number;
}

export interface StructureSummary {
  total_files: number;
  total_directories: number;
  total_modules: number;
  total_functions: number;
  total_classes: number;
  entry_points: string[];
  test_files: string[];
  config_files: string[];
  directory_tree: DirectoryTreeNode;
}

export interface ModuleCouplingItem {
  module: string;
  afferent_coupling: number;
  efferent_coupling: number;
  instability: number;
  status: "stable" | "balanced" | "unstable";
  depends_on?: string[];
  depended_on_by?: string[];
}

export interface CircularDependencyCycle {
  cycle_length: number;
  modules: string[];
  is_direct: boolean;
}

export interface ArchitectureModuleNode {
  id: string;
  label: string;
  type: string;
  name?: string;
  symbol_type?: string;
  afferent_coupling?: number;
  efferent_coupling?: number;
  instability?: number;
  is_hub?: boolean;
  is_circular?: boolean;
  metadata?: Record<string, any>;
}

export interface ArchitectureModuleEdge {
  id?: string;
  source: string;
  target: string;
  type?: string;
  source_label?: string;
  target_label?: string;
  weight?: number;
  is_circular?: boolean;
  edge_type?: string;
  relationship?: string;
}

export interface ArchitectureData {
  repository_id: string;
  name?: string;
  commit_sha?: string | null;
  structure_summary?: StructureSummary;
  structure?: StructureSummary;
  module_coupling: ModuleCouplingItem[] | Record<string, any>;
  module_coupling_list?: ModuleCouplingItem[];
  circular_dependencies: CircularDependencyCycle[];
  module_graph: {
    total_nodes?: number;
    total_edges?: number;
    nodes: ArchitectureModuleNode[];
    edges: ArchitectureModuleEdge[];
  };
  created_at?: string | null;
}

export interface CodeSmellItem {
  id?: string;
  file_path: string;
  symbol_name?: string | null;
  start_line?: number | null;
  end_line?: number | null;
  smell_type: string;
  severity: "critical" | "warning" | "info";
  message: string;
  evidence: Record<string, any>;
}

export interface ComplexitySummary {
  average_cyclomatic_complexity: number;
  high_complexity_count: number;
  max_cyclomatic_complexity: number;
  average_nesting_depth: number;
  high_nesting_count: number;
  functions_analyzed?: number;
}

export interface DuplicationClone {
  file_1: string;
  start_line_1: number;
  end_line_1: number;
  file_2: string;
  start_line_2: number;
  end_line_2: number;
  lines_count: number;
  similarity?: number;
  tokens_count?: number;
}

export interface DuplicationSummary {
  duplicated_blocks_count: number;
  duplicated_lines_count: number;
  duplication_percentage: number;
  clone_pairs_count: number;
  clones: DuplicationClone[];
  duplicate_groups_count?: number;
  duplicate_groups?: any[];
}

export interface CodeQualityData {
  repository_id: string;
  name?: string;
  maintainability_index: number;
  maintainability_rating: "A" | "B" | "C" | "D" | string;
  maintainability_breakdown?: {
    architecture_score: number;
    complexity_score: number;
    cleanliness_score: number;
  };
  score_breakdown?: {
    architecture_score: number;
    complexity_score: number;
    cleanliness_score: number;
  };
  complexity_summary: ComplexitySummary;
  duplication_summary: DuplicationSummary;
  code_smells_count?: number;
  total_smells_count?: number;
  code_smells?: CodeSmellItem[];
  smells?: CodeSmellItem[];
  created_at?: string | null;
}

export function normalizeArchitectureData(raw: any): ArchitectureData {
  if (!raw) {
    return {
      repository_id: "",
      structure_summary: {
        total_files: 0,
        total_directories: 0,
        total_modules: 0,
        total_functions: 0,
        total_classes: 0,
        entry_points: [],
        test_files: [],
        config_files: [],
        directory_tree: { name: "root", path: "", type: "directory", children: [] },
      },
      module_coupling: [],
      module_coupling_list: [],
      circular_dependencies: [],
      module_graph: { total_nodes: 0, total_edges: 0, nodes: [], edges: [] },
    };
  }

  // 1. Normalize module_coupling (supports Record<string, any>, ModuleCouplingItem[], and module_coupling_list)
  const rawCoupling = raw.module_coupling_list || raw.module_coupling;
  const couplingList: ModuleCouplingItem[] = [];

  if (Array.isArray(rawCoupling)) {
    for (const item of rawCoupling) {
      if (!item) continue;
      const modName = item.module || (item as any).name || (item as any).id || "unknown";
      const instability = typeof item.instability === "number" ? item.instability : 0;
      const status: "stable" | "balanced" | "unstable" =
        item.status || (instability <= 0.3 ? "stable" : instability >= 0.7 ? "unstable" : "balanced");
      couplingList.push({
        module: modName,
        afferent_coupling: item.afferent_coupling ?? 0,
        efferent_coupling: item.efferent_coupling ?? 0,
        instability: Number(instability.toFixed(3)),
        status,
        depends_on: Array.isArray(item.depends_on) ? item.depends_on : [],
        depended_on_by: Array.isArray(item.depended_on_by) ? item.depended_on_by : [],
      });
    }
  } else if (rawCoupling && typeof rawCoupling === "object") {
    for (const [modName, cData] of Object.entries(rawCoupling)) {
      const data = (cData as any) || {};
      const instability = typeof data.instability === "number" ? data.instability : 0;
      const status: "stable" | "balanced" | "unstable" =
        data.status || (instability <= 0.3 ? "stable" : instability >= 0.7 ? "unstable" : "balanced");
      couplingList.push({
        module: modName,
        afferent_coupling: data.afferent_coupling ?? 0,
        efferent_coupling: data.efferent_coupling ?? 0,
        instability: Number(instability.toFixed(3)),
        status,
        depends_on: Array.isArray(data.depends_on) ? data.depends_on : [],
        depended_on_by: Array.isArray(data.depended_on_by) ? data.depended_on_by : [],
      });
    }
  }

  // 2. Normalize structure_summary / structure
  const rawStruct = raw.structure_summary || raw.structure || {};
  const structureSummary: StructureSummary = {
    total_files: rawStruct.total_files ?? 0,
    total_directories: rawStruct.total_directories ?? 0,
    total_modules: rawStruct.total_modules ?? rawStruct.modules?.length ?? couplingList.length ?? 0,
    total_functions: rawStruct.total_functions ?? 0,
    total_classes: rawStruct.total_classes ?? 0,
    entry_points: Array.isArray(rawStruct.entry_points) ? rawStruct.entry_points : [],
    test_files: Array.isArray(rawStruct.test_files) ? rawStruct.test_files : [],
    config_files: Array.isArray(rawStruct.config_files) ? rawStruct.config_files : [],
    directory_tree: rawStruct.directory_tree || {
      name: "root",
      path: "",
      type: "directory",
      children: [],
    },
  };

  // 3. Normalize module_graph
  const mg = raw.module_graph || {};
  const nodes = Array.isArray(mg.nodes) ? mg.nodes : [];
  const edges = Array.isArray(mg.edges) ? mg.edges : [];

  return {
    repository_id: raw.repository_id || "",
    name: raw.name,
    commit_sha: raw.commit_sha,
    structure: structureSummary,
    structure_summary: structureSummary,
    module_coupling: couplingList,
    module_coupling_list: couplingList,
    circular_dependencies: Array.isArray(raw.circular_dependencies) ? raw.circular_dependencies : [],
    module_graph: {
      total_nodes: mg.total_nodes ?? nodes.length,
      total_edges: mg.total_edges ?? edges.length,
      nodes,
      edges,
    },
    created_at: raw.created_at || null,
  };
}

export function normalizeCodeQualityData(raw: any): CodeQualityData {
  if (!raw) {
    return {
      repository_id: "",
      maintainability_index: 0,
      maintainability_rating: "C",
      maintainability_breakdown: { architecture_score: 0, complexity_score: 0, cleanliness_score: 0 },
      complexity_summary: {
        average_cyclomatic_complexity: 1,
        high_complexity_count: 0,
        max_cyclomatic_complexity: 1,
        average_nesting_depth: 0,
        high_nesting_count: 0,
      },
      duplication_summary: {
        duplicated_blocks_count: 0,
        duplicated_lines_count: 0,
        duplication_percentage: 0,
        clone_pairs_count: 0,
        clones: [],
      },
      code_smells_count: 0,
      code_smells: [],
    };
  }

  // 1. Normalize smells
  const smellsList: CodeSmellItem[] = Array.isArray(raw.code_smells)
    ? raw.code_smells
    : Array.isArray(raw.smells)
    ? raw.smells
    : [];
  const smellsCount = raw.code_smells_count ?? raw.total_smells_count ?? smellsList.length;

  // 2. Normalize maintainability score breakdown
  const mi = typeof raw.maintainability_index === "number" ? raw.maintainability_index : 80;
  const rawBreakdown = raw.maintainability_breakdown || raw.score_breakdown || {};
  const maintainabilityBreakdown = {
    architecture_score: rawBreakdown.architecture_score ?? Math.round(mi),
    complexity_score: rawBreakdown.complexity_score ?? Math.round(mi),
    cleanliness_score: rawBreakdown.cleanliness_score ?? Math.round(mi),
  };

  // 3. Normalize duplication
  const rawDup = raw.duplication_summary || {};
  let clones: DuplicationClone[] = Array.isArray(rawDup.clones) ? rawDup.clones : [];
  if (clones.length === 0 && Array.isArray(rawDup.duplicate_groups)) {
    for (const group of rawDup.duplicate_groups) {
      const occs = group.occurrences || [];
      if (occs.length >= 2) {
        clones.push({
          file_1: occs[0].file_path || "unknown",
          start_line_1: occs[0].start_line || 1,
          end_line_1: occs[0].end_line || occs[0].start_line || 1,
          file_2: occs[1].file_path || "unknown",
          start_line_2: occs[1].start_line || 1,
          end_line_2: occs[1].end_line || occs[1].start_line || 1,
          lines_count: group.lines_count || 6,
          similarity: 1.0,
        });
      }
    }
  }

  const dupSummary: DuplicationSummary = {
    duplicated_blocks_count: rawDup.duplicated_blocks_count ?? rawDup.duplicate_groups_count ?? (rawDup.duplicate_groups?.length ?? 0),
    duplicated_lines_count: rawDup.duplicated_lines_count ?? 0,
    duplication_percentage: rawDup.duplication_percentage ?? 0,
    clone_pairs_count: rawDup.clone_pairs_count ?? clones.length,
    clones,
    duplicate_groups_count: rawDup.duplicate_groups_count,
    duplicate_groups: rawDup.duplicate_groups,
  };

  // 4. Normalize complexity summary
  const rawComp = raw.complexity_summary || {};
  const complexitySummary: ComplexitySummary = {
    average_cyclomatic_complexity: rawComp.average_cyclomatic_complexity ?? rawComp.average_complexity ?? 1.0,
    high_complexity_count: rawComp.high_complexity_count ?? 0,
    max_cyclomatic_complexity: rawComp.max_cyclomatic_complexity ?? rawComp.maximum_complexity ?? 1.0,
    average_nesting_depth: rawComp.average_nesting_depth ?? 0,
    high_nesting_count: rawComp.high_nesting_count ?? 0,
    functions_analyzed: rawComp.functions_analyzed ?? 0,
  };

  return {
    repository_id: raw.repository_id || "",
    name: raw.name,
    maintainability_index: mi,
    maintainability_rating: raw.maintainability_rating || (mi >= 80 ? "A" : mi >= 65 ? "B" : mi >= 50 ? "C" : "D"),
    maintainability_breakdown: maintainabilityBreakdown,
    score_breakdown: maintainabilityBreakdown,
    complexity_summary: complexitySummary,
    duplication_summary: dupSummary,
    code_smells_count: smellsCount,
    total_smells_count: smellsCount,
    code_smells: smellsList,
    smells: smellsList,
    created_at: raw.created_at || null,
  };
}

export async function fetchRepositoryArchitecture(repoId: string): Promise<ArchitectureData> {
  const raw = await apiRequest<any>(`/api/v1/repositories/${encodeURIComponent(repoId)}/architecture`);
  return normalizeArchitectureData(raw);
}

export async function fetchRepositoryCodeQuality(repoId: string): Promise<CodeQualityData> {
  const raw = await apiRequest<any>(`/api/v1/repositories/${encodeURIComponent(repoId)}/code-quality`);
  return normalizeCodeQualityData(raw);
}

export async function triggerArchitectureAnalysis(repoId: string): Promise<{
  message: string;
  maintainability_index: number;
  maintainability_rating: string;
  smells_count: number;
}> {
  return apiRequest(`/api/v1/repositories/${encodeURIComponent(repoId)}/architecture/analyze`, {
    method: "POST",
  });
}

// ---------------------------------------------------------------------------
// Dedicated Phase 17 Security & Vulnerability Endpoints
// ---------------------------------------------------------------------------

export interface SecurityFindingItem {
  id: string;
  rule_id: string;
  finding_type: "sast" | "sca";
  category: string;
  severity: "critical" | "high" | "medium" | "low" | "informational";
  confidence: "confirmed" | "high" | "medium" | "low";
  title: string;
  description: string;
  file_path: string;
  start_line?: number | null;
  end_line?: number | null;
  symbol_name?: string | null;
  matched_pattern?: string | null;
  evidence?: Record<string, any> | null;
  suggested_remediation?: string | null;
  cve_id?: string | null;
  ghsa_id?: string | null;
  package_name?: string | null;
  installed_version?: string | null;
  fixed_version?: string | null;
  advisory_url?: string | null;
  created_at?: string;
}

export interface SecurityReportData {
  repository_id: string;
  name: string;
  total_findings: number;
  critical_count: number;
  high_count: number;
  medium_count: number;
  low_count: number;
  info_count: number;
  sast_count: number;
  sca_count: number;
  scan_status: string;
  category_summary: Record<string, number>;
  sca_summary: {
    manifests_analyzed?: string[];
    total_dependencies_parsed?: number;
    vulnerabilities_detected?: number;
    advisory_sources?: string[];
  };
  created_at?: string;
  updated_at?: string;
}

export async function fetchRepositorySecurityReport(repoId: string): Promise<SecurityReportData> {
  return apiRequest<SecurityReportData>(`/api/v1/repositories/${encodeURIComponent(repoId)}/security`);
}

export async function fetchRepositorySecurityFindings(
  repoId: string,
  options?: {
    severity?: string;
    finding_type?: string;
    category?: string;
    search?: string;
    limit?: number;
    offset?: number;
  }
): Promise<{
  repository_id: string;
  total_matched: number;
  limit: number;
  offset: number;
  findings: SecurityFindingItem[];
}> {
  const query = new URLSearchParams();
  if (options?.severity && options.severity !== "all") query.set("severity", options.severity);
  if (options?.finding_type && options.finding_type !== "all") query.set("finding_type", options.finding_type);
  if (options?.category && options.category !== "all") query.set("category", options.category);
  if (options?.search) query.set("search", options.search);
  if (options?.limit !== undefined) query.set("limit", String(options.limit));
  if (options?.offset !== undefined) query.set("offset", String(options.offset));

  const qs = query.toString() ? `?${query.toString()}` : "";
  return apiRequest(`/api/v1/repositories/${encodeURIComponent(repoId)}/security/findings${qs}`);
}

export async function triggerSecurityAnalysis(repoId: string): Promise<{
  message: string;
  repository_id: string;
  total_findings: number;
  critical_count: number;
  high_count: number;
  medium_count: number;
  low_count: number;
  sast_count: number;
  sca_count: number;
  scan_status: string;
}> {
  return apiRequest(`/api/v1/repositories/${encodeURIComponent(repoId)}/security/analyze`, {
    method: "POST",
  });
}

// ---------------------------------------------------------------------------
// Phase 19.2 Pull Request Integration Endpoints
// ---------------------------------------------------------------------------

export interface BackendPullRequest {
  id: string;
  repository_id: string;
  github_pr_id?: number | null;
  pr_number: number;
  title: string;
  description?: string | null;
  author?: string | null;
  state: string;
  base_branch: string;
  base_sha: string;
  head_branch: string;
  head_sha: string;
  html_url?: string | null;
  draft: boolean;
  mergeable?: boolean | null;
  merged_at?: string | null;
  created_at: string;
  updated_at: string;
  last_synced_at: string;
}

export interface BackendPullRequestSyncResponse {
  repository_id: string;
  synced_count: number;
  head_changed_count: number;
  pull_requests: BackendPullRequest[];
}

export async function fetchRepositoryPullRequests(
  repoId: string,
  state?: string,
  limit?: number,
  offset?: number
): Promise<BackendPullRequest[]> {
  const query = new URLSearchParams();
  if (state && state !== "all") query.set("state", state);
  if (limit !== undefined) query.set("limit", String(limit));
  if (offset !== undefined) query.set("offset", String(offset));
  const qs = query.toString() ? `?${query.toString()}` : "";
  return apiRequest(`/api/v1/repositories/${encodeURIComponent(repoId)}/pull-requests${qs}`);
}

export async function syncRepositoryPullRequests(
  repoId: string,
  state: string = "open",
  perPage: number = 30
): Promise<BackendPullRequestSyncResponse> {
  const query = new URLSearchParams({ state, per_page: String(perPage) });
  return apiRequest(`/api/v1/repositories/${encodeURIComponent(repoId)}/pull-requests/sync?${query.toString()}`, {
    method: "POST",
  });
}

export async function fetchSinglePullRequest(
  repoId: string,
  prNumber: number,
  refresh: boolean = false
): Promise<BackendPullRequest> {
  const query = refresh ? "?refresh=true" : "";
  return apiRequest(`/api/v1/repositories/${encodeURIComponent(repoId)}/pull-requests/${prNumber}${query}`);
}

export interface BackendPullRequestAnalysis {
  id: string;
  repository_id: string;
  pull_request_id?: string | null;
  pr_number: number;
  base_sha: string;
  head_sha: string;
  status: string;
  overall_risk: string;
  risk_score: number;
  policy_status: "PASSED" | "WARNING" | "FAILED";
  policy_evaluation: Record<string, any>;
  impact_summary: Record<string, any>;
  details: Record<string, any>;
  error_message?: string | null;
  created_at: string;
  completed_at?: string | null;
}

export async function fetchPullRequestAnalysis(
  repoId: string,
  prNumber: number,
  headSha?: string
): Promise<BackendPullRequestAnalysis> {
  const query = headSha ? `?head_sha=${encodeURIComponent(headSha)}` : "";
  return apiRequest(`/api/v1/repositories/${encodeURIComponent(repoId)}/pull-requests/${prNumber}/analysis${query}`);
}

export async function triggerPullRequestAnalysis(
  repoId: string,
  prNumber: number,
  force: boolean = true
): Promise<BackendPullRequestAnalysis> {
  const query = `?force=${force}`;
  return apiRequest(`/api/v1/repositories/${encodeURIComponent(repoId)}/pull-requests/${prNumber}/analyze${query}`, {
    method: "POST",
  });
}

export interface BackendPullRequestPublishResponse {
  repository_id: string;
  pr_number: number;
  head_sha: string;
  overall_status: "published" | "partially_published" | "failed";
  comment_published: boolean;
  comment_action?: "created" | "updated" | null;
  comment_id?: number | null;
  comment_url?: string | null;
  status_published: boolean;
  status_state?: string | null;
  errors: string[];
  published_at: string;
}

export async function publishPullRequestAnalysis(
  repoId: string,
  prNumber: number,
  analysisId?: string
): Promise<BackendPullRequestPublishResponse> {
  const query = analysisId ? `?analysis_id=${encodeURIComponent(analysisId)}` : "";
  return apiRequest(`/api/v1/repositories/${encodeURIComponent(repoId)}/pull-requests/${prNumber}/publish${query}`, {
    method: "POST",
  });
}
