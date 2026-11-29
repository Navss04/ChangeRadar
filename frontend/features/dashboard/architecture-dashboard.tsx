"use client";

import React, { useState, useEffect, useMemo, useCallback } from "react";
import "@xyflow/react/dist/style.css";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  Handle,
  Position,
  MarkerType,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  Boxes,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Copy,
  ExternalLink,
  FileCode,
  FileText,
  Filter,
  Folder,
  FolderTree,
  GitBranch,
  Layers,
  Network,
  RefreshCw,
  Search,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  ArchitectureData,
  CodeQualityData,
  CodeSmellItem,
  DirectoryTreeNode,
  ModuleCouplingItem,
  fetchRepositoryArchitecture,
  fetchRepositoryCodeQuality,
  triggerArchitectureAnalysis,
} from "@/lib/changeradar-api";

// ---------------------------------------------------------------------------
// Design tokens (inline)
// ---------------------------------------------------------------------------
const T = {
  bg: "#0B0F17",
  sidebar: "#0F1520",
  surface: "#141C29",
  surface2: "#192334",
  surface3: "#1D293B",
  accent: "#398BFF",
  accentHover: "#60A5FA",
  text: "#F1F5F9",
  text2: "#94A3B8",
  text3: "#64748B",
  border: "#263247",
  success: "#22C58B",
  warning: "#F5B942",
  critical: "#F06464",
  high: "#F97316",
};

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------
export interface ArchitectureDashboardProps {
  repositoryId: string | null;
  repositoryName?: string;
}

// ---------------------------------------------------------------------------
// Custom React Flow Module Node — compact design
// ---------------------------------------------------------------------------
function ModuleFlowNode({ data }: NodeProps) {
  const nodeData = data as {
    label: string;
    afferent: number;
    efferent: number;
    instability: number;
    isCircular: boolean;
    status: string;
  };

  const isCircular = nodeData.isCircular;
  const instability = nodeData.instability ?? 0;

  const borderColor = isCircular
    ? `rgba(240,100,100,0.6)`
    : `rgba(57,139,255,0.3)`;

  const bgColor = isCircular
    ? "rgba(240,100,100,0.08)"
    : T.surface;

  const instabilityColor =
    instability > 0.7 ? T.warning : instability < 0.3 ? T.success : T.text2;

  return (
    <div
      style={{
        background: bgColor,
        border: `1px solid ${borderColor}`,
        borderRadius: "8px",
        padding: "8px 12px",
        minWidth: "140px",
        maxWidth: "200px",
        boxShadow: isCircular
          ? `0 0 0 1px rgba(240,100,100,0.25)`
          : "0 1px 3px rgba(0,0,0,0.3)",
        position: "relative",
      }}
    >
      <Handle
        type="target"
        position={Position.Top}
        style={{ background: T.accent, width: 8, height: 8, border: "none" }}
      />

      {/* Label row */}
      <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 6 }}>
        <Boxes
          style={{
            width: 12,
            height: 12,
            color: isCircular ? T.critical : T.accent,
            flexShrink: 0,
          }}
        />
        <span
          style={{
            fontFamily: "monospace",
            fontSize: 11,
            fontWeight: 600,
            color: T.text,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
            maxWidth: 130,
          }}
          title={nodeData.label}
        >
          {nodeData.label}
        </span>
        {isCircular && (
          <span
            style={{
              background: "rgba(240,100,100,0.15)",
              color: T.critical,
              border: `1px solid rgba(240,100,100,0.3)`,
              borderRadius: 3,
              fontSize: 9,
              fontWeight: 600,
              padding: "1px 4px",
              letterSpacing: "0.06em",
              textTransform: "uppercase",
              flexShrink: 0,
            }}
          >
            Cycle
          </span>
        )}
      </div>

      {/* Metrics row */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "1fr 1fr 1fr",
          gap: 4,
          paddingTop: 6,
          borderTop: `1px solid ${T.border}`,
        }}
      >
        {[
          { label: "Ca", value: nodeData.afferent ?? 0 },
          { label: "Ce", value: nodeData.efferent ?? 0 },
        ].map(({ label, value }) => (
          <div key={label}>
            <span style={{ display: "block", fontSize: 9, color: T.text3, fontFamily: "monospace" }}>
              {label}
            </span>
            <span style={{ fontSize: 11, fontWeight: 600, color: T.text, fontFamily: "monospace" }}>
              {value}
            </span>
          </div>
        ))}
        <div>
          <span style={{ display: "block", fontSize: 9, color: T.text3, fontFamily: "monospace" }}>
            I
          </span>
          <span style={{ fontSize: 11, fontWeight: 600, color: instabilityColor, fontFamily: "monospace" }}>
            {instability.toFixed(2)}
          </span>
        </div>
      </div>

      <Handle
        type="source"
        position={Position.Bottom}
        style={{ background: T.accent, width: 8, height: 8, border: "none" }}
      />
    </div>
  );
}

const nodeTypes = {
  moduleNode: ModuleFlowNode,
};

// ---------------------------------------------------------------------------
// Directory Tree Recursive Component
// ---------------------------------------------------------------------------
function DirectoryTreeItem({ node, depth = 0 }: { node: DirectoryTreeNode; depth?: number }) {
  const [isOpen, setIsOpen] = useState(depth < 2);
  const isDir = node.type === "directory";
  const hasChildren = isDir && node.children && node.children.length > 0;

  return (
    <div style={{ fontFamily: "monospace", fontSize: 12 }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          padding: "3px 6px",
          borderRadius: 4,
          cursor: hasChildren ? "pointer" : "default",
          marginLeft: depth > 0 ? depth * 12 : 0,
          borderLeft: depth > 0 ? `1px solid ${T.border}` : "none",
          paddingLeft: depth > 0 ? 10 : 6,
          transition: "background 0.1s",
        }}
        onClick={() => hasChildren && setIsOpen(!isOpen)}
        onMouseEnter={(e) => {
          (e.currentTarget as HTMLDivElement).style.background = "rgba(57,139,255,0.06)";
        }}
        onMouseLeave={(e) => {
          (e.currentTarget as HTMLDivElement).style.background = "transparent";
        }}
      >
        {isDir ? (
          <>
            {hasChildren ? (
              isOpen ? (
                <ChevronDown style={{ width: 12, height: 12, color: T.text3, flexShrink: 0 }} />
              ) : (
                <ChevronRight style={{ width: 12, height: 12, color: T.text3, flexShrink: 0 }} />
              )
            ) : (
              <span style={{ width: 12, flexShrink: 0 }} />
            )}
            <Folder style={{ width: 13, height: 13, color: "rgba(57,139,255,0.7)", flexShrink: 0 }} />
          </>
        ) : (
          <>
            <span style={{ width: 12, flexShrink: 0 }} />
            <FileCode style={{ width: 13, height: 13, color: T.text3, flexShrink: 0 }} />
          </>
        )}
        <span
          style={{
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
            color: isDir ? T.text : T.text2,
            fontWeight: isDir ? 600 : 400,
          }}
        >
          {node.name}
        </span>
        {node.language && (
          <span
            style={{
              marginLeft: "auto",
              fontSize: 9,
              color: T.text3,
              background: T.surface2,
              border: `1px solid ${T.border}`,
              borderRadius: 3,
              padding: "1px 4px",
              flexShrink: 0,
            }}
          >
            {node.language}
          </span>
        )}
      </div>

      {hasChildren && isOpen && (
        <div>
          {node.children!.map((child, idx) => (
            <DirectoryTreeItem key={`${child.path}-${idx}`} node={child} depth={depth + 1} />
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Severity badge helper
// ---------------------------------------------------------------------------
function SeverityBadge({ severity }: { severity: string }) {
  const styles: Record<string, { bg: string; color: string; border: string }> = {
    critical: {
      bg: "rgba(240,100,100,0.12)",
      color: T.critical,
      border: "rgba(240,100,100,0.3)",
    },
    warning: {
      bg: "rgba(245,185,66,0.12)",
      color: T.warning,
      border: "rgba(245,185,66,0.3)",
    },
    info: {
      bg: "rgba(57,139,255,0.1)",
      color: T.accent,
      border: "rgba(57,139,255,0.25)",
    },
  };
  const s = styles[severity] ?? styles.info;
  return (
    <span
      style={{
        background: s.bg,
        color: s.color,
        border: `1px solid ${s.border}`,
        borderRadius: 4,
        fontSize: 10,
        fontWeight: 600,
        padding: "2px 6px",
        letterSpacing: "0.05em",
        textTransform: "uppercase",
        flexShrink: 0,
      }}
    >
      {severity}
    </span>
  );
}

// ---------------------------------------------------------------------------
// Metric card helper
// ---------------------------------------------------------------------------
function MetricCard({
  label,
  value,
  sub,
  color,
}: {
  label: string;
  value: React.ReactNode;
  sub?: string;
  color?: string;
}) {
  return (
    <div
      style={{
        background: T.surface,
        border: `1px solid ${T.border}`,
        borderRadius: 8,
        padding: "14px 16px",
      }}
    >
      <div
        style={{
          fontSize: 10,
          fontWeight: 600,
          color: T.text3,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          marginBottom: 8,
          fontFamily: "monospace",
        }}
      >
        {label}
      </div>
      <div
        style={{
          fontSize: 24,
          fontWeight: 700,
          color: color ?? T.text,
          fontVariantNumeric: "tabular-nums",
          lineHeight: 1,
          marginBottom: 4,
        }}
      >
        {value}
      </div>
      {sub && (
        <div style={{ fontSize: 11, color: T.text3, marginTop: 4 }}>{sub}</div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main Component
// ---------------------------------------------------------------------------
export function ArchitectureDashboard({ repositoryId, repositoryName }: ArchitectureDashboardProps) {
  const [activeSubTab, setActiveSubTab] = useState<"overview" | "modules" | "smells" | "complexity">("overview");
  const [architectureData, setArchitectureData] = useState<ArchitectureData | null>(null);
  const [codeQualityData, setCodeQualityData] = useState<CodeQualityData | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [isAnalyzing, setIsAnalyzing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Filters for code smells
  const [smellSeverityFilter, setSmellSeverityFilter] = useState<string>("all");
  const [smellTypeFilter, setSmellTypeFilter] = useState<string>("all");
  const [smellSearchQuery, setSmellSearchQuery] = useState<string>("");
  const [expandedSmellId, setExpandedSmellId] = useState<string | null>(null);

  // Load data function
  const loadData = useCallback(async () => {
    if (!repositoryId) return;
    setIsLoading(true);
    setError(null);
    try {
      const [arch, qual] = await Promise.all([
        fetchRepositoryArchitecture(repositoryId),
        fetchRepositoryCodeQuality(repositoryId),
      ]);
      setArchitectureData(arch);
      setCodeQualityData(qual);
    } catch (err: any) {
      console.error("Failed to load architecture data:", err);
      setError(err?.message || "Failed to load architecture and quality data.");
    } finally {
      setIsLoading(false);
    }
  }, [repositoryId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Trigger real-time re-analysis
  const handleTriggerAnalysis = async () => {
    if (!repositoryId) return;
    setIsAnalyzing(true);
    setError(null);
    try {
      await triggerArchitectureAnalysis(repositoryId);
      await loadData();
    } catch (err: any) {
      console.error("Analysis trigger failed:", err);
      setError(err?.message || "Failed to run architecture analysis.");
    } finally {
      setIsAnalyzing(false);
    }
  };

  // Extract normalized coupling list (safely handles array, dict, or undefined)
  const couplingList: ModuleCouplingItem[] = useMemo(() => {
    const raw = architectureData?.module_coupling_list || architectureData?.module_coupling;
    if (Array.isArray(raw)) return raw;
    if (raw && typeof raw === "object") {
      return Object.entries(raw).map(([modName, cData]: [string, any]) => {
        const data = cData || {};
        const instability = typeof data.instability === "number" ? data.instability : 0;
        const status: "stable" | "balanced" | "unstable" =
          data.status || (instability <= 0.3 ? "stable" : instability >= 0.7 ? "unstable" : "balanced");
        return {
          module: modName,
          afferent_coupling: data.afferent_coupling ?? 0,
          efferent_coupling: data.efferent_coupling ?? 0,
          instability: Number(instability.toFixed(3)),
          status,
          depends_on: Array.isArray(data.depends_on) ? data.depends_on : [],
          depended_on_by: Array.isArray(data.depended_on_by) ? data.depended_on_by : [],
        };
      });
    }
    return [];
  }, [architectureData]);

  // Convert module graph data to React Flow elements
  const { flowNodes, flowEdges } = useMemo(() => {
    if (!architectureData?.module_graph?.nodes) {
      return { flowNodes: [], flowEdges: [] };
    }

    const rawNodes = Array.isArray(architectureData.module_graph.nodes) ? architectureData.module_graph.nodes : [];
    const rawEdges = Array.isArray(architectureData.module_graph.edges) ? architectureData.module_graph.edges : [];
    const couplingMap = new Map<string, ModuleCouplingItem>();
    for (const c of couplingList) {
      couplingMap.set(c.module, c);
      couplingMap.set(`mod-${c.module}`, c);
    }

    // Layout nodes in a clean grid — tighter spacing for compact nodes
    const cols = Math.max(2, Math.ceil(Math.sqrt(rawNodes.length)));
    const xSpacing = 220;
    const ySpacing = 120;

    const nodes: Node[] = rawNodes.map((n, idx) => {
      const row = Math.floor(idx / cols);
      const col = idx % cols;
      const coupling = couplingMap.get(n.id) || couplingMap.get(n.label || "") || couplingMap.get(n.id.replace(/^mod-/, ""));

      return {
        id: n.id,
        type: "moduleNode",
        position: { x: 50 + col * xSpacing, y: 50 + row * ySpacing },
        data: {
          label: n.label || n.id,
          afferent: n.afferent_coupling ?? coupling?.afferent_coupling ?? 0,
          efferent: n.efferent_coupling ?? coupling?.efferent_coupling ?? 0,
          instability: n.instability ?? coupling?.instability ?? 0,
          isCircular: !!n.is_circular,
          status: coupling?.status || "balanced",
        },
      };
    });

    const edges: Edge[] = rawEdges.map((e, idx) => ({
      id: e.id || `edge-${e.source}-${e.target}-${idx}`,
      source: e.source,
      target: e.target,
      animated: !!e.is_circular,
      style: {
        stroke: e.is_circular ? T.critical : T.border,
        strokeWidth: e.is_circular ? 2 : 1.5,
        strokeDasharray: e.is_circular ? "4 2" : "5 3",
      },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: e.is_circular ? T.critical : "#394760",
      },
    }));

    return { flowNodes: nodes, flowEdges: edges };
  }, [architectureData, couplingList]);

  // Normalized raw smells list (safely handles code_smells and smells)
  const rawSmells: CodeSmellItem[] = useMemo(() => {
    const list = codeQualityData?.code_smells || codeQualityData?.smells;
    return Array.isArray(list) ? list : [];
  }, [codeQualityData]);

  // Filtered smells list
  const filteredSmells = useMemo(() => {
    return rawSmells.filter((smell) => {
      if (smellSeverityFilter !== "all" && smell.severity !== smellSeverityFilter) {
        return false;
      }
      if (smellTypeFilter !== "all" && smell.smell_type !== smellTypeFilter) {
        return false;
      }
      if (smellSearchQuery.trim()) {
        const query = smellSearchQuery.toLowerCase();
        const matchesFile = smell.file_path?.toLowerCase().includes(query);
        const matchesSymbol = smell.symbol_name?.toLowerCase().includes(query);
        const matchesMessage = smell.message?.toLowerCase().includes(query);
        if (!matchesFile && !matchesSymbol && !matchesMessage) return false;
      }
      return true;
    });
  }, [rawSmells, smellSeverityFilter, smellTypeFilter, smellSearchQuery]);

  // Unique smell types for filter dropdown
  const uniqueSmellTypes = useMemo(() => {
    const types = new Set<string>();
    for (const s of rawSmells) {
      if (s.smell_type) types.add(s.smell_type);
    }
    return Array.from(types).sort();
  }, [rawSmells]);

  if (!repositoryId) {
    return (
      <div
        style={{
          padding: "48px 24px",
          textAlign: "center",
          border: `1px dashed ${T.border}`,
          borderRadius: 10,
          color: T.text3,
          fontSize: 13,
          background: T.surface,
        }}
      >
        Select a repository to view architecture and code quality analysis.
      </div>
    );
  }

  const miScore = codeQualityData?.maintainability_index ?? 0;
  const miRating = codeQualityData?.maintainability_rating ?? "C";

  const miColor =
    miRating === "A" ? T.success :
    miRating === "B" ? T.accent :
    miRating === "C" ? T.warning : T.critical;

  const miBarColor =
    miScore >= 80 ? T.success :
    miScore >= 65 ? T.accent :
    miScore >= 50 ? T.warning : T.critical;

  if (isLoading && !architectureData) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
        <div style={{ height: 48, background: T.surface, borderRadius: 8, border: `1px solid ${T.border}`, animation: "cr-pulse 1.6s ease-in-out infinite" }} />
        <div style={{ display: "grid", gridTemplateColumns: "1fr 3fr", gap: 16 }}>
          <div style={{ height: 160, background: T.surface, borderRadius: 8, border: `1px solid ${T.border}`, animation: "cr-pulse 1.6s ease-in-out infinite" }} />
          <div style={{ height: 160, background: T.surface, borderRadius: 8, border: `1px solid ${T.border}`, animation: "cr-pulse 1.6s ease-in-out infinite" }} />
        </div>
        <div style={{ height: 380, background: T.surface, borderRadius: 8, border: `1px solid ${T.border}`, animation: "cr-pulse 1.6s ease-in-out infinite" }} />
      </div>
    );
  }

  // Tab definitions
  const tabs = [
    { key: "overview" as const, label: "Directory Tree", icon: FolderTree },
    { key: "modules" as const, label: "Package Cycles", icon: Network, badge: architectureData?.circular_dependencies?.length },
    { key: "smells" as const, label: "Issues", icon: AlertTriangle, badge: codeQualityData?.code_smells_count ?? rawSmells.length },
    { key: "complexity" as const, label: "Module Quality", icon: Code2, badge: couplingList.length },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>

      {/* ── Header ─────────────────────────────────────────────────────────── */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          paddingBottom: 16,
          borderBottom: `1px solid ${T.border}`,
          gap: 16,
          flexWrap: "wrap",
        }}
      >
        <div>
          <h1
            style={{
              fontSize: 20,
              fontWeight: 700,
              color: T.text,
              letterSpacing: "-0.01em",
              marginBottom: 4,
            }}
          >
            Architecture Analysis
          </h1>
          <div style={{ fontSize: 12, color: T.text3, display: "flex", alignItems: "center", gap: 6 }}>
            <span style={{ color: T.text2, fontWeight: 500 }}>
              {repositoryName || repositoryId}
            </span>
            {architectureData?.structure_summary?.total_modules !== undefined && (
              <>
                <span style={{ color: T.border }}>•</span>
                <span>{architectureData.structure_summary.total_modules} modules analyzed</span>
              </>
            )}
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <button
            onClick={loadData}
            disabled={isLoading || isAnalyzing}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              background: "transparent",
              border: `1px solid ${T.border}`,
              borderRadius: 6,
              color: T.text2,
              fontSize: 12,
              fontWeight: 500,
              padding: "6px 12px",
              cursor: isLoading ? "not-allowed" : "pointer",
              opacity: isLoading ? 0.5 : 1,
              transition: "all 0.15s",
            }}
          >
            <RefreshCw
              style={{
                width: 13,
                height: 13,
                animation: isLoading ? "spin 1s linear infinite" : "none",
              }}
            />
            Refresh
          </button>

          <button
            onClick={handleTriggerAnalysis}
            disabled={isAnalyzing}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              background: T.accent,
              border: "none",
              borderRadius: 6,
              color: "#fff",
              fontSize: 12,
              fontWeight: 500,
              padding: "6px 14px",
              cursor: isAnalyzing ? "not-allowed" : "pointer",
              opacity: isAnalyzing ? 0.7 : 1,
              transition: "all 0.15s",
            }}
          >
            <Sparkles
              style={{
                width: 13,
                height: 13,
                animation: isAnalyzing ? "spin 1s linear infinite" : "none",
              }}
            />
            {isAnalyzing ? "Analyzing..." : "Analyze Architecture"}
          </button>
        </div>
      </div>

      {/* ── Error banner ───────────────────────────────────────────────────── */}
      {error && (
        <div
          style={{
            padding: "10px 14px",
            background: "rgba(240,100,100,0.08)",
            border: `1px solid rgba(240,100,100,0.25)`,
            borderRadius: 8,
            color: T.critical,
            fontSize: 12,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <AlertCircle style={{ width: 14, height: 14, flexShrink: 0 }} />
            <span>{error}</span>
          </div>
          <button
            onClick={() => setError(null)}
            style={{
              background: "transparent",
              border: "none",
              color: T.text3,
              fontSize: 11,
              cursor: "pointer",
              padding: "2px 6px",
              borderRadius: 4,
            }}
          >
            Dismiss
          </button>
        </div>
      )}

      {/* ── Maintainability Score Banner ───────────────────────────────────── */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 3fr", gap: 16 }}>
        {/* MI Score card */}
        <div
          style={{
            background: T.surface,
            border: `1px solid ${T.border}`,
            borderRadius: 8,
            padding: "16px",
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
            <span
              style={{
                fontSize: 10,
                fontWeight: 600,
                color: T.text3,
                letterSpacing: "0.08em",
                textTransform: "uppercase",
                fontFamily: "monospace",
              }}
            >
              Maintainability Index
            </span>
            <span
              style={{
                background: `${miColor}22`,
                color: miColor,
                border: `1px solid ${miColor}44`,
                borderRadius: 4,
                fontSize: 11,
                fontWeight: 700,
                padding: "2px 8px",
              }}
            >
              Grade {miRating}
            </span>
          </div>
          <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
            <span style={{ fontSize: 36, fontWeight: 800, color: T.text, fontVariantNumeric: "tabular-nums" }}>
              {miScore.toFixed(1)}
            </span>
            <span style={{ fontSize: 11, color: T.text3, fontFamily: "monospace" }}>/ 100</span>
          </div>
          <div
            style={{
              width: "100%",
              background: T.surface3,
              borderRadius: 99,
              height: 6,
              marginTop: 10,
              overflow: "hidden",
            }}
          >
            <div
              style={{
                width: `${Math.min(100, Math.max(5, miScore))}%`,
                height: "100%",
                background: miBarColor,
                borderRadius: 99,
                transition: "width 0.5s ease",
              }}
            />
          </div>
          <p style={{ fontSize: 10, color: T.text3, marginTop: 8, lineHeight: 1.5 }}>
            Language-aware composite metric (architecture, complexity, cleanliness)
          </p>
        </div>

        {/* Score breakdown */}
        <div
          style={{
            background: T.surface,
            border: `1px solid ${T.border}`,
            borderRadius: 8,
            padding: "16px",
            display: "flex",
            flexDirection: "column",
            gap: 12,
          }}
        >
          <div>
            <div
              style={{
                fontSize: 10,
                fontWeight: 600,
                color: T.text3,
                letterSpacing: "0.08em",
                textTransform: "uppercase",
                fontFamily: "monospace",
                marginBottom: 12,
              }}
            >
              Score Breakdown
            </div>
          </div>

          {/* Architecture score */}
          {[
            {
              label: "Architecture & Modularity",
              icon: <Network style={{ width: 12, height: 12, color: T.accent }} />,
              score: codeQualityData?.maintainability_breakdown?.architecture_score ?? 100,
              barColor: T.accent,
              sub: `${architectureData?.circular_dependencies?.length ?? 0} package-level cycle loops`,
            },
            {
              label: "Complexity & Nesting",
              icon: <Zap style={{ width: 12, height: 12, color: T.warning }} />,
              score: codeQualityData?.maintainability_breakdown?.complexity_score ?? 100,
              barColor: T.warning,
              sub: `Avg cyclomatic: ${codeQualityData?.complexity_summary?.average_cyclomatic_complexity?.toFixed(1) ?? "1.0"}`,
            },
            {
              label: "Cleanliness & Duplication",
              icon: <ShieldCheck style={{ width: 12, height: 12, color: T.success }} />,
              score: codeQualityData?.maintainability_breakdown?.cleanliness_score ?? 100,
              barColor: T.success,
              sub: `Duplication: ${codeQualityData?.duplication_summary?.duplication_percentage?.toFixed(1) ?? "0.0"}%`,
            },
          ].map(({ label, icon, score, barColor, sub }) => (
            <div key={label}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
                <span style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: T.text2 }}>
                  {icon} {label}
                </span>
                <span style={{ fontSize: 11, fontFamily: "monospace", fontWeight: 600, color: T.text }}>
                  {score} / 100
                </span>
              </div>
              <div style={{ background: T.surface3, borderRadius: 99, height: 4, overflow: "hidden", marginBottom: 2 }}>
                <div
                  style={{
                    width: `${Math.min(100, score)}%`,
                    height: "100%",
                    background: barColor,
                    borderRadius: 99,
                    transition: "width 0.4s ease",
                  }}
                />
              </div>
              <div style={{ fontSize: 10, color: T.text3 }}>{sub}</div>
            </div>
          ))}
        </div>
      </div>

      {/* ── Tab Bar ────────────────────────────────────────────────────────── */}
      <div
        style={{
          display: "flex",
          borderBottom: `1px solid ${T.border}`,
          gap: 0,
        }}
      >
        {tabs.map(({ key, label, icon: Icon, badge }) => {
          const isActive = activeSubTab === key;
          return (
            <button
              key={key}
              onClick={() => setActiveSubTab(key)}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                padding: "8px 14px",
                border: "none",
                borderBottom: isActive ? `2px solid ${T.accent}` : "2px solid transparent",
                background: "transparent",
                color: isActive ? T.accent : T.text2,
                fontSize: 12,
                fontWeight: isActive ? 600 : 400,
                cursor: "pointer",
                transition: "all 0.15s",
                marginBottom: -1,
              }}
            >
              <Icon style={{ width: 13, height: 13 }} />
              {label}
              {typeof badge === "number" && badge > 0 && (
                <span
                  style={{
                    background: key === "modules" ? "rgba(240,100,100,0.15)" : T.surface3,
                    color: key === "modules" ? T.critical : T.text3,
                    border: `1px solid ${key === "modules" ? "rgba(240,100,100,0.3)" : T.border}`,
                    borderRadius: 10,
                    fontSize: 9,
                    fontWeight: 600,
                    padding: "1px 5px",
                    marginLeft: 2,
                  }}
                >
                  {badge}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* ── TAB 1: DIRECTORY TREE (overview) ───────────────────────────────── */}
      {activeSubTab === "overview" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {/* Quick stat row */}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: 12 }}>
            {[
              { label: "Source Files", value: architectureData?.structure_summary?.total_files ?? "—", sub: "Parsed code files" },
              { label: "Directories", value: architectureData?.structure_summary?.total_directories ?? "—", sub: "Folder hierarchy" },
              { label: "AST Modules", value: architectureData?.structure_summary?.total_modules ?? "—", sub: "Arch packages" },
              { label: "Functions", value: architectureData?.structure_summary?.total_functions ?? "—", sub: "Callable symbols" },
              { label: "Classes", value: architectureData?.structure_summary?.total_classes ?? "—", sub: "Declared types" },
            ].map(({ label, value, sub }) => (
              <MetricCard key={label} label={label} value={value} sub={sub} />
            ))}
          </div>

          {/* Dir tree + side cards */}
          <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr", gap: 16 }}>
            {/* Directory Tree */}
            <div
              style={{
                background: T.surface,
                border: `1px solid ${T.border}`,
                borderRadius: 8,
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  padding: "12px 16px",
                  borderBottom: `1px solid ${T.border}`,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                }}
              >
                <div>
                  <div style={{ fontSize: 13, fontWeight: 600, color: T.text }}>Repository Directory Hierarchy</div>
                  <div style={{ fontSize: 11, color: T.text3, marginTop: 2 }}>
                    Hierarchical structure discovered across parsed source files
                  </div>
                </div>
                <span
                  style={{
                    fontSize: 10,
                    color: T.text3,
                    background: T.surface2,
                    border: `1px solid ${T.border}`,
                    borderRadius: 4,
                    padding: "2px 7px",
                  }}
                >
                  Tree-sitter
                </span>
              </div>
              <div
                style={{
                  maxHeight: 380,
                  overflowY: "auto",
                  padding: 12,
                  background: "rgba(11,15,23,0.4)",
                }}
              >
                {architectureData?.structure_summary?.directory_tree ? (
                  <DirectoryTreeItem node={architectureData.structure_summary.directory_tree} depth={0} />
                ) : (
                  <div
                    style={{
                      padding: "32px 0",
                      textAlign: "center",
                      color: T.text3,
                      fontSize: 12,
                    }}
                  >
                    <FolderTree style={{ width: 24, height: 24, margin: "0 auto 8px", opacity: 0.4 }} />
                    No directory tree parsed yet.
                  </div>
                )}
              </div>
            </div>

            {/* Side: entry points + infra */}
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div
                style={{
                  background: T.surface,
                  border: `1px solid ${T.border}`,
                  borderRadius: 8,
                  overflow: "hidden",
                  flex: 1,
                }}
              >
                <div style={{ padding: "12px 16px", borderBottom: `1px solid ${T.border}` }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <span style={{ fontSize: 11, fontWeight: 600, color: T.text3, letterSpacing: "0.07em", textTransform: "uppercase", fontFamily: "monospace" }}>
                      Public Entry Points
                    </span>
                    <span
                      style={{
                        background: "rgba(34,197,139,0.12)",
                        color: T.success,
                        border: `1px solid rgba(34,197,139,0.25)`,
                        borderRadius: 4,
                        fontSize: 10,
                        fontWeight: 600,
                        padding: "1px 6px",
                      }}
                    >
                      Protected
                    </span>
                  </div>
                  <div style={{ fontSize: 10, color: T.text3, marginTop: 3 }}>
                    CLI mains, API routes, web handlers
                  </div>
                </div>
                <div style={{ maxHeight: 160, overflowY: "auto", padding: 10 }}>
                  {architectureData?.structure_summary?.entry_points?.length ? (
                    architectureData.structure_summary.entry_points.map((ep: any, i) => {
                      const epPath = typeof ep === "string" ? ep : ep?.file_path || "";
                      const epReason = typeof ep === "string" ? "" : ep?.reason || "";
                      return (
                        <div
                          key={i}
                          style={{
                            padding: "4px 8px",
                            borderRadius: 4,
                            background: T.surface2,
                            border: `1px solid ${T.border}`,
                            fontSize: 11,
                            fontFamily: "monospace",
                            color: T.text2,
                            marginBottom: 4,
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                          title={epReason ? `${epPath} (${epReason})` : epPath}
                        >
                          {epPath}
                        </div>
                      );
                    })
                  ) : (
                    <div style={{ fontSize: 11, color: T.text3, padding: "8px 0" }}>
                      Standard library / internal package.
                    </div>
                  )}
                </div>
              </div>

              <div
                style={{
                  background: T.surface,
                  border: `1px solid ${T.border}`,
                  borderRadius: 8,
                  padding: "12px 16px",
                }}
              >
                <div style={{ fontSize: 11, fontWeight: 600, color: T.text3, letterSpacing: "0.07em", textTransform: "uppercase", fontFamily: "monospace", marginBottom: 12 }}>
                  Infrastructure & Tests
                </div>
                {[
                  { label: "Test Files Discovered", value: architectureData?.structure_summary?.test_files?.length ?? 0 },
                  { label: "Config Manifests", value: architectureData?.structure_summary?.config_files?.length ?? 0 },
                ].map(({ label, value }) => (
                  <div
                    key={label}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      fontSize: 12,
                      color: T.text2,
                      marginBottom: 8,
                    }}
                  >
                    <span>{label}:</span>
                    <span style={{ fontFamily: "monospace", fontWeight: 600, color: T.text }}>{value}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ── TAB 2: DEPENDENCY GRAPH (modules) ──────────────────────────────── */}
      {activeSubTab === "modules" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {/* Circular deps alert / success */}
          {architectureData?.circular_dependencies && architectureData.circular_dependencies.length > 0 ? (
            <div
              style={{
                padding: "12px 16px",
                background: "rgba(240,100,100,0.08)",
                border: `1px solid rgba(240,100,100,0.25)`,
                borderRadius: 8,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8, color: T.critical, fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                <ShieldAlert style={{ width: 14, height: 14, flexShrink: 0 }} />
                {architectureData.circular_dependencies.length} Package-Level Circular Dependency Loop(s) Detected
              </div>
              <p style={{ fontSize: 11, color: T.text3, marginBottom: 10 }}>
                Package-level cycles measure cross-directory architectural coupling, distinct from direct file-level import cycles in the Dependency Graph.
              </p>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                {architectureData.circular_dependencies.map((cycle, idx) => (
                  <div
                    key={idx}
                    style={{
                      padding: "8px 10px",
                      background: T.surface,
                      border: `1px solid rgba(240,100,100,0.2)`,
                      borderRadius: 6,
                      fontSize: 11,
                      fontFamily: "monospace",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 8,
                    }}
                  >
                    <div style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      <span style={{ color: T.critical, fontWeight: 600 }}>Cycle #{idx + 1}: </span>
                      <span style={{ color: T.text2 }}>{cycle.modules.join(" → ")}</span>
                    </div>
                    <span
                      style={{
                        background: cycle.is_direct ? "rgba(240,100,100,0.15)" : "rgba(245,185,66,0.15)",
                        color: cycle.is_direct ? T.critical : T.warning,
                        border: `1px solid ${cycle.is_direct ? "rgba(240,100,100,0.3)" : "rgba(245,185,66,0.3)"}`,
                        borderRadius: 4,
                        fontSize: 9,
                        fontWeight: 600,
                        padding: "2px 5px",
                        flexShrink: 0,
                        textTransform: "uppercase",
                      }}
                    >
                      {cycle.is_direct ? "Direct" : `Depth ${cycle.cycle_length ?? cycle.modules?.length ?? 2}`}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div
              style={{
                padding: "10px 14px",
                background: "rgba(34,197,139,0.08)",
                border: `1px solid rgba(34,197,139,0.2)`,
                borderRadius: 8,
                display: "flex",
                alignItems: "center",
                gap: 8,
                color: T.success,
                fontSize: 12,
              }}
            >
              <CheckCircle2 style={{ width: 14, height: 14, flexShrink: 0 }} />
              Zero circular module dependencies detected. Module graph forms a strict Directed Acyclic Graph (DAG).
            </div>
          )}

          {/* ReactFlow Graph */}
          <div
            style={{
              background: T.surface,
              border: `1px solid ${T.border}`,
              borderRadius: 8,
              overflow: "hidden",
            }}
          >
            {/* Panel header */}
            <div
              style={{
                padding: "12px 16px",
                borderBottom: `1px solid ${T.border}`,
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
              }}
            >
              <div>
                <div style={{ fontSize: 13, fontWeight: 600, color: T.text }}>Interactive Module Coupling Graph</div>
                <div style={{ fontSize: 11, color: T.text3, marginTop: 2 }}>
                  Module dependency topology with Afferent (Ca), Efferent (Ce), and Instability (I) metrics
                </div>
              </div>
              {/* Legend */}
              <div style={{ display: "flex", alignItems: "center", gap: 12, fontSize: 11, color: T.text3 }}>
                <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <span
                    style={{
                      display: "inline-block",
                      width: 20,
                      height: 2,
                      background: T.border,
                      borderRadius: 1,
                    }}
                  />
                  Import
                </span>
                <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <span
                    style={{
                      display: "inline-block",
                      width: 20,
                      height: 2,
                      background: T.critical,
                      borderRadius: 1,
                    }}
                  />
                  Circular
                </span>
              </div>
            </div>

            {/* Graph canvas */}
            <div style={{ height: 460, width: "100%", background: T.bg, position: "relative" }}>
              {flowNodes.length > 0 ? (
                <ReactFlowProvider>
                  <ReactFlow
                    nodes={flowNodes}
                    edges={flowEdges}
                    nodeTypes={nodeTypes}
                    fitView
                    fitViewOptions={{ padding: 0.25 }}
                    minZoom={0.2}
                    maxZoom={2}
                  >
                    <Background color={T.border} gap={24} size={1} style={{ opacity: 0.3 }} />
                    <Controls
                      style={{
                        background: T.surface,
                        border: `1px solid ${T.border}`,
                        borderRadius: 8,
                        boxShadow: "0 2px 8px rgba(0,0,0,0.3)",
                      }}
                    />
                    <MiniMap
                      style={{
                        background: T.surface,
                        border: `1px solid ${T.border}`,
                        borderRadius: 8,
                      }}
                      nodeColor={(n: any) => (n.data?.isCircular ? T.critical : T.accent)}
                      maskColor="rgba(11,15,23,0.6)"
                    />
                  </ReactFlow>
                </ReactFlowProvider>
              ) : (
                <div
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    alignItems: "center",
                    justifyContent: "center",
                    height: "100%",
                    gap: 10,
                    color: T.text3,
                  }}
                >
                  <Network style={{ width: 32, height: 32, opacity: 0.3 }} />
                  <div style={{ fontSize: 13, fontWeight: 500 }}>No dependency data available</div>
                  <div style={{ fontSize: 11 }}>Run an architecture analysis to build the module graph</div>
                </div>
              )}
            </div>
          </div>

          {/* Module Coupling Table */}
          <div
            style={{
              background: T.surface,
              border: `1px solid ${T.border}`,
              borderRadius: 8,
              overflow: "hidden",
            }}
          >
            <div style={{ padding: "12px 16px", borderBottom: `1px solid ${T.border}` }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: T.text }}>Module Instability & Coupling Ledger</div>
              <div style={{ fontSize: 11, color: T.text3, marginTop: 2 }}>
                Robert C. Martin metrics: Instability I = Ce / (Ca + Ce)
              </div>
            </div>
            <div style={{ overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12, fontFamily: "monospace" }}>
                <thead>
                  <tr style={{ borderBottom: `1px solid ${T.border}` }}>
                    {["Module Name", "Afferent (Ca)", "Efferent (Ce)", "Instability (I)", "Status"].map((h) => (
                      <th
                        key={h}
                        style={{
                          padding: "8px 14px",
                          textAlign: "left",
                          fontSize: 10,
                          fontWeight: 600,
                          color: T.text3,
                          letterSpacing: "0.07em",
                          textTransform: "uppercase",
                        }}
                      >
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {couplingList.length === 0 ? (
                    <tr>
                      <td colSpan={5} style={{ padding: 24, textAlign: "center", color: T.text3, fontSize: 12 }}>
                        No module coupling metrics calculated yet.
                      </td>
                    </tr>
                  ) : (
                    couplingList.map((mod) => {
                      const statusColors: Record<string, { bg: string; color: string; border: string }> = {
                        stable: { bg: "rgba(34,197,139,0.1)", color: T.success, border: "rgba(34,197,139,0.25)" },
                        unstable: { bg: "rgba(245,185,66,0.1)", color: T.warning, border: "rgba(245,185,66,0.25)" },
                      };
                      const sc = statusColors[mod.status] ?? { bg: T.surface2, color: T.text3, border: T.border };
                      return (
                        <tr
                          key={mod.module}
                          style={{ borderBottom: `1px solid ${T.border}` }}
                          onMouseEnter={(e) => {
                            (e.currentTarget as HTMLTableRowElement).style.background = T.surface2;
                          }}
                          onMouseLeave={(e) => {
                            (e.currentTarget as HTMLTableRowElement).style.background = "transparent";
                          }}
                        >
                          <td style={{ padding: "8px 14px", fontWeight: 600, color: T.text }}>{mod.module}</td>
                          <td style={{ padding: "8px 14px", color: T.text2 }}>{mod.afferent_coupling}</td>
                          <td style={{ padding: "8px 14px", color: T.text2 }}>{mod.efferent_coupling}</td>
                          <td style={{ padding: "8px 14px", fontWeight: 600, color: T.text }}>
                            {typeof mod.instability === "number" ? mod.instability.toFixed(2) : "0.00"}
                          </td>
                          <td style={{ padding: "8px 14px" }}>
                            <span
                              style={{
                                background: sc.bg,
                                color: sc.color,
                                border: `1px solid ${sc.border}`,
                                borderRadius: 4,
                                fontSize: 10,
                                fontWeight: 600,
                                padding: "2px 6px",
                                textTransform: "uppercase",
                                letterSpacing: "0.05em",
                              }}
                            >
                              {mod.status}
                            </span>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ── TAB 3: ISSUES (smells) ─────────────────────────────────────────── */}
      {activeSubTab === "smells" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {/* Filter bar */}
          <div
            style={{
              display: "flex",
              gap: 10,
              alignItems: "center",
              flexWrap: "wrap",
              justifyContent: "space-between",
            }}
          >
            <div style={{ position: "relative", flex: "1 1 240px", maxWidth: 300 }}>
              <Search
                style={{
                  position: "absolute",
                  left: 10,
                  top: "50%",
                  transform: "translateY(-50%)",
                  width: 13,
                  height: 13,
                  color: T.text3,
                }}
              />
              <input
                type="text"
                value={smellSearchQuery}
                onChange={(e) => setSmellSearchQuery(e.target.value)}
                placeholder="Search file, symbol, or issue..."
                style={{
                  width: "100%",
                  paddingLeft: 32,
                  paddingRight: 12,
                  paddingTop: 7,
                  paddingBottom: 7,
                  fontSize: 12,
                  background: T.surface,
                  border: `1px solid ${T.border}`,
                  borderRadius: 6,
                  color: T.text,
                  outline: "none",
                  boxSizing: "border-box",
                }}
              />
            </div>

            <div style={{ display: "flex", gap: 8 }}>
              {[
                {
                  value: smellSeverityFilter,
                  onChange: (v: string) => setSmellSeverityFilter(v),
                  options: [
                    { value: "all", label: "All Severities" },
                    { value: "critical", label: "Critical" },
                    { value: "warning", label: "Warning" },
                    { value: "info", label: "Info" },
                  ],
                },
                {
                  value: smellTypeFilter,
                  onChange: (v: string) => setSmellTypeFilter(v),
                  options: [
                    { value: "all", label: "All Smell Types" },
                    ...uniqueSmellTypes.map((t) => ({ value: t, label: t.replace(/_/g, " ") })),
                  ],
                },
              ].map((sel, i) => (
                <select
                  key={i}
                  value={sel.value}
                  onChange={(e) => sel.onChange(e.target.value)}
                  style={{
                    fontSize: 12,
                    background: T.surface,
                    border: `1px solid ${T.border}`,
                    borderRadius: 6,
                    color: T.text2,
                    padding: "6px 10px",
                    outline: "none",
                    maxWidth: 200,
                  }}
                >
                  {sel.options.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              ))}
            </div>
          </div>

          {/* Issue list */}
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {filteredSmells.length === 0 ? (
              <div
                style={{
                  padding: "48px 24px",
                  textAlign: "center",
                  border: `1px dashed ${T.border}`,
                  borderRadius: 8,
                  color: T.text3,
                  fontSize: 13,
                  background: T.surface,
                }}
              >
                <ShieldCheck style={{ width: 28, height: 28, margin: "0 auto 10px", opacity: 0.3 }} />
                {rawSmells.length === 0
                  ? "Clean codebase! Zero code smells detected across analyzed source files."
                  : "No code smells match the selected filter criteria."}
              </div>
            ) : (
              filteredSmells.map((smell, idx) => {
                const smellKey = `${smell.file_path}-${smell.start_line}-${idx}`;
                const isExpanded = expandedSmellId === smellKey;

                return (
                  <div
                    key={smellKey}
                    style={{
                      background: T.surface,
                      border: `1px solid ${isExpanded ? "rgba(57,139,255,0.35)" : T.border}`,
                      borderRadius: 8,
                      overflow: "hidden",
                      transition: "border-color 0.15s",
                    }}
                  >
                    <div
                      style={{
                        padding: "10px 14px",
                        display: "flex",
                        alignItems: "flex-start",
                        justifyContent: "space-between",
                        gap: 12,
                        cursor: "pointer",
                      }}
                      onClick={() => setExpandedSmellId(isExpanded ? null : smellKey)}
                    >
                      <div style={{ display: "flex", alignItems: "flex-start", gap: 10, flex: 1, minWidth: 0 }}>
                        {/* Severity icon */}
                        <div style={{ marginTop: 1, flexShrink: 0 }}>
                          {smell.severity === "critical" ? (
                            <ShieldAlert style={{ width: 14, height: 14, color: T.critical }} />
                          ) : smell.severity === "warning" ? (
                            <AlertTriangle style={{ width: 14, height: 14, color: T.warning }} />
                          ) : (
                            <Activity style={{ width: 14, height: 14, color: T.accent }} />
                          )}
                        </div>

                        <div style={{ flex: 1, minWidth: 0 }}>
                          {/* Title row */}
                          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 4 }}>
                            <span style={{ fontFamily: "monospace", fontSize: 12, fontWeight: 600, color: T.text }}>
                              {smell.symbol_name || "File Level"}
                            </span>
                            <SeverityBadge severity={smell.severity} />
                            <span
                              style={{
                                background: T.surface2,
                                color: T.text3,
                                border: `1px solid ${T.border}`,
                                borderRadius: 4,
                                fontSize: 10,
                                fontFamily: "monospace",
                                padding: "2px 6px",
                                textTransform: "uppercase",
                                letterSpacing: "0.05em",
                              }}
                            >
                              {smell.smell_type.replace(/_/g, " ")}
                            </span>
                          </div>

                          <p style={{ fontSize: 12, color: T.text2, marginBottom: 4, lineHeight: 1.4 }}>
                            {smell.message}
                          </p>

                          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 11, fontFamily: "monospace", color: T.text3 }}>
                            <span>{smell.file_path}</span>
                            {smell.start_line && (
                              <span style={{ color: "rgba(57,139,255,0.7)" }}>
                                lines {smell.start_line}{smell.end_line ? `-${smell.end_line}` : ""}
                              </span>
                            )}
                          </div>
                        </div>
                      </div>

                      <div style={{ flexShrink: 0, color: T.text3, marginTop: 2 }}>
                        {isExpanded ? (
                          <ChevronDown style={{ width: 14, height: 14 }} />
                        ) : (
                          <ChevronRight style={{ width: 14, height: 14 }} />
                        )}
                      </div>
                    </div>

                    {isExpanded && smell.evidence && (
                      <div
                        style={{
                          padding: "12px 14px",
                          borderTop: `1px solid ${T.border}`,
                          background: "rgba(11,15,23,0.4)",
                        }}
                      >
                        <div
                          style={{
                            fontSize: 10,
                            fontWeight: 600,
                            color: T.text3,
                            letterSpacing: "0.07em",
                            textTransform: "uppercase",
                            fontFamily: "monospace",
                            marginBottom: 8,
                          }}
                        >
                          Evidence & Metrics
                        </div>
                        <pre
                          style={{
                            padding: "10px 12px",
                            borderRadius: 6,
                            background: T.surface,
                            border: `1px solid ${T.border}`,
                            fontSize: 11,
                            fontFamily: "monospace",
                            overflowX: "auto",
                            color: T.text,
                            margin: 0,
                          }}
                        >
                          {JSON.stringify(smell.evidence, null, 2)}
                        </pre>
                        {smell.smell_type === "dead_code_candidate" && (
                          <p style={{ fontSize: 10, color: T.text3, marginTop: 8, fontStyle: "italic" }}>
                            Note: Dead code findings are suggestions. ChangeRadar verified public API exports, framework
                            routes, and main entry points before highlighting this candidate.
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {/* ── TAB 4: MODULE QUALITY (complexity) ─────────────────────────────── */}
      {activeSubTab === "complexity" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {/* Complexity metric cards */}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 12 }}>
            {[
              {
                label: "Avg Cyclomatic Complexity",
                value: codeQualityData?.complexity_summary?.average_cyclomatic_complexity?.toFixed(1) ?? "—",
                sub: "Target: < 5.0",
                color: (() => {
                  const v = codeQualityData?.complexity_summary?.average_cyclomatic_complexity ?? 0;
                  return v > 10 ? T.critical : v > 5 ? T.warning : T.success;
                })(),
              },
              {
                label: "High Complexity Functions",
                value: codeQualityData?.complexity_summary?.high_complexity_count ?? "—",
                sub: "Cyclomatic > 10",
                color: (codeQualityData?.complexity_summary?.high_complexity_count ?? 0) > 0 ? T.warning : T.success,
              },
              {
                label: "Avg Control Nesting Depth",
                value: codeQualityData?.complexity_summary?.average_nesting_depth?.toFixed(1) ?? "—",
                sub: "Target: < 3 levels",
                color: (() => {
                  const v = codeQualityData?.complexity_summary?.average_nesting_depth ?? 0;
                  return v > 4 ? T.critical : v > 3 ? T.warning : T.success;
                })(),
              },
              {
                label: "Duplicated Code Ratio",
                value: `${codeQualityData?.duplication_summary?.duplication_percentage?.toFixed(1) ?? "0.0"}%`,
                sub: `${codeQualityData?.duplication_summary?.duplicated_lines_count ?? 0} duplicate lines`,
                color: (() => {
                  const v = codeQualityData?.duplication_summary?.duplication_percentage ?? 0;
                  return v > 20 ? T.critical : v > 10 ? T.warning : T.success;
                })(),
              },
            ].map(({ label, value, sub, color }) => (
              <MetricCard key={label} label={label} value={value} sub={sub} color={color} />
            ))}
          </div>

          {/* Clone pairs table */}
          <div
            style={{
              background: T.surface,
              border: `1px solid ${T.border}`,
              borderRadius: 8,
              overflow: "hidden",
            }}
          >
            <div
              style={{
                padding: "12px 16px",
                borderBottom: `1px solid ${T.border}`,
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
              }}
            >
              <div>
                <div style={{ fontSize: 13, fontWeight: 600, color: T.text }}>
                  Duplicated Code Clones (Type 1 & Type 2)
                </div>
                <div style={{ fontSize: 11, color: T.text3, marginTop: 2 }}>
                  Deterministic token-normalized clone pairs (ignoring comments, trivia, and boilerplate)
                </div>
              </div>
              <span
                style={{
                  background: T.surface2,
                  color: T.text3,
                  border: `1px solid ${T.border}`,
                  borderRadius: 4,
                  fontSize: 10,
                  fontWeight: 600,
                  padding: "2px 8px",
                }}
              >
                {codeQualityData?.duplication_summary?.clone_pairs_count ?? 0} Clone Pairs
              </span>
            </div>

            <div style={{ padding: 16 }}>
              {codeQualityData?.duplication_summary?.clones && codeQualityData.duplication_summary.clones.length > 0 ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {codeQualityData.duplication_summary.clones.map((clone, idx) => (
                    <div
                      key={idx}
                      style={{
                        padding: "10px 12px",
                        border: `1px solid ${T.border}`,
                        borderRadius: 6,
                        background: "rgba(11,15,23,0.3)",
                        fontFamily: "monospace",
                        fontSize: 11,
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 12,
                        flexWrap: "wrap",
                      }}
                    >
                      <div style={{ display: "flex", flexDirection: "column", gap: 4, flex: 1, minWidth: 0 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 6, color: T.text, fontWeight: 600 }}>
                          <FileCode style={{ width: 12, height: 12, color: T.accent, flexShrink: 0 }} />
                          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {clone.file_1}
                          </span>
                          <span style={{ color: "rgba(57,139,255,0.7)", fontWeight: 400, flexShrink: 0 }}>
                            (lines {clone.start_line_1}-{clone.end_line_1})
                          </span>
                        </div>
                        <div style={{ display: "flex", alignItems: "center", gap: 6, color: T.text2 }}>
                          <Copy style={{ width: 11, height: 11, flexShrink: 0 }} />
                          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            matches {clone.file_2}
                          </span>
                          <span style={{ color: "rgba(57,139,255,0.7)", flexShrink: 0 }}>
                            (lines {clone.start_line_2}-{clone.end_line_2})
                          </span>
                        </div>
                      </div>

                      <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
                        <span
                          style={{
                            background: T.surface2,
                            color: T.text2,
                            border: `1px solid ${T.border}`,
                            borderRadius: 4,
                            fontSize: 10,
                            fontWeight: 600,
                            padding: "2px 7px",
                          }}
                        >
                          {clone.lines_count} Lines
                        </span>
                        {clone.tokens_count && (
                          <span
                            style={{
                              background: "transparent",
                              color: T.text3,
                              border: `1px solid ${T.border}`,
                              borderRadius: 4,
                              fontSize: 10,
                              padding: "2px 7px",
                            }}
                          >
                            {clone.tokens_count} Tokens
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div
                  style={{
                    padding: "32px 0",
                    textAlign: "center",
                    color: T.text3,
                    fontSize: 12,
                  }}
                >
                  <Copy style={{ width: 24, height: 24, margin: "0 auto 8px", opacity: 0.3 }} />
                  No significant duplicated code blocks detected across analyzed files.
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
