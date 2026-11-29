"use client";

import { useState, useMemo, useCallback, useEffect, useRef } from "react";
import "@xyflow/react/dist/style.css";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  Handle,
  Position,
  MarkerType,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import {
  Maximize2,
  Minimize2,
  Search,
  Layers,
  Zap,
  Box,
  FileCode,
  Folder,
  Package,
  Code2,
  GitBranch,
  X,
  Filter,
  RotateCcw,
  CheckCircle2,
  AlertTriangle,
  ShieldAlert,
  Copy,
  Check,
  ExternalLink,
  ChevronRight,
  Info,
  SlidersHorizontal,
  HelpCircle,
  Activity,
  CheckCircle,
  Network,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  GraphNode,
  GraphEdge,
  GraphSummaryMetrics,
  GraphFiltersMeta,
  RiskLevel,
} from "@/types/api";

export interface DependencyGraphProps {
  nodes?: GraphNode[];
  edges?: GraphEdge[];
  changedFiles?: string[];
  summary?: GraphSummaryMetrics;
  filtersMeta?: GraphFiltersMeta;
  graphHealth?: {
    node_count?: number;
    edge_count?: number;
    self_edge_count?: number;
    duplicate_edge_count?: number;
    unresolved_imports?: number;
    circular_dependency_count?: number;
    orphan_candidates?: number;
    invalid_paths?: number;
    warnings?: string[];
  };
  isLoading?: boolean;
  error?: string | null;
  onSelectNode?: (node: GraphNode | null) => void;
}

// ---------------------------------------------------------------------------
// Design Tokens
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
// Edge Relationship Configuration
// ---------------------------------------------------------------------------
const EDGE_TYPE_CONFIG: Record<
  string,
  { color: string; label: string; description: string; dashArray?: string }
> = {
  CALLS: {
    color: "#22C58B",
    label: "CALLS",
    description: "Function / method call relationship",
    dashArray: "5 3",
  },
  IMPORTS: {
    color: "#6480A4",
    label: "IMPORTS",
    description: "Source code module import",
    dashArray: "5 3",
  },
  SOURCE_IMPORT: {
    color: "#6480A4",
    label: "IMPORTS",
    description: "AST source import",
    dashArray: "5 3",
  },
  DYNAMIC_IMPORT: {
    color: "#60A5FA",
    label: "DYN IMPORT",
    description: "Dynamic runtime import",
    dashArray: "6 3",
  },
  DEPENDS_ON: {
    color: "#398BFF",
    label: "DEPENDS_ON",
    description: "Structural dependency",
    dashArray: "5 3",
  },
  INHERITS: {
    color: "#C084FC",
    label: "INHERITS",
    description: "Class / type inheritance",
  },
  TEST_REFERENCE: {
    color: "#38BDF8",
    label: "TEST REF",
    description: "Test verification relationship",
    dashArray: "5 3",
  },
  TEST_CALL: {
    color: "#38BDF8",
    label: "TEST CALL",
    description: "Direct test suite call",
    dashArray: "5 3",
  },
  PACKAGE_DEPENDENCY: {
    color: "#F5B942",
    label: "PACKAGE DEP",
    description: "Manifest package dependency",
    dashArray: "4 2",
  },
  EXPORTS: {
    color: "#A78BFA",
    label: "EXPORTS",
    description: "Export declaration",
  },
};

const DEFAULT_EDGE_COLOR = "#6480A4";

function getEdgeConfig(edgeType?: string, relationship?: string) {
  const key = (relationship || edgeType || "CALLS").toUpperCase();
  return (
    EDGE_TYPE_CONFIG[key] || {
      color: DEFAULT_EDGE_COLOR,
      label: key,
      description: key,
      dashArray: "5 3",
    }
  );
}

// ---------------------------------------------------------------------------
// Deterministic Module Color Generator
// ---------------------------------------------------------------------------
function getModuleColor(mod: string): string {
  const m = mod.toLowerCase();
  if (m.includes("test")) return "#38BDF8"; // sky blue
  if (m.includes("service") || m.includes("api") || m.includes("endpoint") || m.includes("route")) return "#818CF8"; // indigo
  if (m.includes("model") || m.includes("schema") || m.includes("db") || m.includes("database")) return "#A78BFA"; // purple
  if (m.includes("front") || m.includes("ui") || m.includes("component") || m.includes("feature")) return "#34D399"; // emerald
  if (m.includes("core") || m.includes("config") || m.includes("util")) return "#FBBF24"; // amber
  if (m.includes("cli") || m.includes("runner") || m.includes("action")) return "#FB923C"; // orange
  if (m.includes("security") || m.includes("auth")) return "#F43F5E"; // rose
  const palette = ["#398BFF", "#22C58B", "#F5B942", "#A855F7", "#14B8A6", "#EC4899", "#6366F1", "#06B6D4"];
  let hash = 0;
  for (let i = 0; i < mod.length; i++) hash = (hash << 5) - hash + mod.charCodeAt(i);
  return palette[Math.abs(hash) % palette.length];
}

// ---------------------------------------------------------------------------
// Custom Interactive Node Component — Compact Design
// ---------------------------------------------------------------------------
function CustomGraphNode({ data }: NodeProps) {
  const {
    label,
    name,
    kind,
    symbol_type,
    path,
    language,
    role,
    impact_status,
    change_type,
    risk_level,
    distance,
    start_line,
    end_line,
    lines,
    confidence,
    is_test,
    isHighlighted,
    isDimmed,
    isSelected,
    isArchitectureOverview,
    moduleName,
    moduleColor,
  } = data as {
    label: string;
    name?: string;
    kind: string;
    symbol_type?: string;
    path?: string;
    language?: string;
    role?: string;
    impact_status?: string;
    change_type?: string;
    risk_level?: string;
    distance?: number;
    start_line?: number;
    end_line?: number;
    lines?: string;
    confidence?: string;
    is_test?: boolean;
    isHighlighted?: boolean;
    isDimmed?: boolean;
    isSelected?: boolean;
    isArchitectureOverview?: boolean;
    moduleName?: string;
    moduleColor?: string;
  };

  const effectiveRole =
    impact_status ||
    role ||
    (distance === 0
      ? "modified"
      : distance === 1
      ? "directly_affected"
      : "indirectly_affected");
  const effectiveChange =
    change_type || (effectiveRole === "modified" ? "modified" : "unchanged");

  const isServiceOrApi = () => {
    const k = (symbol_type || kind || "").toLowerCase();
    const p = (path || "").toLowerCase();
    return (
      k.includes("service") ||
      k.includes("api") ||
      k.includes("route") ||
      k.includes("handler") ||
      p.includes("api/") ||
      p.includes("routes/")
    );
  };

  const getNodeStyle = () => {
    // Critical / modified nodes: red border #F06464/50
    if (effectiveRole === "modified" || risk_level === "critical" || effectiveChange === "deleted") {
      return {
        background: "rgba(240, 100, 100, 0.12)",
        border: "1px solid rgba(240, 100, 100, 0.5)",
        boxShadow: "inset 3px 0 0 0 #F06464, 0 0 8px rgba(240, 100, 100, 0.15)",
      };
    }

    // Added symbols
    if (effectiveChange === "added") {
      return {
        background: "rgba(34, 197, 139, 0.12)",
        border: "1px solid rgba(34, 197, 139, 0.5)",
        boxShadow: "inset 3px 0 0 0 #22C58B, 0 0 8px rgba(34, 197, 139, 0.15)",
      };
    }

    // Changed / impact nodes: amber border #F5B942/50
    if (effectiveRole === "directly_affected" || distance === 1 || risk_level === "high") {
      return {
        background: "rgba(245, 185, 66, 0.1)",
        border: "1px solid rgba(245, 185, 66, 0.5)",
        boxShadow: "inset 3px 0 0 0 #F5B942, 0 0 8px rgba(245, 185, 66, 0.15)",
      };
    }

    // Transitive impact
    if (
      effectiveRole === "indirectly_affected" ||
      (typeof distance === "number" && distance > 1)
    ) {
      return {
        background: "rgba(245, 185, 66, 0.05)",
        border: "1px solid rgba(245, 185, 66, 0.3)",
        boxShadow: "inset 2px 0 0 0 rgba(245, 185, 66, 0.6)",
      };
    }

    // Test nodes
    if (effectiveRole === "test" || is_test) {
      return {
        background: "rgba(56, 189, 248, 0.08)",
        border: "1px solid rgba(56, 189, 248, 0.35)",
        boxShadow: "inset 2.5px 0 0 0 #38BDF8",
      };
    }

    // Service / API nodes: slightly blue-tinted (#0D1A2E background, #398BFF/30 border)
    if (isServiceOrApi()) {
      return {
        background: "#0D1A2E",
        border: "1px solid rgba(57, 139, 255, 0.35)",
        boxShadow: "inset 2.5px 0 0 0 #398BFF",
      };
    }

    // Module / standard nodes with module visual distinction
    const accentCol = moduleColor || T.accent;
    return {
      background: T.surface,
      border: `1px solid ${accentCol}40`,
      boxShadow: `inset 2.5px 0 0 0 ${accentCol}`,
    };
  };

  const getRoleBadge = () => {
    if (effectiveChange === "added") {
      return (
        <span
          style={{
            fontSize: 9,
            fontFamily: "monospace",
            fontWeight: 700,
            padding: "1px 4px",
            borderRadius: 3,
            background: "rgba(34, 197, 139, 0.15)",
            color: T.success,
            border: "1px solid rgba(34, 197, 139, 0.3)",
          }}
        >
          + ADDED
        </span>
      );
    }
    if (effectiveChange === "deleted") {
      return (
        <span
          style={{
            fontSize: 9,
            fontFamily: "monospace",
            fontWeight: 700,
            padding: "1px 4px",
            borderRadius: 3,
            background: "rgba(240, 100, 100, 0.15)",
            color: T.critical,
            border: "1px solid rgba(240, 100, 100, 0.3)",
          }}
        >
          - DELETED
        </span>
      );
    }
    if (effectiveRole === "modified") {
      return (
        <span
          style={{
            fontSize: 9,
            fontFamily: "monospace",
            fontWeight: 700,
            padding: "1px 4px",
            borderRadius: 3,
            background: "rgba(240, 100, 100, 0.15)",
            color: T.critical,
            border: "1px solid rgba(240, 100, 100, 0.3)",
          }}
        >
          MODIFIED
        </span>
      );
    }
    if (effectiveRole === "directly_affected" || distance === 1) {
      return (
        <span
          style={{
            fontSize: 9,
            fontFamily: "monospace",
            fontWeight: 600,
            padding: "1px 4px",
            borderRadius: 3,
            background: "rgba(245, 185, 66, 0.15)",
            color: T.warning,
            border: "1px solid rgba(245, 185, 66, 0.3)",
          }}
        >
          DIRECT
        </span>
      );
    }
    if (
      effectiveRole === "indirectly_affected" ||
      (typeof distance === "number" && distance > 1)
    ) {
      return (
        <span
          style={{
            fontSize: 9,
            fontFamily: "monospace",
            padding: "1px 4px",
            borderRadius: 3,
            background: "rgba(245, 185, 66, 0.08)",
            color: T.warning,
            border: "1px solid rgba(245, 185, 66, 0.2)",
          }}
        >
          {distance}H
        </span>
      );
    }
    if (effectiveRole === "test" || is_test) {
      return (
        <span
          style={{
            fontSize: 9,
            fontFamily: "monospace",
            padding: "1px 4px",
            borderRadius: 3,
            background: "rgba(56, 189, 248, 0.15)",
            color: "#38BDF8",
            border: "1px solid rgba(56, 189, 248, 0.3)",
          }}
        >
          TEST
        </span>
      );
    }
    if (isArchitectureOverview && moduleName) {
      const col = moduleColor || T.accent;
      return (
        <span
          style={{
            fontSize: 9,
            fontFamily: "monospace",
            fontWeight: 600,
            padding: "1px 5px",
            borderRadius: 3,
            background: `${col}1F`,
            color: col,
            border: `1px solid ${col}40`,
            textTransform: "uppercase",
          }}
        >
          {moduleName.slice(0, 9)}
        </span>
      );
    }
    return (
      <span
        style={{
          fontSize: 9,
          fontFamily: "monospace",
          padding: "1px 4px",
          borderRadius: 3,
          background: T.surface2,
          color: T.text3,
          border: `1px solid ${T.border}`,
        }}
      >
        CTX
      </span>
    );
  };

  const KindIcon = () => {
    const k = (symbol_type || kind || "").toLowerCase();
    if (is_test || k.includes("test"))
      return <CheckCircle2 className="size-3 text-sky-400 shrink-0" />;
    if (k.includes("class") || k.includes("struct") || k.includes("interface"))
      return <Code2 className="size-3 text-purple-400 shrink-0" />;
    if (k.includes("func") || k.includes("method"))
      return <GitBranch className="size-3 text-emerald-400 shrink-0" />;
    if (k.includes("module") || k.includes("package"))
      return <Box className="size-3 text-amber-400 shrink-0" />;
    return <FileCode className="size-3 text-blue-400 shrink-0" />;
  };

  const displayLabel = name || label;
  const lineInfo =
    lines || (start_line ? `L${start_line}${end_line ? `-${end_line}` : ""}` : "");

  const handleStyle = {
    background: T.accent,
    width: 6,
    height: 6,
    border: `1px solid ${T.bg}`,
  };

  return (
    <div
      style={{
        width: 185,
        padding: "8px 10px",
        borderRadius: "8px",
        cursor: "pointer",
        position: "relative",
        opacity: isDimmed ? 0.25 : 1,
        transform: isSelected
          ? "scale(1.04)"
          : isHighlighted
          ? "scale(1.02)"
          : "scale(1)",
        outline: isSelected
          ? `2px solid ${T.accent}`
          : isHighlighted
          ? `1px solid ${T.accent}`
          : "none",
        transition: "all 0.15s ease",
        ...getNodeStyle(),
      }}
    >
      {/* Handles */}
      <Handle type="target" position={Position.Left} id="target-left" style={handleStyle} />
      <Handle type="target" position={Position.Top} id="target-top" style={handleStyle} />
      <Handle type="target" position={Position.Right} id="target-right" style={handleStyle} />
      <Handle type="target" position={Position.Bottom} id="target-bottom" style={handleStyle} />

      {/* Header: Icon + Name */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 4, marginBottom: 3 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 5, minWidth: 0 }}>
          <KindIcon />
          <span
            style={{
              fontSize: 12,
              fontWeight: 600,
              color: T.text,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
              maxWidth: 118,
            }}
            title={displayLabel}
          >
            {displayLabel}
          </span>
        </div>
        <div>{getRoleBadge()}</div>
      </div>

      {/* Path / Line info */}
      {path && (
        <div
          style={{
            fontSize: 10,
            fontFamily: "monospace",
            color: T.text2,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 4,
            marginTop: 2,
          }}
          title={path}
        >
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1 }}>
            {path.split("/").pop() || path}
          </span>
          {lineInfo && (
            <span style={{ color: "rgba(57,139,255,0.8)", flexShrink: 0, fontSize: 9 }}>
              {lineInfo}
            </span>
          )}
        </div>
      )}

      {/* Source Handles */}
      <Handle type="source" position={Position.Right} id="source-right" style={handleStyle} />
      <Handle type="source" position={Position.Bottom} id="source-bottom" style={handleStyle} />
      <Handle type="source" position={Position.Left} id="source-left" style={handleStyle} />
      <Handle type="source" position={Position.Top} id="source-top" style={handleStyle} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Adaptive 2D Graph Layout Generator
// ---------------------------------------------------------------------------
interface AdaptiveLayoutResult {
  positions: Map<string, { x: number; y: number }>;
  isArchitectureOverview: boolean;
  moduleCount: number;
}

function computeAdaptiveGraphLayout(
  nodes: GraphNode[],
  edges: GraphEdge[] = []
): AdaptiveLayoutResult {
  const positions = new Map<string, { x: number; y: number }>();
  if (nodes.length === 0) {
    return { positions, isArchitectureOverview: false, moduleCount: 0 };
  }

  const NODE_WIDTH = 185;
  const NODE_HEIGHT = 56;
  const H_GAP = 28;
  const V_GAP = 22;

  // Detect whether nodes contain active diff / blast-radius impact roles
  const hasChangeTiers = nodes.some(
    (n) =>
      n.role === "modified" ||
      n.role === "directly_affected" ||
      n.role === "indirectly_affected" ||
      n.change_type === "modified" ||
      n.change_type === "added" ||
      n.change_type === "deleted" ||
      (typeof n.distance === "number" && n.distance >= 0 && n.role !== "unaffected")
  );

  if (hasChangeTiers) {
    // ── Mode 1: Blast-Radius / Impact Tiered 2D Layout ────────────────────
    const tiers: GraphNode[][] = [[], [], [], [], []];
    nodes.forEach((n) => {
      const role = n.impact_status || n.role;
      if (
        role === "modified" ||
        n.change_type === "modified" ||
        n.change_type === "added" ||
        n.change_type === "deleted" ||
        n.distance === 0
      ) {
        tiers[0].push(n);
      } else if (role === "directly_affected" || n.distance === 1) {
        tiers[1].push(n);
      } else if (
        role === "indirectly_affected" ||
        (typeof n.distance === "number" && n.distance > 1)
      ) {
        tiers[2].push(n);
      } else if (role === "test" || n.is_test) {
        tiers[3].push(n);
      } else {
        tiers[4].push(n);
      }
    });

    let currentX = 40;
    const MAX_ROWS = 5; // Multi-column wrapping within each tier (max 5 rows per column)

    tiers.forEach((tierNodes) => {
      if (tierNodes.length === 0) return;

      const numCols = Math.ceil(tierNodes.length / MAX_ROWS);

      tierNodes.forEach((node, idx) => {
        const col = Math.floor(idx / MAX_ROWS);
        const row = idx % MAX_ROWS;
        const x = currentX + col * (NODE_WIDTH + H_GAP);
        const y = 40 + row * (NODE_HEIGHT + V_GAP);
        positions.set(node.id, { x, y });
      });

      currentX += numCols * (NODE_WIDTH + H_GAP) + 56;
    });

    return { positions, isArchitectureOverview: false, moduleCount: 0 };
  } else {
    // ── Mode 2: Repository Architecture Overview (Module-Clustered 2D Grid) ─
    const moduleMap = new Map<string, GraphNode[]>();

    nodes.forEach((n) => {
      let mod = n.module;
      if (!mod || mod === "root") {
        const p = (n.path || n.file || "").replace(/\\/g, "/");
        const parts = p.split("/").filter(Boolean);
        mod = parts.length > 1 ? parts[0] : "root";
      }
      if (!moduleMap.has(mod)) {
        moduleMap.set(mod, []);
      }
      moduleMap.get(mod)!.push(n);
    });

    const sortedModules = Array.from(moduleMap.entries()).sort((a, b) => {
      if (a[0] === "root") return 1;
      if (b[0] === "root") return -1;
      return b[1].length - a[1].length;
    });

    // Row-based multi-cluster shelf placement ensuring ZERO overlap
    let currentClusterX = 40;
    let currentClusterY = 40;
    let currentRowMaxHeight = 0;
    const MAX_ROW_WIDTH = nodes.length > 150 ? 2400 : 1800;

    sortedModules.forEach(([modName, modNodes]) => {
      // Determine columns for this module: 2 to 6 columns depending on size
      const cols = Math.min(6, Math.max(2, Math.ceil(Math.sqrt(modNodes.length))));
      const rows = Math.ceil(modNodes.length / cols);

      const clusterWidth = cols * (NODE_WIDTH + H_GAP);
      const clusterHeight = rows * (NODE_HEIGHT + V_GAP);

      // Check if cluster exceeds max row width; wrap to next row if so
      if (currentClusterX > 40 && currentClusterX + clusterWidth > MAX_ROW_WIDTH) {
        currentClusterX = 40;
        currentClusterY += currentRowMaxHeight + 64;
        currentRowMaxHeight = 0;
      }

      // Position nodes inside this module cluster
      modNodes.forEach((node, nIdx) => {
        const col = nIdx % cols;
        const row = Math.floor(nIdx / cols);
        const x = currentClusterX + col * (NODE_WIDTH + H_GAP);
        const y = currentClusterY + row * (NODE_HEIGHT + V_GAP);
        positions.set(node.id, { x, y });
      });

      if (clusterHeight > currentRowMaxHeight) {
        currentRowMaxHeight = clusterHeight;
      }

      currentClusterX += clusterWidth + 64; // Inter-module cluster gap
    });

    return {
      positions,
      isArchitectureOverview: true,
      moduleCount: moduleMap.size,
    };
  }
}

// ---------------------------------------------------------------------------
// Blast-Radius Summary Metric Card
// ---------------------------------------------------------------------------
function BlastMetricCard({
  label,
  value,
  color,
  icon: Icon,
  badge = false,
}: {
  label: string;
  value: string | number;
  color: string;
  icon?: any;
  badge?: boolean;
}) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
        padding: "10px 12px",
        borderRadius: 8,
        border: `1px solid ${T.border}`,
        background: T.surface,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 4,
          fontSize: 10,
          color: T.text3,
          textTransform: "uppercase",
          fontWeight: 600,
          fontFamily: "monospace",
          letterSpacing: "0.05em",
        }}
      >
        <span>{label}</span>
        {Icon && <Icon className="size-3.5" style={{ color }} />}
      </div>
      <div style={{ marginTop: 4, display: "flex", alignItems: "baseline" }}>
        {badge ? (
          <span
            style={{
              fontSize: 11,
              fontWeight: 700,
              fontFamily: "monospace",
              padding: "2px 6px",
              borderRadius: 4,
              textTransform: "uppercase",
              border: `1px solid ${color}`,
              color,
              background: `${color}15`,
            }}
          >
            {value}
          </span>
        ) : (
          <span
            style={{
              fontSize: 18,
              fontWeight: 700,
              fontVariantNumeric: "tabular-nums",
              color: T.text,
            }}
          >
            {value}
          </span>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Node Inspector Drawer
// ---------------------------------------------------------------------------
function NodeInspector({
  node,
  allNodes,
  onClose,
  onSelectNode,
}: {
  node: GraphNode;
  allNodes: GraphNode[];
  onClose: () => void;
  onSelectNode: (targetNode: GraphNode) => void;
}) {
  const [copied, setCopied] = useState(false);

  const handleCopyPath = () => {
    if (node.path || node.file) {
      navigator.clipboard.writeText(node.path || node.file || "");
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const nodeMap = useMemo(() => {
    const map = new Map<string, GraphNode>();
    allNodes.forEach((n) => {
      map.set(n.id, n);
      if (n.name) map.set(n.name, n);
      if (n.label) map.set(n.label, n);
    });
    return map;
  }, [allNodes]);

  return (
    <div
      style={{
        width: 340,
        borderLeft: `1px solid ${T.border}`,
        background: T.surface,
        padding: 16,
        overflowY: "auto",
        zIndex: 40,
        color: T.text,
        display: "flex",
        flexDirection: "column",
        gap: 14,
        boxShadow: "-4px 0 20px rgba(0,0,0,0.4)",
      }}
    >
      {/* Header */}
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          borderBottom: `1px solid ${T.border}`,
          paddingBottom: 12,
          gap: 8,
        }}
      >
        <div style={{ minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", marginBottom: 4 }}>
            <span
              style={{
                fontSize: 10,
                textTransform: "uppercase",
                fontFamily: "monospace",
                padding: "2px 6px",
                borderRadius: 4,
                background: "rgba(57,139,255,0.15)",
                color: T.accent,
                border: "1px solid rgba(57,139,255,0.3)",
                fontWeight: 600,
              }}
            >
              {node.symbol_type || node.kind || "symbol"}
            </span>
            {node.language && (
              <span
                style={{
                  fontSize: 10,
                  textTransform: "uppercase",
                  fontFamily: "monospace",
                  padding: "2px 6px",
                  borderRadius: 4,
                  background: T.surface2,
                  color: T.text3,
                  border: `1px solid ${T.border}`,
                }}
              >
                {node.language}
              </span>
            )}
          </div>
          <h3
            style={{
              fontSize: 14,
              fontWeight: 700,
              color: T.text,
              margin: 0,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
            title={node.name || node.label}
          >
            {node.name || node.label}
          </h3>
        </div>
        <button
          onClick={onClose}
          style={{
            background: "transparent",
            border: "none",
            color: T.text3,
            cursor: "pointer",
            padding: 4,
            borderRadius: 4,
          }}
        >
          <X className="size-4" />
        </button>
      </div>

      {/* File Path */}
      <div>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            fontSize: 11,
            color: T.text3,
            marginBottom: 4,
          }}
        >
          <span>Source Location</span>
          <button
            onClick={handleCopyPath}
            style={{
              background: "transparent",
              border: "none",
              color: T.accent,
              cursor: "pointer",
              fontSize: 10,
              display: "flex",
              alignItems: "center",
              gap: 4,
            }}
          >
            {copied ? <Check className="size-3 text-emerald-400" /> : <Copy className="size-3" />}
            {copied ? "Copied" : "Copy"}
          </button>
        </div>
        <div
          style={{
            fontFamily: "monospace",
            fontSize: 11,
            background: T.surface2,
            padding: "6px 8px",
            borderRadius: 6,
            border: `1px solid ${T.border}`,
            wordBreak: "break-all",
            userSelect: "all",
            color: T.text2,
          }}
        >
          {node.source_location || `${node.path || node.file}:${node.lines || ""}`}
        </div>
      </div>

      {/* Impact Status & Risk */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
        <div style={{ padding: 8, borderRadius: 6, border: `1px solid ${T.border}`, background: T.surface2 }}>
          <div style={{ fontSize: 9, color: T.text3, textTransform: "uppercase", fontFamily: "monospace" }}>
            Impact Status
          </div>
          <div style={{ fontSize: 11, fontWeight: 600, color: T.text, marginTop: 2, textTransform: "capitalize" }}>
            {node.impact_status || node.role || "Standard"}
          </div>
        </div>
        <div style={{ padding: 8, borderRadius: 6, border: `1px solid ${T.border}`, background: T.surface2 }}>
          <div style={{ fontSize: 9, color: T.text3, textTransform: "uppercase", fontFamily: "monospace" }}>
            Risk Level
          </div>
          <div
            style={{
              fontSize: 11,
              fontWeight: 700,
              color:
                node.risk_level === "high"
                  ? T.high
                  : node.risk_level === "critical"
                  ? T.critical
                  : node.risk_level === "medium"
                  ? T.warning
                  : T.success,
              marginTop: 2,
              textTransform: "uppercase",
            }}
          >
            {node.risk_level || node.risk || "None"}
          </div>
        </div>
      </div>

      {/* Explanation */}
      {node.explanation && (
        <div
          style={{
            fontSize: 11,
            padding: 10,
            borderRadius: 6,
            border: `1px solid ${T.border}`,
            background: "rgba(11,15,23,0.3)",
            lineHeight: 1.5,
            color: T.text2,
          }}
        >
          <span style={{ fontWeight: 600, color: T.text, marginRight: 4 }}>Impact:</span>
          {node.explanation}
        </div>
      )}

      {/* Call Chain */}
      {node.call_chain && node.call_chain.length > 1 && (
        <div>
          <div style={{ fontSize: 10, fontWeight: 600, color: T.text3, textTransform: "uppercase", marginBottom: 6, fontFamily: "monospace" }}>
            Propagation Path ({node.call_chain.length})
          </div>
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              gap: 4,
              fontSize: 11,
              fontFamily: "monospace",
              background: T.surface2,
              padding: 8,
              borderRadius: 6,
              border: `1px solid ${T.border}`,
            }}
          >
            {node.call_chain.map((c, i) => (
              <span key={i} style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <button
                  onClick={() => {
                    const match = nodeMap.get(c);
                    if (match) onSelectNode(match);
                  }}
                  style={{
                    background: "transparent",
                    border: "none",
                    color: T.accent,
                    cursor: "pointer",
                    fontWeight: 600,
                    padding: 0,
                    fontSize: 11,
                    fontFamily: "monospace",
                  }}
                >
                  {c}
                </button>
                {i < node.call_chain!.length - 1 && (
                  <ChevronRight className="size-3" style={{ color: T.text3 }} />
                )}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Direct Callers */}
      {node.direct_callers && node.direct_callers.length > 0 && (
        <div>
          <div style={{ fontSize: 10, fontWeight: 600, color: T.text3, textTransform: "uppercase", marginBottom: 6, fontFamily: "monospace" }}>
            Direct Callers ({node.direct_callers.length})
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 4, maxHeight: 100, overflowY: "auto" }}>
            {node.direct_callers.map((caller) => {
              const targetNode = nodeMap.get(caller);
              return (
                <button
                  key={caller}
                  onClick={() => targetNode && onSelectNode(targetNode)}
                  disabled={!targetNode}
                  style={{
                    fontSize: 10,
                    fontFamily: "monospace",
                    padding: "2px 6px",
                    borderRadius: 4,
                    background: targetNode ? T.surface2 : "transparent",
                    border: `1px solid ${T.border}`,
                    color: targetNode ? T.text : T.text3,
                    cursor: targetNode ? "pointer" : "not-allowed",
                  }}
                >
                  {caller}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Code preview */}
      {node.code_preview && (
        <div>
          <div style={{ fontSize: 10, fontWeight: 600, color: T.text3, textTransform: "uppercase", marginBottom: 4, fontFamily: "monospace" }}>
            Source Code Preview
          </div>
          <pre
            style={{
              borderRadius: 6,
              border: `1px solid ${T.border}`,
              background: T.bg,
              padding: 8,
              maxHeight: 140,
              overflow: "auto",
              fontFamily: "monospace",
              fontSize: 10,
              color: T.text,
              margin: 0,
            }}
          >
            {node.code_preview}
          </pre>
        </div>
      )}

      <button
        onClick={onClose}
        style={{
          marginTop: "auto",
          width: "100%",
          padding: "6px 12px",
          borderRadius: 6,
          background: T.surface2,
          border: `1px solid ${T.border}`,
          color: T.text2,
          fontSize: 11,
          cursor: "pointer",
        }}
      >
        Close Inspector
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main Interactive Dependency Graph Component
// ---------------------------------------------------------------------------
export function DependencyGraph({
  nodes = [],
  edges = [],
  changedFiles = [],
  summary,
  filtersMeta,
  graphHealth,
  isLoading = false,
  error = null,
  onSelectNode: externalOnSelectNode,
}: DependencyGraphProps) {
  return (
    <ReactFlowProvider>
      <DependencyGraphCanvas
        nodes={nodes}
        edges={edges}
        changedFiles={changedFiles}
        summary={summary}
        filtersMeta={filtersMeta}
        graphHealth={graphHealth}
        isLoading={isLoading}
        error={error}
        onSelectNode={externalOnSelectNode}
      />
    </ReactFlowProvider>
  );
}

const NODE_TYPES = { custom: CustomGraphNode };

function DependencyGraphCanvas({
  nodes = [],
  edges = [],
  changedFiles = [],
  summary,
  filtersMeta,
  graphHealth,
  isLoading,
  error,
  onSelectNode: externalOnSelectNode,
}: DependencyGraphProps) {
  const { fitView } = useReactFlow();

  const [isFullscreen, setIsFullscreen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedLanguage, setSelectedLanguage] = useState<string>("all");
  const [selectedImpactStatus, setSelectedImpactStatus] = useState<string>("all");
  const [selectedChangeType, setSelectedChangeType] = useState<string>("all");
  const [selectedRiskLevel, setSelectedRiskLevel] = useState<string>("all");
  const [selectedSymbolType, setSelectedSymbolType] = useState<string>("all");
  const [maxHopDepth, setMaxHopDepth] = useState<string>("all");
  const [selectedNode, setSelectedNode] = useState<GraphNode | null>(null);
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);

  // Auto-calculated blast summary fallback if not supplied
  const blastSummary = useMemo<GraphSummaryMetrics>(() => {
    if (summary) return summary;

    const modified = nodes.filter(
      (n) => n.role === "modified" || n.impact_status === "modified" || n.distance === 0
    ).length;
    const direct = nodes.filter(
      (n) =>
        n.role === "directly_affected" ||
        n.impact_status === "directly_affected" ||
        n.distance === 1
    ).length;
    const indirect = nodes.filter(
      (n) =>
        n.role === "indirectly_affected" ||
        n.impact_status === "indirectly_affected" ||
        (typeof n.distance === "number" && n.distance > 1)
    ).length;
    const tests = nodes.filter(
      (n) => n.role === "test" || n.impact_status === "test" || n.is_test
    ).length;

    const affectedFiles = new Set(
      nodes
        .filter((n) => n.role !== "unaffected" && (n.path || n.file))
        .map((n) => n.path || n.file)
    ).size;

    const maxDepth = Math.max(
      0,
      ...nodes
        .filter((n) => n.role !== "unaffected" && typeof n.distance === "number")
        .map((n) => n.distance || 0)
    );

    return {
      modified_symbols_count: modified,
      directly_affected_count: direct,
      indirectly_affected_count: indirect,
      affected_files_count: affectedFiles,
      related_tests_count: tests,
      max_dependency_depth: maxDepth,
      overall_risk:
        direct >= 4 || modified >= 5 ? "high" : direct > 0 ? "medium" : "low",
      risk_score: direct >= 4 ? 0.65 : direct > 0 ? 0.35 : 0.1,
      total_nodes: nodes.length,
      total_edges: edges.length,
    };
  }, [summary, nodes, edges]);

  // Extract filter options dynamically
  const availableLanguages = useMemo(() => {
    if (filtersMeta?.languages && filtersMeta.languages.length > 0)
      return filtersMeta.languages;
    const langs = new Set<string>();
    nodes.forEach((n) => {
      if (n.language) langs.add(n.language);
    });
    return Array.from(langs).sort();
  }, [filtersMeta, nodes]);

  // Dynamic client-side filtering
  const filteredNodes = useMemo(() => {
    const q = searchQuery.toLowerCase().trim();

    return nodes.filter((n) => {
      if (q) {
        const matchesName = (n.name || n.label || "").toLowerCase().includes(q);
        const matchesPath = (n.path || n.file || "").toLowerCase().includes(q);
        const matchesKind = (n.kind || n.symbol_type || "").toLowerCase().includes(q);
        if (!matchesName && !matchesPath && !matchesKind) return false;
      }
      if (selectedLanguage !== "all") {
        if ((n.language || "").toLowerCase() !== selectedLanguage.toLowerCase())
          return false;
      }
      if (selectedImpactStatus !== "all") {
        const role = n.impact_status || n.role;
        if (role !== selectedImpactStatus) return false;
      }
      if (selectedChangeType !== "all") {
        if ((n.change_type || "unchanged") !== selectedChangeType) return false;
      }
      if (selectedRiskLevel !== "all") {
        if ((n.risk_level || n.risk || "none") !== selectedRiskLevel) return false;
      }
      if (selectedSymbolType !== "all") {
        const t = (n.symbol_type || n.kind || "").toLowerCase();
        if (t !== selectedSymbolType.toLowerCase()) return false;
      }
      if (maxHopDepth !== "all") {
        const depthLimit = parseInt(maxHopDepth, 10);
        if (
          typeof n.distance === "number" &&
          n.distance > depthLimit &&
          n.role !== "modified"
        )
          return false;
      }
      return true;
    });
  }, [
    nodes,
    searchQuery,
    selectedLanguage,
    selectedImpactStatus,
    selectedChangeType,
    selectedRiskLevel,
    selectedSymbolType,
    maxHopDepth,
  ]);

  const filteredNodeIds = useMemo(
    () => new Set(filteredNodes.map((n) => n.id)),
    [filteredNodes]
  );

  const visibleEdges = useMemo(() => {
    return edges.filter(
      (e) => filteredNodeIds.has(e.source) && filteredNodeIds.has(e.target)
    );
  }, [edges, filteredNodeIds]);

  const connectedNodeIds = useMemo(() => {
    const activeId = hoveredNodeId || selectedNode?.id;
    if (!activeId) return new Set<string>();
    const connected = new Set<string>([activeId]);
    visibleEdges.forEach((e) => {
      if (e.source === activeId) connected.add(e.target);
      if (e.target === activeId) connected.add(e.source);
    });
    return connected;
  }, [hoveredNodeId, selectedNode, visibleEdges]);

  const layoutResult = useMemo(
    () => computeAdaptiveGraphLayout(filteredNodes, visibleEdges),
    [filteredNodes, visibleEdges]
  );

  const flowNodes: Node[] = useMemo(() => {
    const isAnyActive =
      hoveredNodeId !== null || selectedNode !== null || searchQuery.trim().length > 0;

    return filteredNodes.map((node) => {
      const pos = layoutResult.positions.get(node.id) || { x: 40, y: 40 };
      const isSel = selectedNode?.id === node.id;
      const isHov = hoveredNodeId === node.id;
      const isConn = connectedNodeIds.has(node.id);

      let mod = node.module;
      if (!mod || mod === "root") {
        const p = (node.path || node.file || "").replace(/\\/g, "/");
        const parts = p.split("/").filter(Boolean);
        mod = parts.length > 1 ? parts[0] : "root";
      }
      const modColor = getModuleColor(mod);

      return {
        id: node.id,
        type: "custom",
        position: pos,
        width: 185,
        height: 56,
        data: {
          label: node.label,
          name: node.name,
          kind: node.kind,
          symbol_type: node.symbol_type,
          path: node.path || node.file,
          language: node.language,
          role: node.role,
          impact_status: node.impact_status,
          change_type: node.change_type,
          risk_level: node.risk_level || node.risk,
          distance: node.distance,
          start_line: node.start_line,
          end_line: node.end_line,
          lines: node.lines,
          confidence: node.confidence,
          is_test: node.is_test,
          isSelected: isSel,
          isHighlighted: isHov,
          isDimmed: isAnyActive && !isConn,
          isArchitectureOverview: layoutResult.isArchitectureOverview,
          moduleName: mod,
          moduleColor: modColor,
        },
      };
    });
  }, [
    filteredNodes,
    layoutResult,
    hoveredNodeId,
    selectedNode,
    connectedNodeIds,
    searchQuery,
  ]);

  const flowEdges: Edge[] = useMemo(() => {
    const activeId = hoveredNodeId || selectedNode?.id;

    return visibleEdges.map((edge) => {
      const cfg = getEdgeConfig(edge.edge_type, edge.relationship);
      const isConnectedToActive = activeId
        ? edge.source === activeId || edge.target === activeId
        : false;
      const isDimmed = activeId ? !isConnectedToActive : false;

      let strokeColor = cfg.color;
      let strokeDasharray = cfg.dashArray || "5 3";
      let strokeWidth = isConnectedToActive ? 2 : 1.5;

      if (edge.status === "added") {
        strokeColor = T.success;
      } else if (edge.status === "removed") {
        strokeColor = T.critical;
      }

      return {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        animated: edge.status === "added" || isConnectedToActive,
        style: {
          stroke: strokeColor,
          strokeWidth,
          strokeDasharray,
          opacity: isDimmed ? 0.2 : 0.85,
          transition: "all 0.15s ease",
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: strokeColor,
          width: 12,
          height: 12,
        },
      };
    });
  }, [visibleEdges, hoveredNodeId, selectedNode]);

  // Viewport signature tracking: ensures initial & filtered auto-fit while preserving manual pan/zoom
  const lastFitSignatureRef = useRef<string>("");

  const currentSignature = useMemo(() => {
    if (flowNodes.length === 0) return "empty";
    return `${flowNodes.length}-${flowNodes[0]?.id}-${flowNodes[flowNodes.length - 1]?.id}-${isFullscreen}`;
  }, [flowNodes, isFullscreen]);

  useEffect(() => {
    if (flowNodes.length === 0) return;
    if (lastFitSignatureRef.current !== currentSignature) {
      lastFitSignatureRef.current = currentSignature;
      const timer = setTimeout(() => {
        fitView({
          padding: 0.16,
          duration: 300,
          minZoom: 0.25,
          maxZoom: 1.15,
        });
      }, 80);
      return () => clearTimeout(timer);
    }
  }, [currentSignature, fitView, flowNodes.length]);

  const handleResetFilters = () => {
    setSearchQuery("");
    setSelectedLanguage("all");
    setSelectedImpactStatus("all");
    setSelectedChangeType("all");
    setSelectedRiskLevel("all");
    setSelectedSymbolType("all");
    setMaxHopDepth("all");
    setSelectedNode(null);
  };

  const handleResetLayout = () => {
    fitView({ padding: 0.16, duration: 300, minZoom: 0.25, maxZoom: 1.15 });
  };

  const innerHeight = isFullscreen ? "calc(100vh - 180px)" : "560px";

  const riskBadgeColor =
    blastSummary.overall_risk === "high"
      ? T.critical
      : blastSummary.overall_risk === "medium"
      ? T.warning
      : T.success;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        borderRadius: 8,
        border: `1px solid ${T.border}`,
        background: T.bg,
        overflow: "hidden",
        ...(isFullscreen
          ? {
              position: "fixed",
              inset: 0,
              zIndex: 50,
              padding: 16,
              borderRadius: 0,
            }
          : {}),
      }}
    >
      {/* 1. Header Bar: Architecture Inventory or Blast Radius Metrics */}
      {layoutResult.isArchitectureOverview ? (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 12,
            padding: "10px 16px",
            background: T.surface,
            borderBottom: `1px solid ${T.border}`,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "3px 8px",
                borderRadius: 4,
                background: edges.length > 0 ? "rgba(57,139,255,0.12)" : "rgba(148,163,184,0.12)",
                color: edges.length > 0 ? T.accent : T.text2,
                border: `1px solid ${edges.length > 0 ? "rgba(57,139,255,0.3)" : T.border}`,
                fontSize: 11,
                fontFamily: "monospace",
                fontWeight: 600,
              }}
            >
              <Network className="size-3.5" />
              {edges.length > 0 ? "AST DEPENDENCY GRAPH" : "ARCHITECTURE MODULE INVENTORY"}
            </div>
            <span style={{ fontSize: 12, color: T.text2 }}>
              {edges.length > 0
                ? `${edges.length} verified dependencies across ${nodes.length} components`
                : `${nodes.length} components clustered across ${layoutResult.moduleCount} modules (0 fabricated edges)`}
            </span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 14, fontSize: 11, color: T.text3 }}>
            <span>Components: <strong style={{ color: T.text, fontFamily: "monospace" }}>{nodes.length}</strong></span>
            <span>Modules: <strong style={{ color: T.text, fontFamily: "monospace" }}>{layoutResult.moduleCount}</strong></span>
            <span>Verified Edges: <strong style={{ color: edges.length > 0 ? T.accent : T.text3, fontFamily: "monospace" }}>{edges.length}</strong></span>
          </div>
        </div>
      ) : (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(7, 1fr)",
            gap: 8,
            padding: "10px 14px",
            background: T.surface,
            borderBottom: `1px solid ${T.border}`,
          }}
        >
          <BlastMetricCard
            label="Modified"
            value={blastSummary.modified_symbols_count}
            color={T.critical}
            icon={GitBranch}
          />
          <BlastMetricCard
            label="Direct Impact"
            value={blastSummary.directly_affected_count}
            color={T.warning}
            icon={Zap}
          />
          <BlastMetricCard
            label="Transitive"
            value={blastSummary.indirectly_affected_count}
            color={T.warning}
            icon={Layers}
          />
          <BlastMetricCard
            label="Affected Files"
            value={blastSummary.affected_files_count}
            color={T.accent}
            icon={FileCode}
          />
          <BlastMetricCard
            label="Related Tests"
            value={blastSummary.related_tests_count}
            color={T.success}
            icon={CheckCircle2}
          />
          <BlastMetricCard
            label="Max Depth"
            value={`${blastSummary.max_dependency_depth} hops`}
            color="#A78BFA"
            icon={GitCommitIcon}
          />
          <BlastMetricCard
            label="Overall Risk"
            value={blastSummary.overall_risk.toUpperCase()}
            color={riskBadgeColor}
            badge
          />
        </div>
      )}

      {/* 2. Controls & Dynamic Filtering Toolbar */}
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
          padding: "8px 14px",
          borderBottom: `1px solid ${T.border}`,
          background: T.surface,
        }}
      >
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
          {/* Search Input */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              borderRadius: 6,
              border: `1px solid ${T.border}`,
              background: T.bg,
              padding: "4px 8px",
              fontSize: 12,
            }}
          >
            <Search className="size-3.5" style={{ color: T.text3 }} />
            <input
              type="text"
              placeholder="Search symbols..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{
                background: "transparent",
                border: "none",
                outline: "none",
                color: T.text,
                fontSize: 12,
                width: 140,
              }}
            />
            {searchQuery && (
              <button
                onClick={() => setSearchQuery("")}
                style={{ background: "transparent", border: "none", color: T.text3, cursor: "pointer", padding: 0 }}
              >
                <X className="size-3" />
              </button>
            )}
          </div>

          {/* Impact Status Filter */}
          <select
            value={selectedImpactStatus}
            onChange={(e) => setSelectedImpactStatus(e.target.value)}
            style={{
              height: 28,
              borderRadius: 6,
              border: `1px solid ${T.border}`,
              background: T.bg,
              padding: "0 8px",
              fontSize: 11,
              outline: "none",
              color: T.text2,
            }}
          >
            <option value="all">Impact: All</option>
            <option value="modified">Modified Only</option>
            <option value="directly_affected">Direct (1 Hop)</option>
            <option value="indirectly_affected">Indirect (2+ Hops)</option>
            <option value="test">Tests Only</option>
          </select>

          {/* Change Type Filter */}
          <select
            value={selectedChangeType}
            onChange={(e) => setSelectedChangeType(e.target.value)}
            style={{
              height: 28,
              borderRadius: 6,
              border: `1px solid ${T.border}`,
              background: T.bg,
              padding: "0 8px",
              fontSize: 11,
              outline: "none",
              color: T.text2,
            }}
          >
            <option value="all">Change: All</option>
            <option value="modified">Modified</option>
            <option value="added">Added (+)</option>
            <option value="deleted">Deleted (-)</option>
          </select>

          {/* Reset Filters */}
          {(searchQuery ||
            selectedLanguage !== "all" ||
            selectedImpactStatus !== "all" ||
            selectedChangeType !== "all" ||
            maxHopDepth !== "all") && (
            <button
              onClick={handleResetFilters}
              style={{
                fontSize: 11,
                color: T.accent,
                background: "transparent",
                border: "none",
                cursor: "pointer",
                display: "flex",
                alignItems: "center",
                gap: 4,
              }}
            >
              <RotateCcw className="size-3" /> Reset
            </button>
          )}
        </div>

        {/* View Controls */}
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <button
            onClick={handleResetLayout}
            style={{
              height: 28,
              padding: "0 10px",
              borderRadius: 6,
              border: `1px solid ${T.border}`,
              background: "transparent",
              color: T.text2,
              fontSize: 11,
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
              gap: 4,
            }}
          >
            <RotateCcw className="size-3" />
            Fit View
          </button>

          <button
            onClick={() => setIsFullscreen(!isFullscreen)}
            style={{
              height: 28,
              padding: "0 8px",
              borderRadius: 6,
              border: `1px solid ${T.border}`,
              background: "transparent",
              color: T.text2,
              fontSize: 11,
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
            }}
          >
            {isFullscreen ? <Minimize2 className="size-3.5" /> : <Maximize2 className="size-3.5" />}
          </button>
        </div>
      </div>

      {/* 3. React Flow Canvas */}
      <div style={{ position: "relative", flex: 1, minHeight: 0, width: "100%", display: "flex" }}>
        <div style={{ flex: 1, width: "100%", height: innerHeight, background: T.bg, position: "relative" }}>
          {isLoading ? (
            <div
              style={{
                height: "100%",
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                justifyContent: "center",
                gap: 8,
                fontSize: 12,
                color: T.text3,
              }}
            >
              <Activity className="size-6 animate-spin" style={{ color: T.accent }} />
              <span>Analyzing dependency relationships...</span>
            </div>
          ) : error ? (
            <div
              style={{
                height: "100%",
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                justifyContent: "center",
                gap: 8,
                fontSize: 12,
                color: T.critical,
              }}
            >
              <ShieldAlert className="size-8" />
              <span>{error}</span>
            </div>
          ) : flowNodes.length === 0 ? (
            <div
              style={{
                height: "100%",
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                justifyContent: "center",
                gap: 10,
                fontSize: 12,
                color: T.text3,
              }}
            >
              <Network className="size-8" style={{ color: T.text3, opacity: 0.4 }} />
              <div style={{ textAlign: "center" }}>
                <span style={{ fontWeight: 600, color: T.text, fontSize: 13, display: "block", marginBottom: 2 }}>
                  No dependency data available
                </span>
                <span>No graph components match active filters.</span>
              </div>
              <button
                onClick={handleResetFilters}
                style={{
                  fontSize: 11,
                  padding: "4px 10px",
                  borderRadius: 6,
                  border: `1px solid ${T.border}`,
                  background: T.surface,
                  color: T.text2,
                  cursor: "pointer",
                }}
              >
                Reset Filters
              </button>
            </div>
          ) : (
            <ReactFlow
              nodes={flowNodes}
              edges={flowEdges}
              nodeTypes={NODE_TYPES}
              onNodeClick={(_, node) => {
                const target = nodes.find((n) => n.id === node.id);
                const next = selectedNode?.id === node.id ? null : target || null;
                setSelectedNode(next);
                if (externalOnSelectNode) externalOnSelectNode(next);
              }}
              onPaneClick={() => {
                setSelectedNode(null);
                if (externalOnSelectNode) externalOnSelectNode(null);
              }}
              onNodeMouseEnter={(_, node) => setHoveredNodeId(node.id)}
              onNodeMouseLeave={() => setHoveredNodeId(null)}
              minZoom={0.15}
              maxZoom={2.0}
            >
              <Background color={T.border} gap={24} size={1} style={{ opacity: 0.3 }} />
              <Controls
                position="bottom-left"
                style={{
                  background: T.surface,
                  border: `1px solid ${T.border}`,
                  borderRadius: 8,
                }}
              />
              <MiniMap
                position="bottom-right"
                style={{
                  background: T.surface,
                  border: `1px solid ${T.border}`,
                  borderRadius: 8,
                }}
                nodeColor={(n: any) =>
                  n.data?.isCircular || n.data?.role === "modified"
                    ? T.critical
                    : n.data?.moduleColor || T.accent
                }
                maskColor="rgba(11, 15, 23, 0.7)"
              />
            </ReactFlow>
          )}
        </div>

        {/* 4. Selected Node Inspector Drawer */}
        {selectedNode && (
          <NodeInspector
            node={selectedNode}
            allNodes={nodes}
            onClose={() => {
              setSelectedNode(null);
              if (externalOnSelectNode) externalOnSelectNode(null);
            }}
            onSelectNode={(target) => {
              setSelectedNode(target);
              if (externalOnSelectNode) externalOnSelectNode(target);
            }}
          />
        )}
      </div>

      {/* 5. Compact Horizontal Legend Below Graph */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: 12,
          padding: "8px 14px",
          background: T.surface,
          borderTop: `1px solid ${T.border}`,
          fontSize: 10,
          color: T.text3,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <span style={{ fontWeight: 600, color: T.text3, textTransform: "uppercase", fontFamily: "monospace" }}>
            Nodes:
          </span>
          {layoutResult.isArchitectureOverview ? (
            <>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 8, height: 8, borderRadius: 2, background: "#818CF8" }} />
                Services / API
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 8, height: 8, borderRadius: 2, background: "#A78BFA" }} />
                Models / DB
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 8, height: 8, borderRadius: 2, background: "#34D399" }} />
                Frontend / UI
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 8, height: 8, borderRadius: 2, background: "#38BDF8" }} />
                Tests
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 8, height: 8, borderRadius: 2, background: "#FBBF24" }} />
                Core / Utilities
              </span>
            </>
          ) : (
            <>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 6, height: 6, borderRadius: "50%", background: T.critical }} />
                Modified
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 6, height: 6, borderRadius: "50%", background: T.success }} />
                Added
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 6, height: 6, borderRadius: "50%", background: T.warning }} />
                Direct Impact
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 6, height: 6, borderRadius: "50%", background: "#38BDF8" }} />
                Test Suite
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 6, height: 6, borderRadius: "50%", background: T.text3 }} />
                Context
              </span>
            </>
          )}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <span style={{ fontWeight: 600, color: T.text3, textTransform: "uppercase", fontFamily: "monospace" }}>
            Edges:
          </span>
          {edges.length === 0 ? (
            <span style={{ color: T.text3, fontStyle: "italic" }}>
              No active dependency edges — showing component hierarchy only
            </span>
          ) : (
            <>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 14, height: 2, background: "#22C58B" }} />
                Calls
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 14, height: 2, background: "#6480A4" }} />
                Imports
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 14, height: 2, background: "#38BDF8" }} />
                Test Ref
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ width: 14, height: 2, background: "#C084FC" }} />
                Inherits
              </span>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function GitCommitIcon({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
    >
      <circle cx="12" cy="12" r="4" />
      <line x1="1.05" y1="12" x2="7" y2="12" />
      <line x1="17.01" y1="12" x2="22.96" y2="12" />
    </svg>
  );
}
