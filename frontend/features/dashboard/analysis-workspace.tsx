"use client";

import { useState, useMemo } from "react";
import dynamic from "next/dynamic";
import {
  FileCode,
  Search,
  Network,
  ShieldAlert,
  GitCommit,
  Trash2,
  Copy,
  Check,
  Code2,
  Layers,
  Plus,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  PanelLeftClose,
  PanelLeft,
  GitBranch,
  Clock,
  X,
} from "lucide-react";
import { ExportButton } from "@/features/analysis/export-button";
import {
  ChangeAnalysisResult,
  RepoHealthMetrics,
  RepoKnowledgeGraph,
  RiskBreakdownItem,
} from "@/types/api";
import { EnrichedAnalysisResult } from "@/lib/changeradar-api";

const DependencyGraph = dynamic(
  () => import("./dependency-graph").then((m) => ({ default: m.DependencyGraph })),
  {
    ssr: false,
    loading: () => (
      <div
        style={{
          display: "flex",
          height: 400,
          alignItems: "center",
          justifyContent: "center",
          borderRadius: 8,
          border: "1px solid #263247",
          background: "#0F1520",
          fontSize: 12,
          color: "#94A3B8",
        }}
      >
        Loading dependency graph…
      </div>
    ),
  }
);

export interface AnalysisWorkspaceProps {
  analysis: ChangeAnalysisResult | null;
  analyses?: ChangeAnalysisResult[];
  selectedAnalysisId?: string | null;
  onSelectAnalysis?: (id: string) => void;
  knowledgeGraph: RepoKnowledgeGraph | null;
  healthMetrics?: RepoHealthMetrics | null;
  activeRepoId: string | null;
  repositoryName?: string;
  onSelectRule: (item: RiskBreakdownItem) => void;
  onDeleteAnalysis: (id: string) => void;
  onStartNewAnalysis: () => void;
}

function getRiskBadgeStyle(level?: string, score?: number): { bg: string; color: string; border: string } {
  const l = (level || "LOW").toUpperCase();
  if (l === "CRITICAL" || (score !== undefined && score >= 75)) {
    return { bg: "rgba(240, 100, 100, 0.15)", color: "#F06464", border: "rgba(240, 100, 100, 0.3)" };
  }
  if (l === "HIGH" || (score !== undefined && score >= 50)) {
    return { bg: "rgba(249, 115, 22, 0.15)", color: "#F97316", border: "rgba(249, 115, 22, 0.3)" };
  }
  if (l === "MEDIUM" || (score !== undefined && score >= 25)) {
    return { bg: "rgba(245, 185, 66, 0.15)", color: "#F5B942", border: "rgba(245, 185, 66, 0.3)" };
  }
  return { bg: "rgba(34, 197, 139, 0.15)", color: "#22C58B", border: "rgba(34, 197, 139, 0.3)" };
}

function getPolicyVerdict(score: number): { label: string; bg: string; color: string; border: string } {
  if (score >= 60) {
    return { label: "POLICY BLOCKED", bg: "rgba(240, 100, 100, 0.15)", color: "#F06464", border: "rgba(240, 100, 100, 0.3)" };
  }
  if (score >= 30) {
    return { label: "NEEDS REVIEW", bg: "rgba(245, 185, 66, 0.15)", color: "#F5B942", border: "rgba(245, 185, 66, 0.3)" };
  }
  return { label: "POLICY PASSED", bg: "rgba(34, 197, 139, 0.15)", color: "#22C58B", border: "rgba(34, 197, 139, 0.3)" };
}

function formatInvestigationDate(ts?: string | number | null): string {
  if (!ts) return "Recent";
  try {
    const d = new Date(ts);
    if (isNaN(d.getTime())) return String(ts);
    return d.toLocaleDateString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  } catch {
    return String(ts);
  }
}

export function AnalysisWorkspace({
  analysis,
  analyses = [],
  selectedAnalysisId,
  onSelectAnalysis,
  knowledgeGraph,
  activeRepoId,
  repositoryName,
  onSelectRule,
  onDeleteAnalysis,
  onStartNewAnalysis,
}: AnalysisWorkspaceProps) {
  const [internalSelectedId, setInternalSelectedId] = useState<string | null>(null);
  const [searchHistory, setSearchHistory] = useState("");
  const [riskFilter, setRiskFilter] = useState<"ALL" | "HIGH" | "MEDIUM" | "LOW">("ALL");
  const [isHistoryCollapsed, setIsHistoryCollapsed] = useState(false);
  const [showGraph, setShowGraph] = useState(false);
  const [copiedSha, setCopiedSha] = useState(false);
  const [copiedPath, setCopiedPath] = useState<string | null>(null);
  const [symbolSearch, setSymbolSearch] = useState("");

  // Active investigation list:
  const historyList = useMemo(() => {
    if (analyses && analyses.length > 0) return analyses;
    if (analysis) return [analysis];
    return [];
  }, [analyses, analysis]);

  // Current selected analysis:
  const activeAnalysis = useMemo(() => {
    if (selectedAnalysisId !== undefined) {
      if (selectedAnalysisId === null || selectedAnalysisId === "") return null;
      const match = historyList.find((a) => a.id === selectedAnalysisId);
      if (match) return match;
    }
    if (internalSelectedId) {
      const match = historyList.find((a) => a.id === internalSelectedId);
      if (match) return match;
    }
    if (analysis) return analysis;
    if (selectedAnalysisId === undefined && historyList.length > 0) return historyList[0];
    return null;
  }, [selectedAnalysisId, internalSelectedId, historyList, analysis]);

  // Risk filter counts:
  const riskCounts = useMemo(() => {
    const counts = { ALL: historyList.length, HIGH: 0, MEDIUM: 0, LOW: 0 };
    for (const anl of historyList) {
      const lvl = (anl.risk?.level || "LOW").toUpperCase();
      if (lvl === "HIGH" || lvl === "CRITICAL" || anl.risk?.score >= 50) {
        counts.HIGH++;
      } else if (lvl === "MEDIUM" || anl.risk?.score >= 25) {
        counts.MEDIUM++;
      } else {
        counts.LOW++;
      }
    }
    return counts;
  }, [historyList]);

  // Filter history list by search & risk pill:
  const filteredHistory = useMemo(() => {
    return historyList.filter((a) => {
      // 1. Risk pill filter
      if (riskFilter !== "ALL") {
        const lvl = (a.risk?.level || "LOW").toUpperCase();
        const score = a.risk?.score ?? 0;
        if (riskFilter === "HIGH") {
          if (lvl !== "HIGH" && lvl !== "CRITICAL" && score < 50) return false;
        } else if (riskFilter === "MEDIUM") {
          if ((lvl !== "MEDIUM" && (score < 25 || score >= 50)) || lvl === "HIGH" || lvl === "CRITICAL") return false;
        } else if (riskFilter === "LOW") {
          if (lvl !== "LOW" && score >= 25) return false;
        }
      }

      // 2. Search query (matches ID, trigger, commit SHAs, branch)
      if (searchHistory.trim()) {
        const q = searchHistory.toLowerCase().trim();
        const idMatch = a.id?.toLowerCase().includes(q);
        const triggerMatch = a.trigger?.toLowerCase().includes(q);
        const headMatch = (a as any).head_commit?.toLowerCase().includes(q);
        const baseMatch = (a as any).base_commit?.toLowerCase().includes(q);
        const branchMatch = (a as any).branch?.toLowerCase().includes(q);
        if (!idMatch && !triggerMatch && !headMatch && !baseMatch && !branchMatch) {
          return false;
        }
      }

      return true;
    });
  }, [historyList, riskFilter, searchHistory]);

  // Extracted modified/AST symbols:
  const changedSymbols = useMemo(() => {
    if (!activeAnalysis) return [];
    const enriched = activeAnalysis as EnrichedAnalysisResult | null;
    const rawMods = enriched?.raw_report?.modified_symbols;
    if (rawMods && rawMods.length > 0) {
      return rawMods.map((m) => ({
        id: m.id || `${m.file_path}:${m.name}`,
        name: m.name,
        filePath: m.file_path || "",
        kind: `${m.change_type || "mod"} ${m.symbol_type || "symbol"}`,
        line: m.start_line ? `${m.start_line}-${m.end_line || m.start_line}` : "",
      }));
    }

    const allNodes = [
      ...(activeAnalysis?.dependency_graph?.nodes || []),
      ...(knowledgeGraph?.nodes || []),
    ];
    const seen = new Set<string>();
    const res: Array<{ id: string; name: string; filePath: string; kind: string; line: string }> = [];
    for (const n of allNodes) {
      if (n.kind === "file" || n.kind === "folder" || n.kind === "module") continue;
      const key = `${n.path}:${n.label}`;
      if (seen.has(key)) continue;
      seen.add(key);
      res.push({
        id: n.id || key,
        name: n.label,
        filePath: n.path || "",
        kind: n.kind,
        line: "",
      });
    }
    return res;
  }, [activeAnalysis, knowledgeGraph]);

  // Filtered symbols by search:
  const visibleSymbols = useMemo(() => {
    if (!symbolSearch.trim()) return changedSymbols;
    const q = symbolSearch.toLowerCase().trim();
    return changedSymbols.filter(
      (s) => s.name.toLowerCase().includes(q) || s.filePath.toLowerCase().includes(q) || s.kind.toLowerCase().includes(q)
    );
  }, [changedSymbols, symbolSearch]);

  const impactMetrics = activeAnalysis?.impact_metrics || activeAnalysis?.risk?.impact_metrics;

  const handleCopySha = (sha: string) => {
    navigator.clipboard.writeText(sha);
    setCopiedSha(true);
    setTimeout(() => setCopiedSha(false), 1500);
  };

  const handleCopyPath = (path: string, e: React.MouseEvent) => {
    e.stopPropagation();
    navigator.clipboard.writeText(path);
    setCopiedPath(path);
    setTimeout(() => setCopiedPath(null), 1500);
  };

  const handleSelect = (id: string) => {
    setInternalSelectedId(id);
    if (onSelectAnalysis) {
      onSelectAnalysis(id);
    }
  };

  // If completely empty (zero analyses in history):
  if (!activeAnalysis && historyList.length === 0) {
    return (
      <div
        style={{
          background: "#141C29",
          border: "1px dashed #263247",
          borderRadius: 8,
          padding: "60px 24px",
          textAlign: "center",
        }}
      >
        <div
          style={{
            width: 44,
            height: 44,
            background: "rgba(57, 139, 255, 0.1)",
            border: "1px solid rgba(57, 139, 255, 0.2)",
            borderRadius: 8,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            margin: "0 auto 14px",
          }}
        >
          <GitCommit style={{ width: 22, height: 22, color: "#398BFF" }} />
        </div>
        <h3 style={{ fontSize: 14, fontWeight: 600, color: "#F1F5F9", marginBottom: 6 }}>
          No Investigations Recorded
        </h3>
        <p style={{ fontSize: 12, color: "#94A3B8", maxWidth: 360, margin: "0 auto 16px", lineHeight: 1.5 }}>
          No code change investigation records exist for this repository yet. Run an analysis on a commit comparison or PR diff to get started.
        </p>
        <button
          type="button"
          onClick={onStartNewAnalysis}
          style={{
            background: "#398BFF",
            color: "#FFFFFF",
            border: "none",
            borderRadius: 6,
            padding: "8px 18px",
            fontSize: 12,
            fontWeight: 600,
            cursor: "pointer",
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            boxShadow: "0 2px 8px rgba(57, 139, 255, 0.35)",
            transition: "all 0.15s ease",
          }}
        >
          <Plus style={{ width: 14, height: 14 }} />
          <span>Start First Analysis</span>
        </button>
      </div>
    );
  }

  const riskBadge = activeAnalysis ? getRiskBadgeStyle(activeAnalysis.risk.level, activeAnalysis.risk.score) : null;
  const verdict = activeAnalysis ? getPolicyVerdict(activeAnalysis.risk.score) : null;

  // Breakdown contributors for bar:
  const breakdownItems = activeAnalysis?.risk?.risk_breakdown || [];
  const totalScore = Math.max(1, activeAnalysis?.risk?.score || 1);

  // Breaking changes signal count:
  const breakingSignals = activeAnalysis?.risk?.risk_breakdown?.filter(
    (r) =>
      r.category?.toLowerCase().includes("breaking") ||
      r.rule?.toLowerCase().includes("breaking") ||
      r.name?.toLowerCase().includes("breaking")
  ) || [];
  const breakingCount = breakingSignals.length;

  // Selected Commit & Ref metadata:
  const displaySha = activeAnalysis
    ? (activeAnalysis as any).head_commit
      ? (activeAnalysis as any).head_commit.slice(0, 7)
      : activeAnalysis.trigger?.startsWith("commit:")
      ? activeAnalysis.trigger.replace("commit:", "").slice(0, 7)
      : activeAnalysis.id.slice(0, 8)
    : "—";

  const fullSha = activeAnalysis
    ? (activeAnalysis as any).head_commit || activeAnalysis.trigger || activeAnalysis.id
    : "";

  const baseRef = (activeAnalysis as any)?.base_commit
    ? (activeAnalysis as any).base_commit.slice(0, 7)
    : null;
  const headRef = (activeAnalysis as any)?.head_commit
    ? (activeAnalysis as any).head_commit.slice(0, 7)
    : null;
  const branchName = (activeAnalysis as any)?.branch || null;
  const analysisTimestamp = activeAnalysis
    ? formatInvestigationDate((activeAnalysis as any).created_at || (activeAnalysis as any).timestamp)
    : "—";

  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: isHistoryCollapsed ? "44px 1fr" : "255px 1fr",
        gap: 16,
        alignItems: "start",
        transition: "grid-template-columns 0.2s ease",
      }}
    >
      {/* ────────────────────────────────────────────────────────── */}
      {/* 1. LEFT PANEL - Investigation History                      */}
      {/* ────────────────────────────────────────────────────────── */}
      {isHistoryCollapsed ? (
        /* Collapsed Rail */
        <div
          style={{
            background: "#141C29",
            border: "1px solid #263247",
            borderRadius: 8,
            padding: "10px 4px",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 12,
            minHeight: 380,
          }}
        >
          <button
            type="button"
            onClick={() => setIsHistoryCollapsed(false)}
            title={`Expand Investigation History (${historyList.length})`}
            style={{
              background: "rgba(57, 139, 255, 0.1)",
              border: "1px solid rgba(57, 139, 255, 0.25)",
              color: "#398BFF",
              borderRadius: 6,
              width: 32,
              height: 32,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              cursor: "pointer",
            }}
          >
            <PanelLeft style={{ width: 16, height: 16 }} />
          </button>

          <span
            style={{
              fontSize: 10,
              fontWeight: 700,
              fontFamily: "monospace",
              color: "#94A3B8",
              writingMode: "vertical-rl",
              letterSpacing: "0.1em",
              textTransform: "uppercase",
              padding: "4px 0",
            }}
          >
            History ({historyList.length})
          </span>

          {/* Mini active indicator dot */}
          {activeAnalysis && (
            <div
              title={`Active: ${activeAnalysis.id}`}
              style={{
                width: 8,
                height: 8,
                borderRadius: "50%",
                background: "#398BFF",
                boxShadow: "0 0 6px rgba(57, 139, 255, 0.6)",
              }}
            />
          )}
        </div>
      ) : (
        /* Expanded History Panel */
        <div
          style={{
            background: "#141C29",
            border: "1px solid #263247",
            borderRadius: 8,
            overflow: "hidden",
            display: "flex",
            flexDirection: "column",
            boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
          }}
        >
          {/* Panel Header */}
          <div
            style={{
              padding: "10px 12px",
              borderBottom: "1px solid #263247",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 7 }}>
              <GitCommit style={{ width: 14, height: 14, color: "#398BFF" }} />
              <span style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9", letterSpacing: "0.02em" }}>
                Investigations
              </span>
              <span style={{ fontSize: 10, color: "#64748B", fontFamily: "monospace" }}>
                ({historyList.length})
              </span>
            </div>
            <button
              type="button"
              onClick={() => setIsHistoryCollapsed(true)}
              title="Collapse History Panel"
              style={{
                background: "transparent",
                border: "none",
                color: "#64748B",
                cursor: "pointer",
                padding: "2px 4px",
                borderRadius: 4,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
              }}
              onMouseEnter={(e) => {
                (e.currentTarget as HTMLButtonElement).style.color = "#F1F5F9";
              }}
              onMouseLeave={(e) => {
                (e.currentTarget as HTMLButtonElement).style.color = "#64748B";
              }}
            >
              <PanelLeftClose style={{ width: 14, height: 14 }} />
            </button>
          </div>

          {/* Search Input */}
          <div style={{ padding: "8px 10px", borderBottom: "1px solid #263247", background: "#0F1520" }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                background: "#141C29",
                border: "1px solid #263247",
                borderRadius: 6,
                padding: "4px 8px",
              }}
            >
              <Search style={{ width: 12, height: 12, color: "#64748B", flexShrink: 0 }} />
              <input
                type="text"
                placeholder="Search SHA, branch..."
                value={searchHistory}
                onChange={(e) => setSearchHistory(e.target.value)}
                style={{
                  width: "100%",
                  background: "transparent",
                  border: "none",
                  outline: "none",
                  color: "#F1F5F9",
                  fontSize: 11,
                  fontFamily: "var(--font-mono, monospace)",
                }}
              />
              {searchHistory && (
                <button
                  type="button"
                  onClick={() => setSearchHistory("")}
                  style={{
                    background: "transparent",
                    border: "none",
                    color: "#64748B",
                    cursor: "pointer",
                    padding: 0,
                    display: "flex",
                    alignItems: "center",
                  }}
                >
                  <X style={{ width: 12, height: 12 }} />
                </button>
              )}
            </div>
          </div>

          {/* Risk Filter Pills */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 4,
              padding: "6px 8px",
              borderBottom: "1px solid #263247",
              background: "#0F1520",
              overflowX: "auto",
            }}
          >
            {(
              [
                { key: "ALL", label: "All", count: riskCounts.ALL },
                { key: "HIGH", label: "High", count: riskCounts.HIGH, color: "#F06464" },
                { key: "MEDIUM", label: "Med", count: riskCounts.MEDIUM, color: "#F5B942" },
                { key: "LOW", label: "Low", count: riskCounts.LOW, color: "#22C58B" },
              ] as const
            ).map((filter) => {
              const isActive = riskFilter === filter.key;
              return (
                <button
                  key={filter.key}
                  type="button"
                  onClick={() => setRiskFilter(filter.key)}
                  style={{
                    flex: 1,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: 3,
                    padding: "3px 4px",
                    borderRadius: 4,
                    fontSize: 10,
                    fontWeight: 600,
                    fontFamily: "monospace",
                    cursor: "pointer",
                    border: isActive
                      ? filter.key === "ALL"
                        ? "1px solid rgba(57, 139, 255, 0.4)"
                        : `1px solid ${filter.color}50`
                      : "1px solid transparent",
                    background: isActive
                      ? filter.key === "ALL"
                        ? "rgba(57, 139, 255, 0.15)"
                        : `${filter.color}18`
                      : "transparent",
                    color: isActive
                      ? filter.key === "ALL"
                        ? "#398BFF"
                        : filter.color
                      : "#64748B",
                    transition: "all 0.12s ease",
                  }}
                >
                  <span>{filter.label}</span>
                  <span style={{ opacity: 0.75, fontSize: 9 }}>({filter.count})</span>
                </button>
              );
            })}
          </div>

          {/* List of Investigations */}
          <div style={{ maxHeight: 580, overflowY: "auto", display: "flex", flexDirection: "column" }}>
            {filteredHistory.length === 0 ? (
              <div style={{ padding: "32px 14px", textAlign: "center", fontSize: 11, color: "#94A3B8" }}>
                <div>No matching runs.</div>
                {(searchHistory || riskFilter !== "ALL") && (
                  <button
                    type="button"
                    onClick={() => {
                      setSearchHistory("");
                      setRiskFilter("ALL");
                    }}
                    style={{
                      background: "transparent",
                      border: "none",
                      color: "#398BFF",
                      fontSize: 11,
                      marginTop: 6,
                      cursor: "pointer",
                      textDecoration: "underline",
                    }}
                  >
                    Reset filters
                  </button>
                )}
              </div>
            ) : (
              filteredHistory.map((anl) => {
                const isSelected = activeAnalysis?.id === anl.id;
                const badge = getRiskBadgeStyle(anl.risk.level, anl.risk.score);
                const dateStr = formatInvestigationDate((anl as any).created_at || (anl as any).timestamp);
                const itemSha = (anl as any).head_commit
                  ? (anl as any).head_commit.slice(0, 7)
                  : anl.trigger?.startsWith("commit:")
                  ? anl.trigger.replace("commit:", "").slice(0, 7)
                  : anl.id.slice(0, 8);

                return (
                  <button
                    key={anl.id}
                    type="button"
                    onClick={() => handleSelect(anl.id)}
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: 4,
                      padding: "9px 12px",
                      textAlign: "left",
                      cursor: "pointer",
                      border: "none",
                      borderBottom: "1px solid #263247",
                      borderLeft: isSelected ? "3px solid #398BFF" : "3px solid transparent",
                      background: isSelected ? "rgba(57, 139, 255, 0.12)" : "transparent",
                      transition: "all 0.12s ease",
                    }}
                    onMouseEnter={(e) => {
                      if (!isSelected) (e.currentTarget as HTMLButtonElement).style.background = "rgba(255,255,255,0.03)";
                    }}
                    onMouseLeave={(e) => {
                      if (!isSelected) (e.currentTarget as HTMLButtonElement).style.background = "transparent";
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                        <span
                          style={{
                            fontSize: 10,
                            fontWeight: 700,
                            fontFamily: "monospace",
                            padding: "1px 5px",
                            borderRadius: 3,
                            background: badge.bg,
                            color: badge.color,
                            border: `1px solid ${badge.border}`,
                            flexShrink: 0,
                          }}
                        >
                          {Math.round(anl.risk.score)}
                        </span>

                        <span
                          style={{
                            fontFamily: "var(--font-mono, monospace)",
                            fontSize: 11,
                            fontWeight: isSelected ? 700 : 500,
                            color: isSelected ? "#398BFF" : "#F1F5F9",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                          title={anl.id}
                        >
                          {itemSha}
                        </span>
                      </div>

                      <span style={{ fontSize: 9, color: "#64748B", textTransform: "uppercase", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 85 }} title={anl.trigger || "manual"}>
                        {anl.trigger || "manual"}
                      </span>
                    </div>

                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 10, color: "#94A3B8" }}>
                      <span>{dateStr}</span>
                      <span style={{ fontFamily: "monospace", color: "#64748B" }}>
                        {anl.changed_files.length} {anl.changed_files.length === 1 ? "file" : "files"}
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}

      {/* ────────────────────────────────────────────────────────── */}
      {/* 2. RIGHT PANEL - Investigation Details                     */}
      {/* ────────────────────────────────────────────────────────── */}
      {activeAnalysis ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 14, minWidth: 0, width: "100%", overflow: "hidden" }}>
          {/* Compact Well-Organized Investigation Header */}
          <div
            style={{
              background: "#141C29",
              border: "1px solid #263247",
              borderRadius: 8,
              padding: "12px 16px",
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
              minWidth: 0,
              boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
            }}
          >
            {/* Left: Commit info, refs, verdict & score */}
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, minWidth: 0 }}>
              {/* Commit SHA Badge with copy action */}
              <div
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  height: 24,
                  boxSizing: "border-box",
                  background: "rgba(57, 139, 255, 0.08)",
                  border: "1px solid rgba(57, 139, 255, 0.25)",
                  borderRadius: 6,
                  padding: "0 8px",
                }}
              >
                <GitCommit style={{ width: 13, height: 13, color: "#398BFF" }} />
                <span
                  title={fullSha}
                  style={{
                    fontFamily: "var(--font-mono, monospace)",
                    fontSize: 12,
                    fontWeight: 700,
                    color: "#398BFF",
                  }}
                >
                  {displaySha}
                </span>
                <button
                  type="button"
                  onClick={() => handleCopySha(fullSha)}
                  title="Copy SHA / Trigger ID"
                  style={{
                    background: "transparent",
                    border: "none",
                    color: copiedSha ? "#22C58B" : "#64748B",
                    cursor: "pointer",
                    padding: 0,
                    display: "flex",
                    alignItems: "center",
                    marginLeft: 2,
                  }}
                >
                  {copiedSha ? <Check style={{ width: 11, height: 11 }} /> : <Copy style={{ width: 11, height: 11 }} />}
                </button>
              </div>

              {/* Base & Head Refs (if available) */}
              {baseRef && headRef ? (
                <div
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                    height: 24,
                    boxSizing: "border-box",
                    fontSize: 11,
                    fontFamily: "var(--font-mono, monospace)",
                    color: "#94A3B8",
                    background: "#0F1520",
                    border: "1px solid #263247",
                    borderRadius: 4,
                    padding: "0 8px",
                  }}
                >
                  <span>{baseRef}</span>
                  <span style={{ color: "#64748B" }}>..</span>
                  <span style={{ color: "#F1F5F9" }}>{headRef}</span>
                </div>
              ) : activeAnalysis.trigger && activeAnalysis.trigger !== displaySha ? (
                <span
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    height: 24,
                    boxSizing: "border-box",
                    fontSize: 11,
                    fontFamily: "var(--font-mono, monospace)",
                    color: "#94A3B8",
                    background: "#0F1520",
                    border: "1px solid #263247",
                    borderRadius: 4,
                    padding: "0 8px",
                  }}
                >
                  {activeAnalysis.trigger}
                </span>
              ) : null}

              {/* Branch name if present */}
              {branchName && (
                <span
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                    height: 24,
                    boxSizing: "border-box",
                    fontSize: 11,
                    fontFamily: "var(--font-mono, monospace)",
                    color: "#94A3B8",
                    background: "rgba(148, 163, 184, 0.1)",
                    border: "1px solid #263247",
                    borderRadius: 4,
                    padding: "0 8px",
                  }}
                >
                  <GitBranch style={{ width: 11, height: 11, color: "#398BFF" }} />
                  {branchName}
                </span>
              )}

              {/* Policy verdict badge */}
              {verdict && (
                <span
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    height: 24,
                    boxSizing: "border-box",
                    fontSize: 10,
                    fontWeight: 700,
                    textTransform: "uppercase",
                    letterSpacing: "0.05em",
                    padding: "0 8px",
                    borderRadius: 4,
                    background: verdict.bg,
                    color: verdict.color,
                    border: `1px solid ${verdict.border}`,
                    fontFamily: "monospace",
                  }}
                >
                  {verdict.label}
                </span>
              )}

              {/* Risk Score Pill */}
              {riskBadge && (
                <span
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    height: 24,
                    boxSizing: "border-box",
                    fontSize: 10,
                    fontWeight: 700,
                    textTransform: "uppercase",
                    padding: "0 8px",
                    borderRadius: 4,
                    background: riskBadge.bg,
                    color: riskBadge.color,
                    border: `1px solid ${riskBadge.border}`,
                    fontFamily: "monospace",
                  }}
                >
                  {(activeAnalysis.risk.level || "LOW").toUpperCase()} · {Math.round(activeAnalysis.risk.score)}/100
                </span>
              )}

              {/* Timestamp */}
              <div
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                  height: 24,
                  fontSize: 11,
                  color: "#64748B",
                  marginLeft: 4,
                }}
              >
                <Clock style={{ width: 11, height: 11 }} />
                <span>{analysisTimestamp}</span>
              </div>
            </div>

            {/* Right: Actions (Export & Delete) */}
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              {activeRepoId && (
                <ExportButton
                  analysisId={activeAnalysis.id}
                  repositoryId={activeRepoId}
                  repositoryName={repositoryName}
                  disabled={!activeAnalysis.risk?.score && activeAnalysis.risk?.score !== 0}
                />
              )}

              <button
                type="button"
                onClick={() => onDeleteAnalysis(activeAnalysis.id)}
                title="Delete this analysis"
                style={{
                  background: "transparent",
                  border: "1px solid rgba(240, 100, 100, 0.3)",
                  color: "#F06464",
                  borderRadius: 6,
                  padding: "5px 10px",
                  fontSize: 11,
                  display: "flex",
                  alignItems: "center",
                  gap: 4,
                  cursor: "pointer",
                  transition: "all 0.12s ease",
                }}
                onMouseEnter={(e) => {
                  (e.currentTarget as HTMLButtonElement).style.background = "rgba(240, 100, 100, 0.1)";
                }}
                onMouseLeave={(e) => {
                  (e.currentTarget as HTMLButtonElement).style.background = "transparent";
                }}
              >
                <Trash2 style={{ width: 12, height: 12 }} />
                <span>Delete</span>
              </button>
            </div>
          </div>

          {/* 6-Metric Analysis Summary Grid */}
          <div className="grid grid-cols-2 lg:grid-cols-3 min-[1360px]:grid-cols-6 gap-3.5 min-w-0 w-full">
            {/* 1. Modified Files */}
            <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "12px 14px", minWidth: 0, minHeight: 96, display: "flex", flexDirection: "column", justifyContent: "space-between", boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 5, fontSize: 10, color: "#94A3B8", textTransform: "uppercase", letterSpacing: "0.04em", fontWeight: 600, height: 28 }}>
                <FileCode style={{ width: 13, height: 13, color: "#398BFF", marginTop: 1, flexShrink: 0 }} />
                <span style={{ lineHeight: 1.3 }} title="Modified Files">Modified Files</span>
              </div>
              <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "var(--font-mono, monospace)", color: "#F1F5F9", margin: "4px 0", lineHeight: 1.2 }}>
                {activeAnalysis.changed_files.length}
              </div>
              <div style={{ fontSize: 10, color: "#64748B", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", lineHeight: 1.3 }}>Source paths in diff</div>
            </div>

            {/* 2. Modified Symbols */}
            <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "12px 14px", minWidth: 0, minHeight: 96, display: "flex", flexDirection: "column", justifyContent: "space-between", boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 5, fontSize: 10, color: "#94A3B8", textTransform: "uppercase", letterSpacing: "0.04em", fontWeight: 600, height: 28 }}>
                <Code2 style={{ width: 13, height: 13, color: "#398BFF", marginTop: 1, flexShrink: 0 }} />
                <span style={{ lineHeight: 1.3 }} title="Modified Symbols">Modified Symbols</span>
              </div>
              <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "var(--font-mono, monospace)", color: "#398BFF", margin: "4px 0", lineHeight: 1.2 }}>
                {changedSymbols.length}
              </div>
              <div style={{ fontSize: 10, color: "#64748B", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", lineHeight: 1.3 }}>Functions & classes</div>
            </div>

            {/* 3. Directly Affected Modules */}
            <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "12px 14px", minWidth: 0, minHeight: 96, display: "flex", flexDirection: "column", justifyContent: "space-between", boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 5, fontSize: 10, color: "#94A3B8", textTransform: "uppercase", letterSpacing: "0.04em", fontWeight: 600, height: 28 }}>
                <Layers style={{ width: 13, height: 13, color: "#398BFF", marginTop: 1, flexShrink: 0 }} />
                <span style={{ lineHeight: 1.3 }} title="Affected Modules">Affected Modules</span>
              </div>
              <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "var(--font-mono, monospace)", color: "#F1F5F9", margin: "4px 0", lineHeight: 1.2 }}>
                {activeAnalysis.impacted_modules.length}
              </div>
              <div style={{ fontSize: 10, color: "#64748B", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", lineHeight: 1.3 }}>Direct package reach</div>
            </div>

            {/* 4. Transitive Impact */}
            <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "12px 14px", minWidth: 0, minHeight: 96, display: "flex", flexDirection: "column", justifyContent: "space-between", boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 5, fontSize: 10, color: "#94A3B8", textTransform: "uppercase", letterSpacing: "0.04em", fontWeight: 600, height: 28 }}>
                <Network style={{ width: 13, height: 13, color: "#F5B942", marginTop: 1, flexShrink: 0 }} />
                <span style={{ lineHeight: 1.3 }} title="Transitive Reach">Transitive Reach</span>
              </div>
              <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "var(--font-mono, monospace)", color: "#F5B942", margin: "4px 0", lineHeight: 1.2 }}>
                {impactMetrics?.transitive_dependents ?? 0}
              </div>
              <div style={{ fontSize: 10, color: "#64748B", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", lineHeight: 1.3 }}>Deep call propagation</div>
            </div>

            {/* 5. Breaking Changes */}
            <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "12px 14px", minWidth: 0, minHeight: 96, display: "flex", flexDirection: "column", justifyContent: "space-between", boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 5, fontSize: 10, color: "#94A3B8", textTransform: "uppercase", letterSpacing: "0.04em", fontWeight: 600, height: 28 }}>
                <AlertTriangle style={{ width: 13, height: 13, color: breakingCount > 0 ? "#F06464" : "#22C58B", marginTop: 1, flexShrink: 0 }} />
                <span style={{ lineHeight: 1.3 }} title="Breaking Changes">Breaking Changes</span>
              </div>
              <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "var(--font-mono, monospace)", color: breakingCount > 0 ? "#F06464" : "#22C58B", margin: "4px 0", lineHeight: 1.2 }}>
                {breakingCount}
              </div>
              <div style={{ fontSize: 10, color: breakingCount > 0 ? "#F06464" : "#64748B", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", lineHeight: 1.3 }}>
                {breakingCount > 0 ? "Breaking API signals" : "No breaking signatures"}
              </div>
            </div>

            {/* 6. Recommended Tests */}
            <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "12px 14px", minWidth: 0, minHeight: 96, display: "flex", flexDirection: "column", justifyContent: "space-between", boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 5, fontSize: 10, color: "#94A3B8", textTransform: "uppercase", letterSpacing: "0.04em", fontWeight: 600, height: 28 }}>
                <CheckCircle2 style={{ width: 13, height: 13, color: "#22C58B", marginTop: 1, flexShrink: 0 }} />
                <span style={{ lineHeight: 1.3 }} title="Recommended Tests">Recommended Tests</span>
              </div>
              <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "var(--font-mono, monospace)", color: "#22C58B", margin: "4px 0", lineHeight: 1.2 }}>
                {activeAnalysis.risk.recommendations?.length ?? 0}
              </div>
              <div style={{ fontSize: 10, color: "#64748B", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", lineHeight: 1.3 }}>Targeted test specs</div>
            </div>
          </div>

          {/* Risk Breakdown: Horizontal Bar with Contributor Scores */}
          <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: 16, marginTop: 4, boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 10 }}>
              <div style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9", display: "flex", alignItems: "center", gap: 6 }}>
                <ShieldAlert style={{ width: 14, height: 14, color: "#F5B942" }} />
                <span>Risk Breakdown &amp; Contributing Drivers</span>
              </div>
              <span style={{ fontSize: 11, fontFamily: "monospace", color: "#94A3B8" }}>
                Total Score: <strong style={{ color: "#F1F5F9" }}>{Math.round(activeAnalysis.risk.score)} pts</strong>
              </span>
            </div>

            {/* Horizontal Bar */}
            <div
              style={{
                width: "100%",
                height: 8,
                background: "#0F1520",
                borderRadius: 4,
                overflow: "hidden",
                display: "flex",
                gap: 1,
                marginBottom: 12,
              }}
            >
              {breakdownItems.length === 0 ? (
                <div style={{ width: "100%", background: "#22C58B" }} />
              ) : (
                breakdownItems.map((item, idx) => {
                  const pct = Math.max(8, Math.min(100, Math.round((item.points / totalScore) * 100)));
                  const colors = ["#F06464", "#F5B942", "#398BFF", "#A855F7", "#22C58B", "#14B8A6"];
                  const col = colors[idx % colors.length];
                  return (
                    <div
                      key={idx}
                      style={{
                        width: `${pct}%`,
                        background: col,
                        transition: "all 0.2s ease",
                      }}
                      title={`${item.name || item.rule}: +${item.points} pts`}
                    />
                  );
                })
              )}
            </div>

            {/* Breakdown Items List */}
            {breakdownItems.length > 0 ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {breakdownItems.map((item, idx) => (
                  <div
                    key={idx}
                    onClick={() => onSelectRule(item)}
                    style={{
                      background: "#0F1520",
                      border: "1px solid #263247",
                      borderRadius: 6,
                      padding: "8px 12px",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 12,
                      cursor: "pointer",
                      transition: "all 0.12s ease",
                    }}
                    onMouseEnter={(e) => {
                      (e.currentTarget as HTMLDivElement).style.borderColor = "rgba(57, 139, 255, 0.35)";
                    }}
                    onMouseLeave={(e) => {
                      (e.currentTarget as HTMLDivElement).style.borderColor = "#263247";
                    }}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <span style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9" }}>
                          {item.name || item.rule}
                        </span>
                        {item.category && (
                          <span
                            style={{
                              fontSize: 9,
                              fontWeight: 600,
                              textTransform: "uppercase",
                              padding: "1px 5px",
                              borderRadius: 3,
                              background: "rgba(57, 139, 255, 0.15)",
                              color: "#398BFF",
                              fontFamily: "monospace",
                            }}
                          >
                            {item.category}
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: 11, color: "#94A3B8", marginTop: 2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {item.evidence}
                      </div>
                    </div>
                    <span style={{ fontSize: 11, fontWeight: 700, fontFamily: "monospace", color: "#F5B942", flexShrink: 0 }}>
                      +{item.points} pts
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p style={{ fontSize: 11, color: "#94A3B8", margin: 0 }}>
                No active risk rules were triggered for this change set.
              </p>
            )}
          </div>

          {/* Two Columns: Modified Symbols & Suggested Tests */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5 min-w-0 w-full items-stretch">
            {/* Modified Symbols */}
            <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "16px 18px", minWidth: 0, display: "flex", flexDirection: "column", boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12, minHeight: 24 }}>
                <div style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9", display: "flex", alignItems: "center", gap: 6 }}>
                  <Code2 style={{ width: 14, height: 14, color: "#398BFF" }} />
                  <span>Modified Symbols</span>
                </div>
                <span style={{ fontSize: 10, fontFamily: "monospace", color: "#64748B" }}>
                  {changedSymbols.length} total
                </span>
              </div>

              {/* Symbol search if list is substantial */}
              {changedSymbols.length > 5 && (
                <div style={{ marginBottom: 8 }}>
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                      background: "#0F1520",
                      border: "1px solid #263247",
                      borderRadius: 5,
                      padding: "3px 8px",
                    }}
                  >
                    <Search style={{ width: 11, height: 11, color: "#64748B" }} />
                    <input
                      type="text"
                      placeholder="Filter symbols..."
                      value={symbolSearch}
                      onChange={(e) => setSymbolSearch(e.target.value)}
                      style={{
                        width: "100%",
                        background: "transparent",
                        border: "none",
                        outline: "none",
                        color: "#F1F5F9",
                        fontSize: 10,
                        fontFamily: "var(--font-mono, monospace)",
                      }}
                    />
                  </div>
                </div>
              )}

              <div style={{ maxHeight: 260, overflowY: "auto", display: "flex", flexDirection: "column", gap: 6 }}>
                {visibleSymbols.length === 0 ? (
                  <div style={{ padding: "36px 16px", textAlign: "center", color: "#94A3B8" }}>
                    <Code2 style={{ width: 22, height: 22, color: "#475569", margin: "0 auto 8px" }} />
                    <div style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9" }}>
                      {changedSymbols.length === 0 ? "No Symbol Mutations" : "No Matching Symbols"}
                    </div>
                    <div style={{ fontSize: 11, color: "#64748B", marginTop: 4 }}>
                      {changedSymbols.length === 0 ? "No function or class modifications reported in diff." : "Try adjusting your filter query."}
                    </div>
                  </div>
                ) : (
                  visibleSymbols.map((sym, i) => (
                    <div
                      key={i}
                      style={{
                        background: "#0F1520",
                        border: "1px solid #263247",
                        borderRadius: 6,
                        padding: "7px 10px",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        fontSize: 11,
                      }}
                    >
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div style={{ fontWeight: 600, color: "#F1F5F9", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontFamily: "var(--font-mono, monospace)" }}>
                          {sym.name}
                        </div>
                        <div
                          title={sym.filePath}
                          style={{
                            fontFamily: "var(--font-mono, monospace)",
                            fontSize: 10,
                            color: "#64748B",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                            marginTop: 1,
                          }}
                        >
                          {sym.filePath}
                        </div>
                      </div>

                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                        <span
                          style={{
                            fontSize: 9,
                            fontFamily: "monospace",
                            textTransform: "uppercase",
                            padding: "1px 5px",
                            borderRadius: 3,
                            background: "#192334",
                            color: "#94A3B8",
                          }}
                        >
                          {sym.kind}
                        </span>

                        {sym.filePath && (
                          <button
                            type="button"
                            onClick={(e) => handleCopyPath(sym.filePath, e)}
                            title="Copy file path"
                            style={{
                              background: "transparent",
                              border: "none",
                              color: copiedPath === sym.filePath ? "#22C58B" : "#64748B",
                              cursor: "pointer",
                              padding: "2px",
                              display: "flex",
                              alignItems: "center",
                            }}
                          >
                            {copiedPath === sym.filePath ? (
                              <Check style={{ width: 11, height: 11 }} />
                            ) : (
                              <Copy style={{ width: 11, height: 11 }} />
                            )}
                          </button>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* Suggested Tests */}
            <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "16px 18px", minWidth: 0, display: "flex", flexDirection: "column", boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12, minHeight: 24, gap: 8 }}>
                <div style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9", display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                  <CheckCircle2 style={{ width: 14, height: 14, color: "#22C58B", flexShrink: 0 }} />
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title="Recommended Tests & Guidance">Recommended Tests</span>
                </div>
                <span style={{ fontSize: 10, fontFamily: "monospace", color: "#64748B", whiteSpace: "nowrap", flexShrink: 0 }}>
                  {activeAnalysis.risk.recommendations?.length ?? 0} specs
                </span>
              </div>

              <div style={{ maxHeight: 260, overflowY: "auto", display: "flex", flexDirection: "column", gap: 6 }}>
                {activeAnalysis.risk.recommendations && activeAnalysis.risk.recommendations.length > 0 ? (
                  activeAnalysis.risk.recommendations.map((rec, i) => (
                    <div
                      key={i}
                      style={{
                        background: "#0F1520",
                        border: "1px solid #263247",
                        borderRadius: 6,
                        padding: "8px 10px",
                        display: "flex",
                        flexDirection: "column",
                        gap: 4,
                      }}
                    >
                      <div style={{ fontSize: 11, fontWeight: 600, color: "#22C58B", display: "flex", alignItems: "center", gap: 4 }}>
                        <CheckCircle2 style={{ width: 11, height: 11, flexShrink: 0 }} />
                        <span>{rec.statement_type || "TEST GUIDANCE"}</span>
                      </div>
                      <div style={{ fontSize: 11, color: "#F1F5F9", lineHeight: 1.4 }}>
                        {rec.claim}
                      </div>
                      {rec.source_evidence && (
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            fontSize: 10,
                            fontFamily: "var(--font-mono, monospace)",
                            color: "#64748B",
                            marginTop: 2,
                          }}
                        >
                          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {rec.source_evidence}
                          </span>
                          <button
                            type="button"
                            onClick={(e) => handleCopyPath(rec.source_evidence!, e)}
                            title="Copy evidence path"
                            style={{
                              background: "transparent",
                              border: "none",
                              color: copiedPath === rec.source_evidence ? "#22C58B" : "#64748B",
                              cursor: "pointer",
                              padding: 0,
                              marginLeft: 4,
                            }}
                          >
                            {copiedPath === rec.source_evidence ? (
                              <Check style={{ width: 10, height: 10 }} />
                            ) : (
                              <Copy style={{ width: 10, height: 10 }} />
                            )}
                          </button>
                        </div>
                      )}
                    </div>
                  ))
                ) : (
                  <div style={{ padding: "36px 16px", textAlign: "center", color: "#94A3B8" }}>
                    <CheckCircle2 style={{ width: 22, height: 22, color: "#22C58B", margin: "0 auto 8px" }} />
                    <div style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9" }}>
                      Standard Test Suite
                    </div>
                    <div style={{ fontSize: 11, color: "#64748B", marginTop: 4 }}>
                      Standard unit test suite recommended for all modified lines.
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Toggleable Dependency Graph Section */}
          <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, overflow: "hidden", boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)" }}>
            <div
              style={{
                padding: "11px 16px",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                cursor: "pointer",
                background: showGraph ? "#192334" : "transparent",
                transition: "background 0.15s ease",
              }}
              onClick={() => setShowGraph(!showGraph)}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <Network style={{ width: 14, height: 14, color: "#398BFF" }} />
                <span style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9" }}>
                  Interactive Change-Impact Graph
                </span>
                <span style={{ fontSize: 10, color: "#64748B" }}>
                  ({activeAnalysis.dependency_graph?.nodes?.length ?? 0} nodes, {activeAnalysis.dependency_graph?.edges?.length ?? 0} edges)
                </span>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 6, color: "#94A3B8", fontSize: 11 }}>
                <span>{showGraph ? "Hide Graph" : "Inspect Graph"}</span>
                {showGraph ? <ChevronDown style={{ width: 14, height: 14 }} /> : <ChevronRight style={{ width: 14, height: 14 }} />}
              </div>
            </div>

            {showGraph && (
              <div style={{ padding: 14, borderTop: "1px solid #263247" }}>
                <DependencyGraph
                  nodes={activeAnalysis.dependency_graph?.nodes || []}
                  edges={activeAnalysis.dependency_graph?.edges || []}
                  changedFiles={activeAnalysis.changed_files}
                  summary={activeAnalysis.dependency_graph?.summary}
                  filtersMeta={activeAnalysis.dependency_graph?.filters_meta}
                  graphHealth={activeAnalysis.dependency_graph?.graph_health}
                />
              </div>
            )}
          </div>
        </div>
      ) : (
        /* Empty State when no investigation is selected */
        <div
          style={{
            background: "#141C29",
            border: "1px dashed #263247",
            borderRadius: 8,
            padding: "80px 24px",
            textAlign: "center",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <div
            style={{
              width: 48,
              height: 48,
              background: "rgba(57, 139, 255, 0.1)",
              border: "1px solid rgba(57, 139, 255, 0.2)",
              borderRadius: 10,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              marginBottom: 14,
            }}
          >
            <GitCommit style={{ width: 22, height: 22, color: "#398BFF" }} />
          </div>
          <h3 style={{ fontSize: 14, fontWeight: 600, color: "#F1F5F9", marginBottom: 6 }}>
            Select an Investigation
          </h3>
          <p style={{ fontSize: 12, color: "#94A3B8", maxWidth: 360, margin: "0 auto 16px", lineHeight: 1.5 }}>
            Choose an investigation from the history panel on the left (or use the search and risk filters) to inspect AST changes, blast radius, and policy gates.
          </p>
          <button
            type="button"
            onClick={onStartNewAnalysis}
            style={{
              background: "rgba(57, 139, 255, 0.12)",
              border: "1px solid rgba(57, 139, 255, 0.3)",
              color: "#398BFF",
              borderRadius: 6,
              padding: "7px 14px",
              fontSize: 12,
              fontWeight: 600,
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
            }}
          >
            <Plus style={{ width: 13, height: 13 }} />
            <span>Start New Analysis</span>
          </button>
        </div>
      )}
    </div>
  );
}
