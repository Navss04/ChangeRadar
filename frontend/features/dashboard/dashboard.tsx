"use client";

import { useState, useEffect, useMemo, useRef } from "react";
import { cn } from "@/lib/utils";
import {
  Activity,
  Boxes,
  CircleHelp,
  GitPullRequest,
  Network,
  Plus,
  RefreshCcw,
  RotateCcw,
  Search,
  Settings,
  ShieldCheck,
  Sparkles,
  AlertTriangle,
  FileCode,
  FolderCode,
  Layers,
  CheckCircle2,
  Shield,
  Copy,
  Check,
  GitCommit,
  Play,
  Download,
  Upload,
  GitCompare,
  Trash2,
  Save,
  ShieldAlert,
  Menu,
  X,
  ArrowRight,
  Radar,
  ChevronDown,
  ChevronRight,
  Eye,
  EyeOff,
  Bell,
  Key,
  GitBranch,
  Lock,
  User,
  HardDrive,
  Globe,
  FolderGit2,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import dynamic from "next/dynamic";

const DependencyGraph = dynamic(
  () => import("./dependency-graph").then((m) => ({ default: m.DependencyGraph })),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-[520px] items-center justify-center rounded-xl border border-border/80 bg-muted/20 text-xs text-muted-foreground">
        Loading graph…
      </div>
    ),
  }
);

import { RepoAnalyzerModal } from "@/features/github/repo-analyzer-modal";
import { JobProgressBanner } from "@/features/analysis/job-progress-banner";
import { ExportButton } from "@/features/analysis/export-button";
import { UserMenu } from "@/components/user-menu";
import { NotificationsPopover } from "@/components/notifications-popover";
import { HelpNotesModal } from "@/components/help-notes-modal";
import { AnalysisWorkspace } from "./analysis-workspace";
import { RiskMeter, levelVariant } from "./risk-meter";
import { ArchitectureDashboard } from "./architecture-dashboard";
import { SecurityDashboard } from "./security-dashboard";
import { SettingsDashboard } from "./settings-dashboard";
import {
  ChangeAnalysisResult,
  PolicyComparisonResult,
  PolicyRuleConfig,
  RepoKnowledgeGraph,
  RiskBreakdownItem,
  RiskPolicy,
} from "@/types/api";
import { getApiBaseUrl } from "@/lib/api-config";
import { authHeader } from "@/lib/auth-client";
import { useAuth } from "@/lib/auth-context";
import {
  EnrichedAnalysisResult,
  deleteAnalysisJob,
  deleteRepositoryById,
  fetchAnalysisHistory,
  fetchAnalysisReport,
  fetchRepositories,
  fetchRepositoryKnowledgeGraph,
  loadStoredAnalyses,
  removeStoredAnalysis,
  runDirectAnalysis,
  saveStoredAnalysis,
} from "@/lib/changeradar-api";
import { useABTest } from "@/lib/ab-testing";
import {
  EXPERIMENT_HEADER_LAYOUT,
  EXPERIMENT_RISK_DISPLAY,
  EXPERIMENT_ANALYSIS_DISPLAY,
  EXPERIMENT_ONBOARDING_CTA,
} from "@/lib/ab-experiments";

const DEFAULT_FALLBACK_RULES: PolicyRuleConfig[] = [
  {
    signal: "modified_symbols",
    name: "Modified Symbols Baseline",
    category: "architecture",
    weight: 5,
    enabled: true,
    description: "5 points per modified code symbol (max 20 pts).",
    recommendation: "Review modified function signatures and maintain modular cohesion.",
    path_markers: [],
    extensions: [".py", ".ts", ".js", ".go", ".java"],
  },
  {
    signal: "public_api",
    name: "Public Interface & Breaking Changes",
    category: "api",
    weight: 35,
    enabled: true,
    description: "50 pts for deleted public symbol, 35 pts for signature change, 15 pts for modified public symbol with callers.",
    recommendation: "Verify backward compatibility and deprecation notices for public APIs.",
    path_markers: ["api/", "routes/", "endpoints/"],
    extensions: [".py", ".ts", ".js"],
  },
  {
    signal: "affected_components",
    name: "Downstream Blast Radius",
    category: "architecture",
    weight: 25,
    enabled: true,
    description: "15 pts (1-3), 25 pts (4-7), 40 pts (8+ affected components).",
    recommendation: "Run integration tests against all directly calling components.",
    path_markers: [],
    extensions: [],
  },
  {
    signal: "dependency_depth",
    name: "Transitive Dependency Depth",
    category: "architecture",
    weight: 15,
    enabled: true,
    description: "5 pts (1 hop), 15 pts (2 hops), 30 pts (3+ hops).",
    recommendation: "Ensure deeply nested caller chains are guarded by regression test suites.",
    path_markers: [],
    extensions: [],
  },
  {
    signal: "critical_modules",
    name: "Critical Path Involvement",
    category: "security",
    weight: 20,
    enabled: true,
    description: "20 pts when core/api/auth/models/payment/db/security modules have downstream or contract impact.",
    recommendation: "Security team review recommended when auth or payment contracts change.",
    path_markers: ["auth", "security", "payment", "db", "models"],
    extensions: [],
  },
  {
    signal: "test_coverage_discount",
    name: "Verified Test Coverage Discount",
    category: "testing",
    weight: -10,
    enabled: true,
    description: "-10 pts when confirmed tests exercise affected code paths.",
    recommendation: "Ensure test cases cover the modified symbol line ranges.",
    path_markers: ["test", "tests", "spec"],
    extensions: [],
  },
];

const navItems = [
  { label: "Dashboard", display: "Radar", icon: Activity },
  { label: "Analyses", display: "Investigations", icon: GitCompare },
  { label: "Pull Requests", display: "Pull Requests", icon: GitPullRequest },
  { label: "Modules", display: "Architecture", icon: Boxes },
  { label: "Dependencies", display: "Dep. Graph", icon: Network },
  { label: "Security", display: "Security", icon: ShieldAlert },
  { label: "Risk Policies", display: "Risk Policies", icon: ShieldCheck },
  { label: "Architecture Insights", display: "Analysis Insights", icon: Layers },
  { label: "Settings", display: "Settings", icon: Settings },
];

function getCategoryBadgeStyle(cat?: string): { bg: string; color: string; border: string } {
  const c = (cat || "architecture").toLowerCase();
  switch (c) {
    case "architecture":
      return { bg: "rgba(57, 139, 255, 0.20)", color: "#398BFF", border: "rgba(57, 139, 255, 0.35)" };
    case "api":
      return { bg: "rgba(245, 185, 66, 0.20)", color: "#F5B942", border: "rgba(245, 185, 66, 0.35)" };
    case "security":
      return { bg: "rgba(240, 100, 100, 0.20)", color: "#F06464", border: "rgba(240, 100, 100, 0.35)" };
    case "testing":
      return { bg: "rgba(34, 197, 139, 0.20)", color: "#22C58B", border: "rgba(34, 197, 139, 0.35)" };
    case "database":
      return { bg: "rgba(168, 85, 247, 0.20)", color: "#A855F7", border: "rgba(168, 85, 247, 0.35)" };
    case "infrastructure":
      return { bg: "rgba(20, 184, 166, 0.20)", color: "#14B8A6", border: "rgba(20, 184, 166, 0.35)" };
    default:
      return { bg: "rgba(148, 163, 184, 0.20)", color: "#94A3B8", border: "rgba(148, 163, 184, 0.35)" };
  }
}

interface PolicyRuleCardProps {
  rule: PolicyRuleConfig;
  onWeightChange: (newWeight: number) => void;
  onToggleEnabled: (enabled: boolean) => void;
  onDeleteCustom?: () => void;
}

function PolicyRuleCard({
  rule,
  onWeightChange,
  onToggleEnabled,
  onDeleteCustom,
}: PolicyRuleCardProps) {
  const [expanded, setExpanded] = useState(false);
  const badge = getCategoryBadgeStyle(rule.category);

  return (
    <div
      style={{
        background: "#141C29",
        border: "1px solid #263247",
        borderRadius: 8,
        opacity: rule.enabled ? 1 : 0.55,
        transition: "all 0.15s ease",
        overflow: "hidden",
      }}
    >
      {/* Compact Row Header */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 12,
          padding: "10px 14px",
          background: expanded ? "#192334" : "transparent",
          cursor: "pointer",
        }}
        onClick={() => setExpanded(!expanded)}
      >
        {/* Toggle Switch */}
        <div onClick={(e) => e.stopPropagation()} style={{ display: "flex", alignItems: "center" }}>
          <Switch
            checked={rule.enabled}
            onCheckedChange={onToggleEnabled}
          />
        </div>

        {/* Rule Name */}
        <div style={{ minWidth: 160, display: "flex", alignItems: "center", gap: 6 }}>
          <span style={{ fontSize: 13, fontWeight: 600, color: "#F1F5F9" }}>
            {rule.name}
          </span>
          {rule.custom && (
            <span
              style={{
                fontSize: 9,
                fontWeight: 700,
                color: "#F5B942",
                background: "rgba(245, 185, 66, 0.15)",
                border: "1px solid rgba(245, 185, 66, 0.3)",
                borderRadius: 3,
                padding: "1px 4px",
                textTransform: "uppercase",
              }}
            >
              Custom
            </span>
          )}
        </div>

        {/* Category Badge */}
        <span
          style={{
            fontSize: 10,
            fontWeight: 600,
            textTransform: "uppercase",
            letterSpacing: "0.04em",
            padding: "2px 7px",
            borderRadius: 4,
            background: badge.bg,
            color: badge.color,
            border: `1px solid ${badge.border}`,
            flexShrink: 0,
          }}
        >
          {rule.category || "architecture"}
        </span>

        {/* Weight Value */}
        <span
          style={{
            fontSize: 11,
            fontWeight: 700,
            fontFamily: "monospace",
            color: rule.weight > 0 ? "#398BFF" : "#22C58B",
            background: "#0F1520",
            border: "1px solid #263247",
            borderRadius: 4,
            padding: "2px 6px",
            flexShrink: 0,
          }}
        >
          {rule.weight > 0 ? `+${rule.weight}` : rule.weight} pts
        </span>

        {/* Description - collapsed */}
        <div
          style={{
            flex: 1,
            minWidth: 0,
            fontSize: 11,
            color: "#94A3B8",
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
          }}
        >
          {rule.description}
        </div>

        {/* Expand/Collapse Chevron */}
        <div style={{ color: "#64748B", display: "flex", alignItems: "center", flexShrink: 0 }}>
          {expanded ? (
            <ChevronDown style={{ width: 15, height: 15 }} />
          ) : (
            <ChevronRight style={{ width: 15, height: 15 }} />
          )}
        </div>
      </div>

      {/* Expanded Area */}
      {expanded && (
        <div
          style={{
            padding: "12px 16px 14px",
            borderTop: "1px solid #263247",
            background: "#0F1520",
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          {/* Full description */}
          <div>
            <div style={{ fontSize: 10, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 3 }}>
              Rule Description
            </div>
            <div style={{ fontSize: 12, color: "#F1F5F9", lineHeight: 1.5 }}>
              {rule.description}
            </div>
          </div>

          {/* Recommendation */}
          {rule.recommendation && (
            <div
              style={{
                background: "rgba(34, 197, 139, 0.08)",
                border: "1px solid rgba(34, 197, 139, 0.25)",
                borderRadius: 6,
                padding: "8px 12px",
                display: "flex",
                alignItems: "flex-start",
                gap: 8,
              }}
            >
              <CheckCircle2 style={{ width: 14, height: 14, color: "#22C58B", flexShrink: 0, marginTop: 1 }} />
              <div>
                <div style={{ fontSize: 10, fontWeight: 700, color: "#22C58B", textTransform: "uppercase", letterSpacing: "0.05em" }}>
                  Remediation Guidance
                </div>
                <div style={{ fontSize: 11, color: "#F1F5F9", marginTop: 2, lineHeight: 1.4 }}>
                  {rule.recommendation}
                </div>
              </div>
            </div>
          )}

          {/* Path markers & Extensions */}
          {((rule.path_markers && rule.path_markers.length > 0) || (rule.extensions && rule.extensions.length > 0)) && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 16 }}>
              {rule.path_markers && rule.path_markers.length > 0 && (
                <div>
                  <div style={{ fontSize: 10, fontWeight: 600, color: "#64748B", textTransform: "uppercase", marginBottom: 4 }}>
                    Path Markers
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                    {rule.path_markers.map((pm, i) => (
                      <span key={i} style={{ fontFamily: "monospace", fontSize: 10, color: "#398BFF", background: "#141C29", border: "1px solid #263247", borderRadius: 4, padding: "2px 6px" }}>
                        {pm}
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {rule.extensions && rule.extensions.length > 0 && (
                <div>
                  <div style={{ fontSize: 10, fontWeight: 600, color: "#64748B", textTransform: "uppercase", marginBottom: 4 }}>
                    Extensions
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                    {rule.extensions.map((ext, i) => (
                      <span key={i} style={{ fontFamily: "monospace", fontSize: 10, color: "#94A3B8", background: "#141C29", border: "1px solid #263247", borderRadius: 4, padding: "2px 6px" }}>
                        {ext}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Threshold / Weight Editor */}
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", paddingTop: 8, borderTop: "1px solid #1D293B", flexWrap: "wrap", gap: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <span style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8" }}>Scoring Weight:</span>
              <input
                type="range"
                min={rule.weight < 0 ? -50 : 0}
                max={rule.weight > 1 ? 100 : 1}
                step={rule.weight <= 1 && rule.weight >= 0 ? 0.05 : 1}
                value={rule.weight}
                onChange={(e) => onWeightChange(parseFloat(e.target.value))}
                style={{ width: 100, accentColor: "#398BFF", cursor: "pointer" }}
              />
              <input
                type="number"
                step={rule.weight <= 1 && rule.weight >= 0 ? 0.05 : 1}
                min={-100}
                max={100}
                value={rule.weight}
                onChange={(e) => onWeightChange(parseFloat(e.target.value) || 0)}
                style={{
                  width: 60,
                  height: 28,
                  borderRadius: 4,
                  border: "1px solid #263247",
                  background: "#141C29",
                  color: "#F1F5F9",
                  fontSize: 11,
                  fontFamily: "monospace",
                  fontWeight: 700,
                  textAlign: "center",
                  outline: "none",
                }}
              />
            </div>

            {rule.custom && onDeleteCustom && (
              <button
                type="button"
                onClick={onDeleteCustom}
                style={{
                  background: "transparent",
                  border: "1px solid rgba(240, 100, 100, 0.3)",
                  color: "#F06464",
                  borderRadius: 6,
                  padding: "4px 10px",
                  fontSize: 11,
                  display: "flex",
                  alignItems: "center",
                  gap: 4,
                  cursor: "pointer",
                }}
              >
                <Trash2 style={{ width: 12, height: 12 }} />
                <span>Delete Rule</span>
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function formatRepoDisplay(repo: any): { source: "github" | "local"; displayPath: string } {
  const url = repo.url || "";
  if (url.startsWith("http://") || url.startsWith("https://")) {
    try {
      const parsed = new URL(url);
      const cleanPath = parsed.pathname.replace(/^\//, "").replace(/\.git$/, "");
      return { source: "github", displayPath: `github.com/${cleanPath}` };
    } catch {
      return { source: "github", displayPath: url.replace(/^https?:\/\//, "") };
    }
  }
  // Local filesystem path: sanitize to avoid exposing user home directory
  const normalized = url.replace(/\\/g, "/");
  if (normalized.includes("/storage/repos/")) {
    const sub = normalized.split("/storage/repos/")[1];
    return { source: "local", displayPath: `storage/repos/${sub}` };
  }
  const parts = normalized.split("/").filter(Boolean);
  const folderName = parts[parts.length - 1] || repo.name || "workspace";
  return { source: "local", displayPath: `workspace/${folderName}` };
}

function formatRepoDate(ts?: string | null): string {
  if (!ts) return "Recently";
  try {
    const d = new Date(ts);
    if (isNaN(d.getTime())) return "Recently";
    return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" });
  } catch {
    return "Recently";
  }
}

function isTestFixtureRepo(r: any): boolean {
  const url = (r.url || "").toLowerCase();
  const name = (r.name || "").toLowerCase();
  const path = (r.local_path || "").toLowerCase();
  return (
    url.includes("pytest-of-") ||
    url.includes("appdata/local/temp") ||
    url.includes("appdata\\local\\temp") ||
    url.includes("changeradar_audit_") ||
    url.includes("/tmp/") ||
    url.includes("\\temp\\") ||
    path.includes("pytest-of-") ||
    path.includes("appdata") ||
    name.includes("audit-") ||
    name.includes("det_") ||
    name.includes("click-det") ||
    name.includes("rag-api") ||
    name.includes("rag_storage_test")
  );
}

const SettingsTab = SettingsDashboard;

export function Dashboard() {
  const { user, refreshUser } = useAuth();
  const [activeTab, setActiveTab] = useState<string>("Dashboard");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [globalSearchQuery, setGlobalSearchQuery] = useState("");

  // ── A/B Experiments (preserved for telemetry compatibility) ──────────────
  useABTest(EXPERIMENT_HEADER_LAYOUT);
  useABTest(EXPERIMENT_RISK_DISPLAY);
  const { track: trackAnalysis } = useABTest(EXPERIMENT_ANALYSIS_DISPLAY);
  const { track: trackCTA } = useABTest(EXPERIMENT_ONBOARDING_CTA);

  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isHelpOpen, setIsHelpOpen] = useState(false);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [activeRepoId, setActiveRepoId] = useState<string | null>(null);
  const [repoDropdownOpen, setRepoDropdownOpen] = useState(false);
  const [repoFilterQuery, setRepoFilterQuery] = useState("");
  const repoDropdownRef = useRef<HTMLDivElement>(null);
  const [selectedAnalysisId, setSelectedAnalysisId] = useState<string | null>(null);
  const [repositories, setRepositories] = useState<any[]>([]);
  const [analyses, setAnalyses] = useState<ChangeAnalysisResult[]>([]);
  const [knowledgeGraph, setKnowledgeGraph] = useState<RepoKnowledgeGraph | null>(null);
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);

  const [pullRequests, setPullRequests] = useState<any[]>([]);
  const [branches, setBranches] = useState<any[]>([]);
  const [repoLoading, setRepoLoading] = useState(false);
  const [apiError, setApiError] = useState<string | null>(null);
  const [simBaseBranch, setSimBaseBranch] = useState("HEAD~1");
  const [simHeadBranch, setSimHeadBranch] = useState("HEAD");
  const [simulatingPr, setSimulatingPr] = useState(false);
  const [simulateError, setSimulateError] = useState<string | null>(null);

  // Enterprise Risk Policy Engine State
  const [allPolicies, setAllPolicies] = useState<RiskPolicy[]>([]);
  const [selectedPolicy, setSelectedPolicy] = useState<RiskPolicy | null>(null);
  const [editingRules, setEditingRules] = useState<PolicyRuleConfig[]>([]);
  const [policyCategoryFilter, setPolicyCategoryFilter] = useState("all");
  const [policySearchQuery, setPolicySearchQuery] = useState("");
  const [policySaving, setPolicySaving] = useState(false);
  const [policyMessage, setPolicyMessage] = useState<string | null>(null);

  // Custom Rule Modal State
  const [isAddRuleOpen, setIsAddRuleOpen] = useState(false);
  const [newRuleName, setNewRuleName] = useState("");
  const [newRuleSignal, setNewRuleSignal] = useState("");
  const [newRuleCategory, setNewRuleCategory] = useState("security");
  const [newRuleDesc, setNewRuleDesc] = useState("");
  const [newRuleWeight, setNewRuleWeight] = useState(0.20);
  const [newRuleMarkers, setNewRuleMarkers] = useState("");
  const [newRuleExts, setNewRuleExts] = useState("");
  const [newRuleRec, setNewRuleRec] = useState("");

  // Policy Comparison Modal State
  const [isCompareOpen, setIsCompareOpen] = useState(false);
  const [comparePolicyAId, setComparePolicyAId] = useState<string>("");
  const [comparePolicyBId, setComparePolicyBId] = useState<string>("");
  const [comparisonData, setComparisonData] = useState<PolicyComparisonResult | null>(null);

  // Evidence Explorer Modal State
  const [selectedRuleModal, setSelectedRuleModal] = useState<RiskBreakdownItem | null>(null);

  const fetchPolicies = async () => {
    try {
      const res = await fetch(`${getApiBaseUrl()}/api/v1/risk-policies`);
      if (res.ok) {
        const list: RiskPolicy[] = await res.json();
        if (list && list.length > 0) {
          setAllPolicies(list);
          const active = list.find((p) => p.is_active) || list[0];
          setSelectedPolicy((prev) => (prev && list.some((p) => p.id === prev.id) ? prev : active));
          const rulesToUse =
            active.rules && active.rules.length > 0 ? active.rules : DEFAULT_FALLBACK_RULES;
          setEditingRules((prev) => (prev.length > 0 ? prev : rulesToUse));
          return;
        }
      }
    } catch (err) {
      console.warn("Fetch policies notice:", err);
    }

    // Default fallback if backend returns empty or unreachable
    const fallbackPolicy: RiskPolicy = {
      id: "standard-default-policy",
      name: "Standard ChangeRadar Policy",
      version: "1.0.0",
      description: "Default deterministic multi-factor risk scoring policy matching ImpactEngine weights.",
      is_active: true,
      is_default: true,
      rules: DEFAULT_FALLBACK_RULES,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
    setAllPolicies((prev) => (prev.length > 0 ? prev : [fallbackPolicy]));
    setSelectedPolicy((prev) => prev || fallbackPolicy);
    setEditingRules((prev) => (prev.length > 0 ? prev : DEFAULT_FALLBACK_RULES));
  };

  const fetchDashboardData = async (preferredRepoId?: string) => {
    setLoading(true);
    setApiError(null);
    try {
      const repoData = await fetchRepositories();
      setRepositories(repoData);
      if (preferredRepoId && repoData.some((r) => r.id === preferredRepoId)) {
        setActiveRepoId(preferredRepoId);
      } else if (repoData.length > 0 && (!activeRepoId || !repoData.some((r) => r.id === activeRepoId))) {
        setActiveRepoId(repoData[0].id);
      }
    } catch (err: any) {
      setApiError(err?.message || "Failed to connect to ChangeRadar backend API.");
    } finally {
      setLoading(false);
    }
  };

  const fetchRepoData = async (repoId: string, repoList: any[] = repositories, silent = false, isCancelled?: () => boolean) => {
    if (!silent) {
      setAnalyses(loadStoredAnalyses(repoId));
      setKnowledgeGraph(null);
      setPullRequests([]);
      setBranches([]);
      setSelectedAnalysisId(null);
      setSimulateError(null);
      setRepoLoading(true);
    }

    try {
      const [kg, history] = await Promise.all([
        fetchRepositoryKnowledgeGraph(repoId),
        fetchAnalysisHistory(repoId).catch(() => loadStoredAnalyses(repoId)),
      ]);
      if (isCancelled?.()) return;
      setKnowledgeGraph(kg);
      setAnalyses(history);
      if (history.length > 0 && !selectedAnalysisId) {
        setSelectedAnalysisId(history[0].id);
      }

      const repoObj = repoList.find((r) => r.id === repoId);
      if (repoObj?.branch) {
        setBranches([
          { name: repoObj.branch, is_default: true },
          { name: "HEAD~1", is_default: false },
          { name: "HEAD", is_default: false },
        ]);
      }
    } catch (err: any) {
      if (isCancelled?.()) return;
      setApiError(err?.message || `Failed to load repository data for ${repoId}`);
    } finally {
      if (!silent && !isCancelled?.()) {
        setRepoLoading(false);
      }
    }
  };

  useEffect(() => {
    fetchDashboardData();
    fetchPolicies();
  }, []);

  useEffect(() => {
    if (activeTab === "Risk Policies" && editingRules.length === 0) {
      fetchPolicies();
    }
  }, [activeTab]);

  useEffect(() => {
    if (!activeRepoId) return;
    let cancelled = false;
    fetchRepoData(activeRepoId, repositories, false, () => cancelled);
    return () => {
      cancelled = true;
    };
  }, [activeRepoId]);

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (repoDropdownRef.current && !repoDropdownRef.current.contains(e.target as Node)) {
        setRepoDropdownOpen(false);
      }
    }
    if (repoDropdownOpen) {
      document.addEventListener("mousedown", handleClickOutside);
      return () => document.removeEventListener("mousedown", handleClickOutside);
    }
  }, [repoDropdownOpen]);

  useEffect(() => {
    function handleGlobalKeys(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setRepoDropdownOpen(false);
      }
      const target = e.target as HTMLElement;
      if (target?.tagName === "INPUT" || target?.tagName === "TEXTAREA" || target?.tagName === "SELECT") {
        return;
      }
      if (e.key === "?" || e.key === "F1") {
        e.preventDefault();
        setIsHelpOpen((prev) => !prev);
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        const searchInput = document.getElementById("global-search") as HTMLInputElement | null;
        if (searchInput) {
          searchInput.focus();
          searchInput.select();
        }
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "n") {
        e.preventDefault();
        setIsModalOpen(true);
      }
    }
    window.addEventListener("keydown", handleGlobalKeys);
    return () => window.removeEventListener("keydown", handleGlobalKeys);
  }, []);

  const latestAnalysis =
    (selectedAnalysisId && analyses.find((a) => a.id === selectedAnalysisId)) ||
    (analyses.length > 0 ? analyses[0] : null);
  const healthMetrics = knowledgeGraph?.health_metrics;
  const activeRepo = repositories.find((r) => r.id === activeRepoId);
  const activeBranch = activeRepo?.branch || (latestAnalysis as any)?.branch || null;

  const engineStatus = useMemo(() => {
    if (apiError) {
      return { label: "API Offline", color: "#F06464" };
    }
    if (repoLoading || loading || simulatingPr || activeRepo?.status === "indexing") {
      return { label: "Analyzing...", color: "#398BFF" };
    }
    if (activeRepo?.status === "failed") {
      return { label: "Index Failed", color: "#F06464" };
    }
    if (activeRepo?.status === "indexed" || analyses.length > 0 || knowledgeGraph) {
      return { label: "Engine Ready", color: "#22C58B" };
    }
    if (activeRepo?.status === "pending" || activeRepo?.status === "unindexed") {
      return { label: "Index Pending", color: "#F5B942" };
    }
    if (!activeRepo) {
      return { label: "No Repo Selected", color: "#64748B" };
    }
    return { label: "Engine Ready", color: "#22C58B" };
  }, [apiError, repoLoading, loading, simulatingPr, activeRepo, analyses.length, knowledgeGraph]);

  const filteredAnalyses = useMemo(() => {
    if (!globalSearchQuery.trim()) return analyses;
    const q = globalSearchQuery.toLowerCase();
    return analyses.filter(
      (anl) =>
        anl.id.toLowerCase().includes(q) ||
        anl.trigger.toLowerCase().includes(q) ||
        anl.risk.level.toLowerCase().includes(q) ||
        anl.impacted_modules.some((m) => m.toLowerCase().includes(q)) ||
        anl.changed_files.some((f) => f.toLowerCase().includes(q))
    );
  }, [analyses, globalSearchQuery]);

  const discoveredModules = useMemo(() => {
    const nodes = knowledgeGraph?.nodes || latestAnalysis?.dependency_graph?.nodes || [];
    const modMap = new Map<string, { name: string; files: number; imports: number; kind: string }>();
    nodes.forEach((n) => {
      const path = (n.path || "").replace(/\\/g, "/");
      if (
        path.startsWith(".idea") ||
        path.startsWith(".gradle") ||
        path.startsWith(".git") ||
        path.startsWith(".vscode") ||
        path.startsWith("gradle/")
      ) {
        return;
      }
      const parts = path.split("/").filter(Boolean);
      const modName = n.module || (parts.length > 1 ? parts[0] : n.kind === "module" ? n.label : "root");
      if ([".idea", ".gradle", "gradle", ".git", ".vscode"].includes(modName)) return;
      const existing = modMap.get(modName) || { name: modName, files: 0, imports: 0, kind: n.kind };
      existing.files += 1;
      existing.imports += n.fan_out || 0;
      modMap.set(modName, existing);
    });

    if (latestAnalysis?.impacted_modules) {
      latestAnalysis.impacted_modules.forEach((mod) => {
        if (![".idea", "gradle", ".gradle"].includes(mod) && !modMap.has(mod)) {
          modMap.set(mod, { name: mod, files: 1, imports: 0, kind: "module" });
        }
      });
    }

    return Array.from(modMap.values());
  }, [knowledgeGraph, latestAnalysis]);

  const handleSimulatePr = async () => {
    if (!activeRepoId) return;

    setSimulatingPr(true);
    setSimulateError(null);
    try {
      const result = await runDirectAnalysis({
        repoId: activeRepoId,
        baseCommit: simBaseBranch.trim() || "HEAD~1",
        headCommit: simHeadBranch.trim() || "HEAD",
      });
      const updated = saveStoredAnalysis(activeRepoId, result);
      setAnalyses(updated);
      setSelectedAnalysisId(result.id);
      setActiveTab("Analyses");
    } catch (err: any) {
      setSimulateError(err?.message || "Impact analysis failed. Verify repository is indexed and commit refs are valid.");
    } finally {
      setSimulatingPr(false);
    }
  };

  const handleSelectPolicy = (polId: string) => {
    const target = allPolicies.find((p) => p.id === polId);
    if (target) {
      setSelectedPolicy(target);
      setEditingRules([...target.rules]);
    }
  };

  const handleSaveCurrentPolicy = async () => {
    if (!selectedPolicy) return;
    setPolicySaving(true);
    try {
      const updatedPolicy: RiskPolicy = {
        ...selectedPolicy,
        rules: editingRules,
      };
      const res = await fetch(`${getApiBaseUrl()}/api/v1/risk-policies/${selectedPolicy.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(updatedPolicy),
      });

      if (res.ok) {
        const saved = await res.json();
        setSelectedPolicy(saved);
        setPolicyMessage("Policy rules saved successfully!");
        setTimeout(() => setPolicyMessage(null), 3000);
        await fetchPolicies();
      }
    } catch (err) {
      console.error("Save policy error:", err);
    } finally {
      setPolicySaving(false);
    }
  };

  const handleActivateCurrentPolicy = async () => {
    if (!selectedPolicy) return;
    try {
      const res = await fetch(`${getApiBaseUrl()}/api/v1/risk-policies/${selectedPolicy.id}/activate`, {
        method: "PUT",
      });
      if (res.ok) {
        const activated = await res.json();
        setSelectedPolicy(activated);
        setPolicyMessage(`Policy "${activated.name}" (${activated.version}) is now active!`);
        setTimeout(() => setPolicyMessage(null), 3000);
        await fetchPolicies();
      }
    } catch (err) {
      console.error("Activate policy error:", err);
    }
  };

  const handleCloneNewVersion = async () => {
    if (!selectedPolicy) return;
    try {
      const parts = selectedPolicy.version.split(".");
      const major = parseInt(parts[0] || "1");
      const minor = parseInt(parts[1] || "0") + 1;
      const newVer = `${major}.${minor}.0`;

      const res = await fetch(`${getApiBaseUrl()}/api/v1/risk-policies`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: `${selectedPolicy.name} (${newVer})`,
          version: newVer,
          description: `Cloned version from ${selectedPolicy.version}`,
          clone_from_id: selectedPolicy.id,
        }),
      });

      if (res.ok) {
        const cloned: RiskPolicy = await res.json();
        await fetchPolicies();
        setSelectedPolicy(cloned);
        setEditingRules(cloned.rules);
        setPolicyMessage(`Created new policy version ${newVer}!`);
        setTimeout(() => setPolicyMessage(null), 3000);
      }
    } catch (err) {
      console.error("Clone version error:", err);
    }
  };

  const handleAddCustomRuleSubmit = () => {
    if (!newRuleName || !newRuleSignal) return;

    const customRule: PolicyRuleConfig = {
      signal: newRuleSignal.trim().toLowerCase().replace(/\s+/g, "_"),
      name: newRuleName.trim(),
      category: newRuleCategory as PolicyRuleConfig["category"],
      description: newRuleDesc || "Custom organization risk rule.",
      weight: parseFloat(newRuleWeight.toString()) || 0.2,
      enabled: true,
      threshold: "1 file",
      recommendation: newRuleRec || "Verify custom compliance requirements.",
      path_markers: newRuleMarkers ? newRuleMarkers.split(",").map((s) => s.trim()).filter(Boolean) : [],
      extensions: newRuleExts ? newRuleExts.split(",").map((s) => s.trim()).filter(Boolean) : [],
      custom: true,
    };

    setEditingRules([customRule, ...editingRules]);
    setIsAddRuleOpen(false);
    setNewRuleName("");
    setNewRuleSignal("");
    setNewRuleDesc("");
    setNewRuleMarkers("");
    setNewRuleExts("");
    setNewRuleRec("");
  };

  const handleExportPolicyJson = () => {
    if (!selectedPolicy) return;
    const policyToExport = { ...selectedPolicy, rules: editingRules };
    const dataStr = "data:text/json;charset=utf-8," + encodeURIComponent(JSON.stringify(policyToExport, null, 2));
    const downloadAnchor = document.createElement("a");
    downloadAnchor.setAttribute("href", dataStr);
    downloadAnchor.setAttribute("download", `risk-policy-${selectedPolicy.version}.json`);
    document.body.appendChild(downloadAnchor);
    downloadAnchor.click();
    downloadAnchor.remove();
  };

  const handleImportPolicyJson = (e: React.ChangeEvent<HTMLInputElement>) => {
    const fileReader = new FileReader();
    if (e.target.files && e.target.files[0]) {
      fileReader.readAsText(e.target.files[0], "UTF-8");
      fileReader.onload = async (event) => {
        try {
          const parsed = JSON.parse(event.target?.result as string);
          const res = await fetch(`${getApiBaseUrl()}/api/v1/risk-policies/import`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(parsed),
          });
          if (res.ok) {
            const imported: RiskPolicy = await res.json();
            await fetchPolicies();
            setSelectedPolicy(imported);
            setEditingRules(imported.rules);
            setPolicyMessage(`Successfully imported policy "${imported.name}"!`);
            setTimeout(() => setPolicyMessage(null), 3000);
          }
        } catch {
          alert("Invalid Risk Policy JSON format");
        }
      };
    }
  };

  const handleCompareSubmit = async () => {
    if (!comparePolicyAId || !comparePolicyBId) return;
    try {
      const res = await fetch(
        `${getApiBaseUrl()}/api/v1/risk-policies/compare?policy_a=${comparePolicyAId}&policy_b=${comparePolicyBId}`
      );
      if (res.ok) {
        setComparisonData(await res.json());
      }
    } catch (err) {
      console.error("Compare policies error:", err);
    }
  };

  useEffect(() => {
    if (latestAnalysis && !latestAnalysis.ai_report && activeJobId) {
      const interval = setInterval(() => {
        if (activeRepoId) fetchRepoData(activeRepoId, repositories, true);
      }, 3000);
      return () => clearInterval(interval);
    }
  }, [latestAnalysis?.id, latestAnalysis?.ai_report, activeRepoId, activeJobId]);

  const handleCopyReport = () => {
    if (latestAnalysis?.ai_report) {
      navigator.clipboard.writeText(latestAnalysis.ai_report);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const handleDeleteActiveRepo = async () => {
    if (!activeRepoId) return;
    const repoName = activeRepo?.name || activeRepoId;
    if (
      !window.confirm(
        `Are you sure you want to delete repository "${repoName}"?\n\nAll saved analyses and knowledge graph data for this repository will be permanently deleted.`
      )
    ) {
      return;
    }

    try {
      await deleteRepositoryById(activeRepoId);
      const remaining = repositories.filter((r) => r.id !== activeRepoId);
      setRepositories(remaining);
      setActiveRepoId(remaining.length > 0 ? remaining[0].id : null);
      setAnalyses([]);
      setKnowledgeGraph(null);
      setApiError(null);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to delete repository.";
      setApiError(msg);
      console.error("Delete repository error:", err);
    }
  };

  const handleDeleteAnalysis = async (analysisId: string) => {
    if (!window.confirm("Are you sure you want to delete this analysis run?")) return;
    if (!activeRepoId) return;
    try {
      await deleteAnalysisJob(analysisId).catch(() => {});
      removeStoredAnalysis(activeRepoId, analysisId);
      setAnalyses((prev) => prev.filter((a) => a.id !== analysisId));
      if (selectedAnalysisId === analysisId) setSelectedAnalysisId(null);
    } catch (err) {
      console.error("Delete analysis error:", err);
    }
  };

  const openNewAnalysisModal = (location = "cta") => {
    setIsModalOpen(true);
    trackCTA("cta_click", { location });
  };

  const openInvestigation = async (analysisId: string) => {
    setSelectedAnalysisId(analysisId);
    setActiveTab("Analyses");
    trackAnalysis("card_click", { analysisId });
    const existing = analyses.find((a) => a.id === analysisId) as EnrichedAnalysisResult | undefined;
    if (existing && !existing.raw_report && activeRepoId) {
      try {
        const full = await fetchAnalysisReport(analysisId);
        saveStoredAnalysis(activeRepoId, full);
        setAnalyses((prev) => prev.map((a) => (a.id === analysisId ? full : a)));
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Failed to load persisted analysis report.";
        setApiError(msg);
      }
    }
  };

  // Nav groupings for section labels
  const navSections = [
    {
      label: "WORKSPACE",
      items: navItems.filter((n) => ["Dashboard", "Analyses"].includes(n.label)),
    },
    {
      label: "REPORTS",
      items: navItems.filter((n) =>
        ["Pull Requests", "Modules", "Dependencies", "Security", "Risk Policies", "Architecture Insights"].includes(n.label)
      ),
    },
    {
      label: "SETTINGS",
      items: navItems.filter((n) => ["Settings"].includes(n.label)),
    },
  ];

  const activeRepoName = activeRepo?.name || (repositories.length > 0 ? repositories[0]?.name : null);

  const selectableRepos = useMemo(() => {
    const list = repositories.filter((r) => !isTestFixtureRepo(r));
    if (!repoFilterQuery.trim()) return list;
    const q = repoFilterQuery.toLowerCase();
    return list.filter(
      (r) => (r.name || "").toLowerCase().includes(q) || (r.branch || "").toLowerCase().includes(q)
    );
  }, [repositories, repoFilterQuery]);

  const sidebarContent = (
    <>
      {/* Logo area */}
      <div className="p-3.5 pb-3 border-b border-border">
        <div className="flex items-center gap-2.5 mb-3 px-1">
          <div className="w-7 h-7 rounded-lg bg-cr-accent/15 border border-cr-accent/30 flex items-center justify-center shrink-0 shadow-sm">
            <Radar className="w-4 h-4 text-cr-accent" />
          </div>
          <div className="min-w-0">
            <span className="text-sm font-semibold text-slate-100 tracking-tight block leading-tight">ChangeRadar</span>
            <span className="text-[10px] font-mono text-muted-foreground uppercase tracking-wider block">Impact Intelligence</span>
          </div>
        </div>

        {/* Repo selector */}
        <div ref={repoDropdownRef} className="relative">
          <button
            type="button"
            onClick={() => {
              if (repositories.length === 0) {
                setIsModalOpen(true);
              } else {
                setRepoDropdownOpen((prev) => !prev);
              }
            }}
            className={cn(
              "flex items-center gap-2 w-full bg-cr-surface hover:bg-cr-surface-2 border rounded-md px-2.5 py-1.5 text-left cursor-pointer transition-all shadow-sm",
              repoDropdownOpen ? "border-cr-accent/60 ring-1 ring-cr-accent/30" : "border-border/80 hover:border-cr-accent/40"
            )}
            title="Switch repository"
            aria-label="Select repository"
            aria-expanded={repoDropdownOpen}
          >
            <FolderCode className="w-3.5 h-3.5 text-cr-accent shrink-0" />
            <div className="flex-1 min-w-0">
              <div className="text-xs font-medium text-slate-200 truncate">
                {activeRepoName || "No Repository"}
              </div>
              {activeRepo?.branch && (
                <div className="text-[10px] font-mono text-muted-foreground truncate flex items-center gap-0.5">
                  <GitBranch className="w-2.5 h-2.5" />
                  <span>{activeRepo.branch}</span>
                </div>
              )}
            </div>
            <ChevronDown
              className={cn(
                "w-3.5 h-3.5 text-muted-foreground shrink-0 transition-transform duration-150",
                repoDropdownOpen && "rotate-180"
              )}
            />
          </button>

          {/* Repo Dropdown Popover */}
          {repoDropdownOpen && (
            <div className="absolute left-0 right-0 top-full mt-1.5 z-50 bg-[#141C29] border border-border rounded-lg shadow-2xl overflow-hidden cr-animate-in">
              {repositories.length > 3 && (
                <div className="p-1.5 border-b border-border/80">
                  <div className="flex items-center gap-1.5 px-2 py-1 bg-cr-bg border border-border/60 rounded text-xs">
                    <Search className="w-3 h-3 text-muted-foreground shrink-0" />
                    <input
                      type="text"
                      placeholder="Filter repositories..."
                      value={repoFilterQuery}
                      onChange={(e) => setRepoFilterQuery(e.target.value)}
                      className="w-full bg-transparent border-none outline-none text-xs text-foreground placeholder:text-muted-foreground"
                    />
                    {repoFilterQuery && (
                      <button
                        type="button"
                        onClick={() => setRepoFilterQuery("")}
                        className="text-muted-foreground hover:text-foreground"
                        aria-label="Clear repository filter"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    )}
                  </div>
                </div>
              )}

              <div className="max-h-56 overflow-y-auto p-1 space-y-0.5">
                {selectableRepos.length === 0 ? (
                  <div className="p-3 text-center text-xs text-muted-foreground">
                    No repositories found
                  </div>
                ) : (
                  selectableRepos.map((repo) => {
                    const isSelected = repo.id === activeRepoId;
                    return (
                      <button
                        key={repo.id}
                        type="button"
                        onClick={() => {
                          setActiveRepoId(repo.id);
                          setRepoDropdownOpen(false);
                          setRepoFilterQuery("");
                        }}
                        className={cn(
                          "flex items-center justify-between w-full px-2.5 py-1.5 rounded-md text-xs text-left transition-colors",
                          isSelected
                            ? "bg-cr-accent/15 text-cr-accent font-medium"
                            : "text-slate-300 hover:bg-white/5 hover:text-white"
                        )}
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <FolderCode
                            className={cn(
                              "w-3.5 h-3.5 shrink-0",
                              isSelected ? "text-cr-accent" : "text-muted-foreground"
                            )}
                          />
                          <div className="truncate">
                            <span className="truncate block font-medium">{repo.name}</span>
                            {repo.branch && (
                              <span className="text-[10px] text-muted-foreground font-mono flex items-center gap-0.5">
                                <GitBranch className="w-2.5 h-2.5 inline" /> {repo.branch}
                              </span>
                            )}
                          </div>
                        </div>
                        {isSelected && <Check className="w-3.5 h-3.5 text-cr-accent shrink-0 ml-2" />}
                      </button>
                    );
                  })
                )}
              </div>

              <div className="p-1 border-t border-border/80">
                <button
                  type="button"
                  onClick={() => {
                    setRepoDropdownOpen(false);
                    setIsModalOpen(true);
                  }}
                  className="flex items-center gap-2 w-full px-2.5 py-1.5 rounded-md text-xs text-cr-accent hover:bg-cr-accent/10 transition-colors font-medium"
                >
                  <Plus className="w-3.5 h-3.5 shrink-0" />
                  <span>Connect / Index New...</span>
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Navigation */}
      <nav className="flex-1 p-2 space-y-3 overflow-y-auto">
        {navSections.map((section) => (
          <div key={section.label} className="space-y-0.5">
            <div className="text-[10px] font-semibold text-muted-foreground tracking-wider uppercase px-2 py-1 select-none">
              {section.label}
            </div>
            {section.items.map((item) => {
              const Icon = item.icon;
              const isActive = activeTab === item.label;
              return (
                <button
                  key={item.label}
                  type="button"
                  className={cn("cr-nav-item", isActive && "active")}
                  onClick={() => {
                    setActiveTab(item.label);
                    setMobileNavOpen(false);
                  }}
                >
                  <Icon className="w-3.5 h-3.5 shrink-0" />
                  <span className="truncate">{item.display}</span>
                </button>
              );
            })}
          </div>
        ))}
      </nav>

      {/* Bottom area: user + repo management */}
      <div className="p-3 border-t border-border">
        {activeRepoId && (
          <button
            type="button"
            onClick={handleDeleteActiveRepo}
            title="Delete this repository & its saved analyses"
            className="flex items-center gap-2 w-full px-2.5 py-1.5 rounded-md text-xs text-muted-foreground hover:text-cr-critical hover:bg-cr-critical/10 transition-colors mb-2"
            aria-label="Delete active repository"
          >
            <Trash2 className="w-3.5 h-3.5 shrink-0" />
            <span>Delete repository</span>
          </button>
        )}
        <UserMenu />
      </div>
    </>
  );

  return (
    <main className="flex min-h-screen flex-col text-sm lg:grid lg:grid-cols-[220px_1fr]">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex lg:flex-col w-[220px] min-w-[220px] bg-[#0F1520] border-r border-border h-screen sticky top-0">
        {sidebarContent}
      </aside>

      {/* Mobile Nav Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/65 backdrop-blur-sm"
            onClick={() => setMobileNavOpen(false)}
          />
          <aside className="relative z-10 flex flex-col w-[220px] bg-[#0F1520] border-r border-border h-full shadow-2xl">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <section className="min-w-0 flex flex-col">
        <header className="h-[52px] bg-[#0B0F17]/95 backdrop-blur-md border-b border-border flex items-center px-4 gap-3 shrink-0 sticky top-0 z-30">
          {/* Mobile menu button */}
          <button
            type="button"
            className="lg:hidden p-1.5 rounded-md text-muted-foreground hover:text-foreground hover:bg-white/5 transition-colors shrink-0"
            onClick={() => setMobileNavOpen(true)}
            aria-label="Open navigation"
          >
            <Menu className="w-4 h-4" />
          </button>

          {/* Active context / breadcrumb */}
          <div className="hidden md:flex items-center gap-2 text-xs text-muted-foreground mr-1 min-w-0">
            <span className="font-semibold text-foreground tracking-tight truncate max-w-[180px]" title={activeRepoName}>
              {activeRepoName || "ChangeRadar"}
            </span>
            {activeRepo?.branch && (
              <span className="inline-flex items-center gap-1 font-mono text-[11px] bg-white/[0.04] border border-border/80 px-1.5 py-0.5 rounded text-slate-300">
                <GitBranch className="w-3 h-3 text-cr-accent" />
                {activeRepo.branch}
              </span>
            )}
          </div>

          {/* Global Search Bar */}
          <div className="hidden sm:block flex-1 max-w-[320px] min-w-[160px]">
            <div className="relative flex items-center h-8 bg-[#141C29] border border-[#263247] focus-within:border-cr-accent/60 focus-within:ring-1 focus-within:ring-cr-accent/30 rounded-md px-3 transition-all">
              <input
                id="global-search"
                type="search"
                placeholder="Search analyses..."
                value={globalSearchQuery}
                onChange={(e) => setGlobalSearchQuery(e.target.value)}
                className="w-full bg-transparent border-none outline-none text-xs text-[#F1F5F9] placeholder:text-[#64748B]"
                aria-label="Search analyses"
              />
              {globalSearchQuery && (
                <button
                  type="button"
                  onClick={() => setGlobalSearchQuery("")}
                  className="text-[#64748B] hover:text-[#F1F5F9] p-0.5 ml-1 transition-colors"
                  aria-label="Clear search"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>

          {/* Spacer */}
          <div className="flex-1" />

          {/* Right actions */}
          <div className="flex items-center gap-2">
            {latestAnalysis && activeRepoId && (
              <ExportButton
                analysisId={latestAnalysis.id}
                repositoryId={activeRepoId}
                repositoryName={activeRepo?.name}
              />
            )}

            <NotificationsPopover
              activeRepoId={activeRepoId}
              latestAnalysis={latestAnalysis}
              healthMetrics={healthMetrics}
              activeJobId={activeJobId}
              onNavigateTab={(tab) => setActiveTab(tab)}
              onOpenScanModal={() => setIsModalOpen(true)}
            />

            <button
              type="button"
              aria-label="Help & Documentation Notes"
              onClick={() => setIsHelpOpen(true)}
              title="ChangeRadar Documentation & Shortcuts (? / F1)"
              className="p-1.5 rounded-md text-muted-foreground hover:text-foreground hover:bg-white/5 transition-colors"
            >
              <CircleHelp className="w-4 h-4" />
            </button>

            <UserMenu />

            {/* New Analysis button */}
            <button
              type="button"
              onClick={() => openNewAnalysisModal("topbar")}
              className="flex items-center gap-1.5 h-8 px-3 rounded-md text-xs font-semibold bg-cr-accent hover:bg-cr-accent-hover text-white shadow-sm active:scale-[0.98] transition-all shrink-0"
            >
              <Plus className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">New Analysis</span>
              <span className="sm:hidden">New</span>
            </button>
          </div>
        </header>

        <div className="p-4 sm:p-5 space-y-5 flex-1">
          {activeJobId && (
            <JobProgressBanner
              jobId={activeJobId}
              onJobComplete={() => {
                if (activeRepoId) fetchRepoData(activeRepoId, repositories, true);
                refreshUser();
              }}
            />
          )}

          {apiError && (
            <div className="rounded-lg border border-destructive/40 bg-destructive/10 px-3.5 py-2.5 flex items-center justify-between gap-3 text-xs text-destructive">
              <span className="font-medium">{apiError}</span>
              <button
                type="button"
                onClick={() => setApiError(null)}
                className="shrink-0 underline hover:opacity-80"
              >
                Dismiss
              </button>
            </div>
          )}

          {repoLoading && (
            <div className="rounded-lg border border-primary/30 bg-primary/5 p-3.5 space-y-2">
              <div className="flex items-center gap-2 text-xs text-primary font-medium">
                <RefreshCcw className="size-3.5 animate-spin shrink-0" />
                <span>
                  Loading workspace context for <strong className="font-mono">{activeRepo?.name || activeRepoId}</strong>…
                </span>
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div className="h-3 cr-skeleton" />
                <div className="h-3 cr-skeleton" />
                <div className="h-3 cr-skeleton" />
              </div>
            </div>
          )}

          {/* ============================================================== */}
          {/* TAB 1: RADAR (DASHBOARD)                                       */}
          {/* ============================================================== */}
          {activeTab === "Dashboard" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }} className="cr-animate-in">

              {/* ── EMPTY STATE: No repository connected ── */}
              {!activeRepo && !repoLoading && (
                <div style={{
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  justifyContent: "center",
                  minHeight: 340,
                  background: "#141C29",
                  border: "1px solid #263247",
                  borderRadius: 8,
                  padding: 40,
                  textAlign: "center",
                  gap: 16,
                }}>
                  <div style={{
                    width: 52,
                    height: 52,
                    borderRadius: 12,
                    background: "rgba(57,139,255,0.12)",
                    border: "1px solid rgba(57,139,255,0.25)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                  }}>
                    <Radar style={{ width: 24, height: 24, color: "#398BFF" }} />
                  </div>
                  <div>
                    <div style={{ fontSize: 18, fontWeight: 700, color: "#F1F5F9", marginBottom: 6 }}>
                      Connect a Repository
                    </div>
                    <div style={{ fontSize: 13, color: "#94A3B8", maxWidth: 380, lineHeight: 1.5 }}>
                      Connect and index a repository to begin automated risk intelligence, architectural change detection, and dependency blast radius calculations.
                    </div>
                  </div>
                  <button
                    onClick={() => setIsModalOpen(true)}
                    style={{
                      background: "#398BFF",
                      color: "#FFFFFF",
                      border: "none",
                      borderRadius: 6,
                      fontSize: 13,
                      fontWeight: 500,
                      padding: "8px 18px",
                      cursor: "pointer",
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                    }}
                  >
                    <FolderCode style={{ width: 14, height: 14 }} /> Connect Repository
                  </button>
                </div>
              )}

              {activeRepo && (() => {
                const getRiskColor = (lvl?: string) => {
                  const l = (lvl || "").toLowerCase();
                  if (l === "critical") return "#F06464";
                  if (l === "high") return "#F97316";
                  if (l === "medium") return "#F5B942";
                  if (l === "low") return "#22C58B";
                  return "#94A3B8";
                };

                const filesIndexed = healthMetrics?.total_files ?? (knowledgeGraph as any)?.total_files ?? activeRepo?.indexed_files ?? "—";
                const symbolsIndexed = (knowledgeGraph as any)?.total_symbols ?? healthMetrics?.total_functions ?? "—";

                const lastIndexedStr = (() => {
                  const ts = knowledgeGraph?.created_at || (activeRepo as any)?.updated_at || (activeRepo as any)?.created_at;
                  if (!ts) return "Not yet indexed";
                  const diffMs = Date.now() - new Date(ts).getTime();
                  if (isNaN(diffMs) || diffMs < 0) return "Recently indexed";
                  const mins = Math.floor(diffMs / 60000);
                  if (mins < 1) return "Last indexed just now";
                  if (mins < 60) return `Last indexed ${mins} minute${mins === 1 ? "" : "s"} ago`;
                  const hours = Math.floor(mins / 60);
                  if (hours < 24) return `Last indexed ${hours} hour${hours === 1 ? "" : "s"} ago`;
                  const days = Math.floor(hours / 24);
                  return `Last indexed ${days} day${days === 1 ? "" : "s"} ago`;
                })();

                const circDepsCount = Array.isArray(healthMetrics?.circular_dependencies)
                  ? healthMetrics.circular_dependencies.length
                  : typeof (healthMetrics as any)?.circular_dependencies === "number"
                  ? (healthMetrics as any).circular_dependencies
                  : (healthMetrics as any)?.circular_dependency_count ?? 0;

                const deadCodeDisplay = (healthMetrics as any)?.dead_code_ratio != null
                  ? `${Math.round((healthMetrics as any).dead_code_ratio * 100)}%`
                  : healthMetrics?.dead_code_symbols?.length
                  ? `${healthMetrics.dead_code_symbols.length} symbols`
                  : "—";

                const avgCompDisplay = (healthMetrics as any)?.avg_complexity != null
                  ? Number((healthMetrics as any).avg_complexity).toFixed(1)
                  : "—";

                return (
                  <>
                    {/* ── 1. PAGE HEADER SECTION ── */}
                    <div style={{
                      background: "#141C29",
                      border: "1px solid #263247",
                      borderRadius: 8,
                      padding: "16px 20px",
                      display: "flex",
                      flexWrap: "wrap",
                      alignItems: "flex-start",
                      justifyContent: "space-between",
                      gap: 16,
                    }}>
                      <div style={{ display: "flex", flexDirection: "column", gap: 6, minWidth: 0 }}>
                        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
                          <span style={{
                            fontSize: 22,
                            fontWeight: 700,
                            color: "#F1F5F9",
                            fontFamily: "monospace",
                            letterSpacing: "-0.02em",
                            lineHeight: 1.2,
                          }}>
                            {activeRepo.owner && activeRepo.owner !== "local"
                              ? `${activeRepo.owner}/${activeRepo.name}`
                              : activeRepo.name}
                          </span>
                          {activeRepo.branch && (
                            <span style={{
                              background: "rgba(57,139,255,0.12)",
                              color: "#398BFF",
                              border: "1px solid rgba(57,139,255,0.25)",
                              borderRadius: 4,
                              fontSize: 11,
                              fontWeight: 600,
                              padding: "2px 8px",
                              fontFamily: "monospace",
                            }}>
                              {activeRepo.branch}
                            </span>
                          )}
                          {activeRepo.language && (
                            <span style={{
                              background: "rgba(148,163,184,0.1)",
                              color: "#94A3B8",
                              border: "1px solid #263247",
                              borderRadius: 4,
                              fontSize: 11,
                              padding: "2px 8px",
                            }}>
                              {activeRepo.language}
                            </span>
                          )}
                        </div>
                        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, fontSize: 12, color: "#64748B" }}>
                          <span>{lastIndexedStr}</span>
                          <span style={{ color: "#263247" }}>•</span>
                          <span>{filesIndexed} files indexed</span>
                          <span style={{ color: "#263247" }}>•</span>
                          <span>{symbolsIndexed} symbols</span>
                        </div>
                      </div>

                      <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
                        <button
                          onClick={() => fetchDashboardData()}
                          disabled={loading}
                          title="Refresh repository state"
                          style={{
                            background: "transparent",
                            border: "1px solid #263247",
                            color: "#94A3B8",
                            borderRadius: 6,
                            width: 32,
                            height: 32,
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "center",
                            cursor: "pointer",
                          }}
                        >
                          <RefreshCcw style={{ width: 14, height: 14 }} className={loading ? "animate-spin" : ""} />
                        </button>
                        <button
                          onClick={() => openNewAnalysisModal("dashboard_header")}
                          style={{
                            background: "transparent",
                            border: "1px solid #263247",
                            color: "#94A3B8",
                            borderRadius: 6,
                            fontSize: 13,
                            fontWeight: 500,
                            padding: "6px 14px",
                            cursor: "pointer",
                            display: "flex",
                            alignItems: "center",
                            gap: 6,
                          }}
                        >
                          <Activity style={{ width: 13, height: 13 }} /> Index Repository
                        </button>
                        <button
                          onClick={() => openNewAnalysisModal("dashboard_run")}
                          style={{
                            background: "#398BFF",
                            color: "#FFFFFF",
                            border: "none",
                            borderRadius: 6,
                            fontSize: 13,
                            fontWeight: 500,
                            padding: "6px 14px",
                            cursor: "pointer",
                            display: "flex",
                            alignItems: "center",
                            gap: 6,
                          }}
                        >
                          <Play style={{ width: 13, height: 13 }} /> Run Analysis
                        </button>
                      </div>
                    </div>

                    {/* ── 2. TOP METRICS ROW (4 balanced cards with status indicators) ── */}
                    <div className="grid grid-cols-2 md:grid-cols-2 xl:grid-cols-4 gap-3.5">
                      {/* Metric 1: Total Files Indexed */}
                      <div style={{
                        background: "#141C29",
                        border: "1px solid #263247",
                        borderRadius: 8,
                        padding: "16px 18px",
                        display: "flex",
                        flexDirection: "column",
                        justifyContent: "space-between",
                        minHeight: 104,
                        boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                        transition: "border-color 0.15s ease",
                      }}>
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <FileCode style={{ width: 14, height: 14, color: "#398BFF" }} />
                            <span style={{ fontSize: 11, fontWeight: 600, color: "#94A3B8", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                              Total Files Indexed
                            </span>
                          </div>
                          <span style={{
                            fontSize: 10,
                            fontWeight: 600,
                            padding: "2px 6px",
                            borderRadius: 4,
                            fontFamily: "monospace",
                            whiteSpace: "nowrap",
                            background: filesIndexed !== "—" && Number(filesIndexed) > 0 ? "rgba(34,197,139,0.12)" : "rgba(148,163,184,0.1)",
                            color: filesIndexed !== "—" && Number(filesIndexed) > 0 ? "#22C58B" : "#94A3B8",
                            border: filesIndexed !== "—" && Number(filesIndexed) > 0 ? "1px solid rgba(34,197,139,0.25)" : "1px solid #263247",
                          }}>
                            {filesIndexed !== "—" && Number(filesIndexed) > 0 ? "AST Ready" : "Pending Index"}
                          </span>
                        </div>
                        <div style={{
                          fontSize: 24,
                          fontWeight: 700,
                          color: "#FFFFFF",
                          fontFamily: "var(--font-mono, monospace)",
                          lineHeight: 1.2,
                        }}>
                          {filesIndexed}
                        </div>
                      </div>

                      {/* Metric 2: Indexed Symbols */}
                      <div style={{
                        background: "#141C29",
                        border: "1px solid #263247",
                        borderRadius: 8,
                        padding: "16px 18px",
                        display: "flex",
                        flexDirection: "column",
                        justifyContent: "space-between",
                        minHeight: 104,
                        boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                        transition: "border-color 0.15s ease",
                      }}>
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <Layers style={{ width: 14, height: 14, color: "#398BFF" }} />
                            <span style={{ fontSize: 11, fontWeight: 600, color: "#94A3B8", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                              Indexed Symbols
                            </span>
                          </div>
                          <span style={{
                            fontSize: 10,
                            fontWeight: 600,
                            padding: "2px 6px",
                            borderRadius: 4,
                            fontFamily: "monospace",
                            whiteSpace: "nowrap",
                            background: symbolsIndexed !== "—" && Number(symbolsIndexed) > 0 ? "rgba(57,139,255,0.12)" : "rgba(148,163,184,0.1)",
                            color: symbolsIndexed !== "—" && Number(symbolsIndexed) > 0 ? "#398BFF" : "#94A3B8",
                            border: symbolsIndexed !== "—" && Number(symbolsIndexed) > 0 ? "1px solid rgba(57,139,255,0.25)" : "1px solid #263247",
                          }}>
                            {symbolsIndexed !== "—" && Number(symbolsIndexed) > 0 ? "Graph Ready" : "Pending"}
                          </span>
                        </div>
                        <div style={{
                          fontSize: 24,
                          fontWeight: 700,
                          color: "#FFFFFF",
                          fontFamily: "var(--font-mono, monospace)",
                          lineHeight: 1.2,
                        }}>
                          {symbolsIndexed}
                        </div>
                      </div>

                      {/* Metric 3: Total Analyses Run */}
                      <div style={{
                        background: "#141C29",
                        border: "1px solid #263247",
                        borderRadius: 8,
                        padding: "16px 18px",
                        display: "flex",
                        flexDirection: "column",
                        justifyContent: "space-between",
                        minHeight: 104,
                        boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                        transition: "border-color 0.15s ease",
                      }}>
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <Activity style={{ width: 14, height: 14, color: "#398BFF" }} />
                            <span style={{ fontSize: 11, fontWeight: 600, color: "#94A3B8", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                              Total Analyses Run
                            </span>
                          </div>
                          <span style={{
                            fontSize: 10,
                            fontWeight: 600,
                            padding: "2px 6px",
                            borderRadius: 4,
                            fontFamily: "monospace",
                            whiteSpace: "nowrap",
                            background: analyses.length > 0 ? "rgba(57,139,255,0.12)" : "rgba(148,163,184,0.1)",
                            color: analyses.length > 0 ? "#398BFF" : "#94A3B8",
                            border: analyses.length > 0 ? "1px solid rgba(57,139,255,0.25)" : "1px solid #263247",
                          }}>
                            {analyses.length > 0 ? `${analyses.length} Recorded` : "Zero Runs"}
                          </span>
                        </div>
                        <div style={{
                          fontSize: 24,
                          fontWeight: 700,
                          color: "#FFFFFF",
                          fontFamily: "var(--font-mono, monospace)",
                          lineHeight: 1.2,
                        }}>
                          {analyses.length}
                        </div>
                      </div>

                      {/* Metric 4: Latest Risk Score */}
                      <div style={{
                        background: "#141C29",
                        border: "1px solid #263247",
                        borderRadius: 8,
                        padding: "16px 18px",
                        display: "flex",
                        flexDirection: "column",
                        justifyContent: "space-between",
                        minHeight: 104,
                        boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                        transition: "border-color 0.15s ease",
                      }}>
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <ShieldCheck style={{ width: 14, height: 14, color: latestAnalysis ? getRiskColor(latestAnalysis.risk?.level) : "#94A3B8" }} />
                            <span style={{ fontSize: 11, fontWeight: 600, color: "#94A3B8", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                              Latest Risk Score
                            </span>
                          </div>
                          {latestAnalysis?.risk?.score != null ? (
                            <span style={{
                              fontSize: 10,
                              fontWeight: 700,
                              padding: "2px 6px",
                              borderRadius: 4,
                              fontFamily: "monospace",
                              textTransform: "uppercase",
                              whiteSpace: "nowrap",
                              background: `${getRiskColor(latestAnalysis.risk?.level)}18`,
                              color: getRiskColor(latestAnalysis.risk?.level),
                              border: `1px solid ${getRiskColor(latestAnalysis.risk?.level)}40`,
                            }}>
                              {(latestAnalysis.risk?.level || "LOW").toUpperCase()}
                            </span>
                          ) : (
                            <span style={{
                              fontSize: 10,
                              fontWeight: 600,
                              padding: "2px 6px",
                              borderRadius: 4,
                              fontFamily: "monospace",
                              whiteSpace: "nowrap",
                              background: "rgba(148,163,184,0.1)",
                              color: "#94A3B8",
                              border: "1px solid #263247",
                            }}>
                              Not Evaluated
                            </span>
                          )}
                        </div>
                        <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                          <div style={{
                            fontSize: 24,
                            fontWeight: 700,
                            color: latestAnalysis?.risk?.score != null ? getRiskColor(latestAnalysis.risk?.level) : "#64748B",
                            fontFamily: "var(--font-mono, monospace)",
                            lineHeight: 1.2,
                          }}>
                            {latestAnalysis?.risk?.score != null ? Math.round(latestAnalysis.risk.score) : "—"}
                          </div>
                          {latestAnalysis?.risk?.score != null ? (
                            <span style={{ fontSize: 11, color: "#64748B" }}>/ 100</span>
                          ) : (
                            <span style={{ fontSize: 11, color: "#64748B" }}>Not Analyzed</span>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* ── 3. MAIN DASHBOARD CONTENT AREA ── */}
                    {analyses.length === 0 ? (
                      /* ZERO-ANALYSIS LAUNCHPAD */
                      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
                        {/* Launchpad Header */}
                        <div style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          padding: "2px 4px",
                        }}>
                          <div>
                            <div style={{
                              fontSize: 13,
                              fontWeight: 600,
                              color: "#F1F5F9",
                              textTransform: "uppercase",
                              letterSpacing: "0.07em",
                              display: "flex",
                              alignItems: "center",
                              gap: 8,
                            }}>
                              <Radar style={{ width: 15, height: 15, color: "#398BFF" }} />
                              Repository Launchpad
                            </div>
                            <div style={{ fontSize: 12, color: "#64748B", marginTop: 2 }}>
                              Repository index is complete. Choose an action below to start change analysis or inspect system architecture.
                            </div>
                          </div>
                          <div style={{
                            display: "flex",
                            alignItems: "center",
                            gap: 6,
                            fontSize: 11,
                            color: "#22C58B",
                            background: "rgba(34,197,139,0.1)",
                            border: "1px solid rgba(34,197,139,0.25)",
                            padding: "3px 10px",
                            borderRadius: 99,
                            fontWeight: 600,
                          }}>
                            <span style={{ width: 6, height: 6, borderRadius: "50%", background: "#22C58B" }} />
                            Ready for Analysis
                          </div>
                        </div>

                        {/* 3 Action Launchpad Cards Grid */}
                        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14 }}>
                          {/* Action 1: Repository Overview */}
                          <div style={{
                            background: "#141C29",
                            border: "1px solid #263247",
                            borderRadius: 8,
                            padding: "18px 20px",
                            display: "flex",
                            flexDirection: "column",
                            justifyContent: "space-between",
                            gap: 16,
                            boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                          }}>
                            <div>
                              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
                                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                                  <div style={{
                                    width: 28,
                                    height: 28,
                                    borderRadius: 6,
                                    background: "rgba(57,139,255,0.1)",
                                    border: "1px solid rgba(57,139,255,0.2)",
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "center",
                                  }}>
                                    <FolderGit2 style={{ width: 14, height: 14, color: "#398BFF" }} />
                                  </div>
                                  <span style={{ fontSize: 13, fontWeight: 600, color: "#F1F5F9" }}>1. Repository Overview</span>
                                </div>
                                <span style={{
                                  fontSize: 10,
                                  fontWeight: 600,
                                  color: "#22C58B",
                                  background: "rgba(34,197,139,0.1)",
                                  border: "1px solid rgba(34,197,139,0.25)",
                                  padding: "1px 6px",
                                  borderRadius: 4,
                                }}>
                                  Indexed
                                </span>
                              </div>

                              <p style={{ fontSize: 12, color: "#94A3B8", margin: "0 0 14px", lineHeight: 1.5 }}>
                                Indexed files, extracted AST symbols, and detected languages ready for blast-radius calculation.
                              </p>

                              <div style={{
                                display: "grid",
                                gridTemplateColumns: "1fr 1fr",
                                gap: 8,
                                padding: "10px 12px",
                                background: "#0F1520",
                                border: "1px solid #263247",
                                borderRadius: 6,
                              }}>
                                <div>
                                  <div style={{ fontSize: 10, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>Files</div>
                                  <div style={{ fontSize: 13, fontWeight: 700, color: "#F1F5F9", fontFamily: "var(--font-mono, monospace)", marginTop: 2 }}>
                                    {filesIndexed}
                                  </div>
                                </div>
                                <div>
                                  <div style={{ fontSize: 10, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>Symbols</div>
                                  <div style={{ fontSize: 13, fontWeight: 700, color: "#F1F5F9", fontFamily: "var(--font-mono, monospace)", marginTop: 2 }}>
                                    {symbolsIndexed}
                                  </div>
                                </div>
                                <div>
                                  <div style={{ fontSize: 10, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>Language</div>
                                  <div style={{ fontSize: 12, fontWeight: 500, color: "#398BFF", marginTop: 2 }}>
                                    {activeRepo.language || "Multi-language"}
                                  </div>
                                </div>
                                <div>
                                  <div style={{ fontSize: 10, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>Status</div>
                                  <div style={{ fontSize: 11, fontWeight: 500, color: "#22C58B", marginTop: 2 }}>
                                    AST Synchronized
                                  </div>
                                </div>
                              </div>
                            </div>

                            <button
                              onClick={() => setActiveTab("Modules")}
                              style={{
                                background: "transparent",
                                border: "1px solid #263247",
                                borderRadius: 6,
                                color: "#94A3B8",
                                fontSize: 12,
                                fontWeight: 500,
                                padding: "7px 12px",
                                cursor: "pointer",
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "center",
                                gap: 6,
                                transition: "all 0.15s ease",
                              }}
                              onMouseEnter={(e) => {
                                (e.currentTarget as HTMLButtonElement).style.borderColor = "rgba(57,139,255,0.3)";
                                (e.currentTarget as HTMLButtonElement).style.color = "#F1F5F9";
                              }}
                              onMouseLeave={(e) => {
                                (e.currentTarget as HTMLButtonElement).style.borderColor = "#263247";
                                (e.currentTarget as HTMLButtonElement).style.color = "#94A3B8";
                              }}
                            >
                              Explore Structure <ArrowRight style={{ width: 12, height: 12 }} />
                            </button>
                          </div>

                          {/* Action 2: Run Impact Analysis (Highlighted CTA) */}
                          <div style={{
                            background: "linear-gradient(180deg, rgba(57, 139, 255, 0.08) 0%, #141C29 100%)",
                            border: "1px solid rgba(57, 139, 255, 0.4)",
                            borderRadius: 8,
                            padding: "18px 20px",
                            display: "flex",
                            flexDirection: "column",
                            justifyContent: "space-between",
                            gap: 16,
                            boxShadow: "inset 0 1px 0 0 rgba(57, 139, 255, 0.2), 0 4px 20px rgba(0, 0, 0, 0.3)",
                          }}>
                            <div>
                              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
                                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                                  <div style={{
                                    width: 28,
                                    height: 28,
                                    borderRadius: 6,
                                    background: "rgba(57,139,255,0.2)",
                                    border: "1px solid rgba(57,139,255,0.4)",
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "center",
                                  }}>
                                    <Play style={{ width: 14, height: 14, color: "#398BFF" }} />
                                  </div>
                                  <span style={{ fontSize: 13, fontWeight: 600, color: "#FFFFFF" }}>2. Run Impact Analysis</span>
                                </div>
                                <span style={{
                                  fontSize: 10,
                                  fontWeight: 700,
                                  color: "#398BFF",
                                  background: "rgba(57,139,255,0.15)",
                                  border: "1px solid rgba(57,139,255,0.3)",
                                  padding: "1px 6px",
                                  borderRadius: 4,
                                }}>
                                  Primary Action
                                </span>
                              </div>

                              <p style={{ fontSize: 12, color: "#94A3B8", margin: "0 0 14px", lineHeight: 1.5 }}>
                                Compare commits or branches to compute AST blast radius, breaking API changes, and deterministic risk scores.
                              </p>

                              <div style={{
                                padding: "10px 12px",
                                background: "rgba(15, 21, 32, 0.7)",
                                border: "1px solid rgba(57, 139, 255, 0.2)",
                                borderRadius: 6,
                                fontSize: 11,
                                color: "#94A3B8",
                                display: "flex",
                                flexDirection: "column",
                                gap: 6,
                              }}>
                                <div style={{ display: "flex", alignItems: "center", gap: 6, color: "#F1F5F9" }}>
                                  <CheckCircle2 style={{ width: 12, height: 12, color: "#22C58B" }} />
                                  <span>Full commit range selection and validation</span>
                                </div>
                                <div style={{ display: "flex", alignItems: "center", gap: 6, color: "#F1F5F9" }}>
                                  <CheckCircle2 style={{ width: 12, height: 12, color: "#22C58B" }} />
                                  <span>Deterministic call-graph propagation</span>
                                </div>
                              </div>
                            </div>

                            <button
                              onClick={() => openNewAnalysisModal("dashboard_zero_launchpad")}
                              style={{
                                background: "#398BFF",
                                border: "none",
                                borderRadius: 6,
                                color: "#FFFFFF",
                                fontSize: 13,
                                fontWeight: 600,
                                padding: "8px 16px",
                                cursor: "pointer",
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "center",
                                gap: 6,
                                boxShadow: "0 2px 8px rgba(57, 139, 255, 0.35)",
                                transition: "all 0.15s ease",
                              }}
                              onMouseEnter={(e) => {
                                (e.currentTarget as HTMLButtonElement).style.background = "#2B79E6";
                              }}
                              onMouseLeave={(e) => {
                                (e.currentTarget as HTMLButtonElement).style.background = "#398BFF";
                              }}
                            >
                              <Play style={{ width: 13, height: 13 }} /> Run Impact Analysis
                            </button>
                          </div>

                          {/* Action 3: Explore Architecture */}
                          <div style={{
                            background: "#141C29",
                            border: "1px solid #263247",
                            borderRadius: 8,
                            padding: "18px 20px",
                            display: "flex",
                            flexDirection: "column",
                            justifyContent: "space-between",
                            gap: 16,
                            boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                          }}>
                            <div>
                              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
                                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                                  <div style={{
                                    width: 28,
                                    height: 28,
                                    borderRadius: 6,
                                    background: "rgba(57,139,255,0.1)",
                                    border: "1px solid rgba(57,139,255,0.2)",
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "center",
                                  }}>
                                    <Network style={{ width: 14, height: 14, color: "#398BFF" }} />
                                  </div>
                                  <span style={{ fontSize: 13, fontWeight: 600, color: "#F1F5F9" }}>3. Explore Architecture</span>
                                </div>
                                <span style={{
                                  fontSize: 10,
                                  fontWeight: 600,
                                  color: "#398BFF",
                                  background: "rgba(57,139,255,0.1)",
                                  border: "1px solid rgba(57,139,255,0.25)",
                                  padding: "1px 6px",
                                  borderRadius: 4,
                                }}>
                                  Interactive
                                </span>
                              </div>

                              <p style={{ fontSize: 12, color: "#94A3B8", margin: "0 0 14px", lineHeight: 1.5 }}>
                                Visualize real module boundaries, package coupling, and interactive dependency graphs.
                              </p>

                              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                                <button
                                  onClick={() => setActiveTab("Dependencies")}
                                  style={{
                                    width: "100%",
                                    background: "rgba(255,255,255,0.03)",
                                    border: "1px solid #263247",
                                    borderRadius: 6,
                                    color: "#F1F5F9",
                                    fontSize: 12,
                                    fontWeight: 500,
                                    padding: "7px 12px",
                                    cursor: "pointer",
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "space-between",
                                    transition: "all 0.15s ease",
                                  }}
                                  onMouseEnter={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "rgba(57,139,255,0.3)";
                                    (e.currentTarget as HTMLButtonElement).style.background = "rgba(57,139,255,0.06)";
                                  }}
                                  onMouseLeave={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "#263247";
                                    (e.currentTarget as HTMLButtonElement).style.background = "rgba(255,255,255,0.03)";
                                  }}
                                >
                                  <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                                    <Network style={{ width: 13, height: 13, color: "#398BFF" }} />
                                    Dependency Graph
                                  </span>
                                  <ArrowRight style={{ width: 12, height: 12, color: "#64748B" }} />
                                </button>

                                <button
                                  onClick={() => setActiveTab("Modules")}
                                  style={{
                                    width: "100%",
                                    background: "rgba(255,255,255,0.03)",
                                    border: "1px solid #263247",
                                    borderRadius: 6,
                                    color: "#F1F5F9",
                                    fontSize: 12,
                                    fontWeight: 500,
                                    padding: "7px 12px",
                                    cursor: "pointer",
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "space-between",
                                    transition: "all 0.15s ease",
                                  }}
                                  onMouseEnter={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "rgba(57,139,255,0.3)";
                                    (e.currentTarget as HTMLButtonElement).style.background = "rgba(57,139,255,0.06)";
                                  }}
                                  onMouseLeave={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "#263247";
                                    (e.currentTarget as HTMLButtonElement).style.background = "rgba(255,255,255,0.03)";
                                  }}
                                >
                                  <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                                    <Boxes style={{ width: 13, height: 13, color: "#398BFF" }} />
                                    Architecture Modules
                                  </span>
                                  <ArrowRight style={{ width: 12, height: 12, color: "#64748B" }} />
                                </button>
                              </div>
                            </div>

                            <div style={{ fontSize: 11, color: "#64748B" }}>
                              Full 2D adaptive layout with zero node overlap
                            </div>
                          </div>
                        </div>

                        {/* Balanced Secondary Row for Zero-Analysis state: Architecture Health & Risk Baseline */}
                        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 14 }}>
                          {/* Architecture Health */}
                          <div style={{
                            background: "#141C29",
                            border: "1px solid #263247",
                            borderRadius: 8,
                            padding: "18px 20px",
                            boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                          }}>
                            <div style={{
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "space-between",
                              marginBottom: 14,
                            }}>
                              <div style={{
                                fontSize: 11,
                                fontWeight: 600,
                                color: "#94A3B8",
                                textTransform: "uppercase",
                                letterSpacing: "0.07em",
                              }}>
                                Architecture Health
                              </div>
                              <button
                                onClick={() => setActiveTab("Modules")}
                                style={{
                                  background: "transparent",
                                  border: "none",
                                  color: "#398BFF",
                                  fontSize: 11,
                                  fontWeight: 500,
                                  cursor: "pointer",
                                  display: "flex",
                                  alignItems: "center",
                                  gap: 4,
                                }}
                              >
                                Insights <ArrowRight style={{ width: 11, height: 11 }} />
                              </button>
                            </div>

                            {healthMetrics ? (
                              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "6px 0", borderBottom: "1px solid rgba(38,50,71,0.5)" }}>
                                  <span
                                    style={{ fontSize: 12, color: "#94A3B8" }}
                                    title="Direct AST file-level circular import loops. Package-level module coupling is analyzed in Architecture."
                                  >
                                    File Import Cycles
                                  </span>
                                  <span style={{
                                    fontSize: 13,
                                    fontWeight: 700,
                                    fontFamily: "var(--font-mono, monospace)",
                                    color: circDepsCount > 0 ? "#F97316" : "#22C58B",
                                  }}>
                                    {circDepsCount}
                                  </span>
                                </div>
                                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "6px 0", borderBottom: "1px solid rgba(38,50,71,0.5)" }}>
                                  <span style={{ fontSize: 12, color: "#94A3B8" }}>Dead Code Ratio</span>
                                  <span style={{
                                    fontSize: 13,
                                    fontWeight: 700,
                                    fontFamily: "var(--font-mono, monospace)",
                                    color: deadCodeDisplay.includes("%") && parseInt(deadCodeDisplay, 10) > 15 ? "#F97316" : "#22C58B",
                                  }}>
                                    {deadCodeDisplay}
                                  </span>
                                </div>
                                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "6px 0" }}>
                                  <span style={{ fontSize: 12, color: "#94A3B8" }}>Average Complexity</span>
                                  <span style={{
                                    fontSize: 13,
                                    fontWeight: 700,
                                    fontFamily: "var(--font-mono, monospace)",
                                    color: avgCompDisplay !== "—" && parseFloat(avgCompDisplay) > 10 ? "#F97316" : "#22C58B",
                                  }}>
                                    {avgCompDisplay}
                                  </span>
                                </div>
                              </div>
                            ) : (
                              <div style={{ fontSize: 12, color: "#64748B", textAlign: "center", padding: "16px 0" }}>
                                Health metrics calculation requires active index baseline.
                              </div>
                            )}
                          </div>

                          {/* Risk Baseline Status */}
                          <div style={{
                            background: "#141C29",
                            border: "1px solid #263247",
                            borderRadius: 8,
                            padding: "18px 20px",
                            boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                            display: "flex",
                            flexDirection: "column",
                            justifyContent: "space-between",
                          }}>
                            <div>
                              <div style={{
                                fontSize: 11,
                                fontWeight: 600,
                                color: "#94A3B8",
                                textTransform: "uppercase",
                                letterSpacing: "0.07em",
                                marginBottom: 12,
                              }}>
                                Risk Baseline Status
                              </div>
                              <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
                                <div style={{
                                  fontSize: 22,
                                  fontWeight: 700,
                                  color: "#64748B",
                                  fontFamily: "var(--font-mono, monospace)",
                                }}>
                                  Not Evaluated
                                </div>
                                <span style={{
                                  background: "rgba(148,163,184,0.1)",
                                  color: "#94A3B8",
                                  border: "1px solid #263247",
                                  borderRadius: 4,
                                  fontSize: 10,
                                  fontWeight: 600,
                                  padding: "2px 7px",
                                  fontFamily: "monospace",
                                }}>
                                  Awaiting Run
                                </span>
                              </div>
                              <p style={{ fontSize: 12, color: "#64748B", margin: 0, lineHeight: 1.5 }}>
                                Deterministic risk evaluations score code diffs from 0 to 100 based on API breaks, deep dependency blast radius, and security impact.
                              </p>
                            </div>

                            <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 14 }}>
                              <button
                                onClick={() => setActiveTab("Risk Policies")}
                                style={{
                                  background: "transparent",
                                  border: "1px solid #263247",
                                  borderRadius: 6,
                                  color: "#94A3B8",
                                  fontSize: 11,
                                  fontWeight: 500,
                                  padding: "6px 12px",
                                  cursor: "pointer",
                                  display: "flex",
                                  alignItems: "center",
                                  gap: 6,
                                }}
                              >
                                <ShieldCheck style={{ width: 12, height: 12 }} /> Configure Policies
                              </button>
                              <button
                                onClick={() => setActiveTab("Security")}
                                style={{
                                  background: "transparent",
                                  border: "1px solid #263247",
                                  borderRadius: 6,
                                  color: "#94A3B8",
                                  fontSize: 11,
                                  fontWeight: 500,
                                  padding: "6px 12px",
                                  cursor: "pointer",
                                  display: "flex",
                                  alignItems: "center",
                                  gap: 6,
                                }}
                              >
                                <ShieldAlert style={{ width: 12, height: 12 }} /> Security Checks
                              </button>
                            </div>
                          </div>
                        </div>
                      </div>
                    ) : (
                      /* POPULATED STATE: Balanced 2-Column Grid (Left: 7 cols, Right: 5 cols) */
                      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
                        {/* LEFT COLUMN: Recent Investigations list */}
                        <div className="lg:col-span-7" style={{
                          display: "flex",
                          flexDirection: "column",
                          background: "#141C29",
                          border: "1px solid #263247",
                          borderRadius: 8,
                          overflow: "hidden",
                          boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                          minHeight: 380,
                        }}>
                          <div style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            padding: "14px 16px 12px",
                            borderBottom: "1px solid #263247",
                          }}>
                            <div>
                              <div style={{
                                fontSize: 12,
                                fontWeight: 600,
                                color: "#F1F5F9",
                                textTransform: "uppercase",
                                letterSpacing: "0.07em",
                              }}>
                                Recent Investigations
                              </div>
                              <div style={{ fontSize: 11, color: "#64748B", marginTop: 2 }}>
                                Analyzed commits, branch diffs, and blast radius runs
                              </div>
                            </div>
                            <button
                              onClick={() => setActiveTab("Analyses")}
                              style={{
                                background: "transparent",
                                border: "none",
                                color: "#398BFF",
                                fontSize: 12,
                                fontWeight: 500,
                                cursor: "pointer",
                                display: "flex",
                                alignItems: "center",
                                gap: 4,
                              }}
                            >
                              All Investigations <ArrowRight style={{ width: 12, height: 12 }} />
                            </button>
                          </div>

                          <div style={{ padding: "8px 12px 12px", flex: 1, display: "flex", flexDirection: "column" }}>
                            {filteredAnalyses.length === 0 ? (
                              <div style={{
                                textAlign: "center",
                                padding: "48px 20px",
                                color: "#64748B",
                                fontSize: 12,
                                margin: "auto 0",
                              }}>
                                No investigations match the current filter.
                              </div>
                            ) : (
                              <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                                <div style={{
                                  display: "grid",
                                  gridTemplateColumns: "minmax(120px, 1.8fr) 72px 80px 75px 24px",
                                  gap: 6,
                                  padding: "6px 10px",
                                  borderBottom: "1px solid #263247",
                                  marginBottom: 4,
                                }}>
                                  {["Commit / Trigger", "Risk", "Impact", "Date", ""].map((h, i) => (
                                    <span key={i} style={{
                                      fontSize: 10,
                                      fontWeight: 600,
                                      color: "#64748B",
                                      textTransform: "uppercase",
                                      letterSpacing: "0.07em",
                                    }}>
                                      {h}
                                    </span>
                                  ))}
                                </div>
                                {filteredAnalyses.slice(0, 10).map((anl) => {
                                  const riskColor = getRiskColor(anl.risk?.level);
                                  const isSelected = selectedAnalysisId === anl.id;
                                  const displayTrigger =
                                    (anl as any).base_commit && (anl as any).head_commit
                                      ? `${(anl as any).base_commit.slice(0, 7)} → ${(anl as any).head_commit.slice(0, 7)}`
                                      : (anl as any).head_commit
                                      ? (anl as any).head_commit.slice(0, 7)
                                      : anl.trigger?.startsWith("commit:")
                                      ? anl.trigger.replace("commit:", "").slice(0, 16)
                                      : anl.trigger || anl.id.slice(0, 8);
                                  const dateFormatted = anl.created_at
                                    ? new Date(anl.created_at).toLocaleDateString(undefined, { month: "short", day: "numeric" })
                                    : "—";
                                  const scoreVal = anl.risk?.score != null ? Math.round(anl.risk.score) : null;

                                  return (
                                    <div
                                      key={anl.id}
                                      onClick={() => openInvestigation(anl.id)}
                                      style={{
                                        display: "grid",
                                        gridTemplateColumns: "minmax(120px, 1.8fr) 72px 80px 75px 24px",
                                        gap: 6,
                                        alignItems: "center",
                                        padding: "9px 10px",
                                        borderRadius: 6,
                                        cursor: "pointer",
                                        background: isSelected ? "rgba(57,139,255,0.08)" : "transparent",
                                        border: isSelected ? "1px solid rgba(57,139,255,0.25)" : "1px solid transparent",
                                        transition: "all 0.12s ease",
                                      }}
                                      onMouseEnter={(e) => {
                                        if (!isSelected) (e.currentTarget as HTMLDivElement).style.background = "rgba(255,255,255,0.03)";
                                      }}
                                      onMouseLeave={(e) => {
                                        if (!isSelected) (e.currentTarget as HTMLDivElement).style.background = "transparent";
                                      }}
                                    >
                                      <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
                                        <GitCommit style={{ width: 13, height: 13, color: "#398BFF", flexShrink: 0 }} />
                                        <span
                                          title={anl.trigger || anl.id}
                                          style={{
                                            fontSize: 12,
                                            fontFamily: "var(--font-mono, monospace)",
                                            color: "#F1F5F9",
                                            overflow: "hidden",
                                            textOverflow: "ellipsis",
                                            whiteSpace: "nowrap",
                                          }}
                                        >
                                          {displayTrigger}
                                        </span>
                                      </div>
                                      <div style={{ display: "flex", alignItems: "center" }}>
                                        <span style={{
                                          background: `${riskColor}18`,
                                          color: riskColor,
                                          border: `1px solid ${riskColor}35`,
                                          borderRadius: 4,
                                          fontSize: 10,
                                          fontWeight: 700,
                                          padding: "1px 6px",
                                          fontFamily: "monospace",
                                          textTransform: "uppercase",
                                          whiteSpace: "nowrap",
                                        }}>
                                          {(anl.risk?.level || "LOW").toUpperCase()} {scoreVal != null ? `(${scoreVal})` : ""}
                                        </span>
                                      </div>
                                      <span style={{ fontSize: 11, color: "#94A3B8", fontFamily: "var(--font-mono, monospace)", whiteSpace: "nowrap" }}>
                                        {anl.changed_files?.length ?? 0} files
                                      </span>
                                      <span style={{ fontSize: 11, color: "#64748B", whiteSpace: "nowrap" }}>
                                        {dateFormatted}
                                      </span>
                                      <div style={{ display: "flex", justifyContent: "flex-end" }}>
                                        <ArrowRight style={{ width: 13, height: 13, color: isSelected ? "#398BFF" : "#475569" }} />
                                      </div>
                                    </div>
                                  );
                                })}
                              </div>
                            )}
                          </div>

                          {/* Status & Sync Footer */}
                          <div style={{
                            marginTop: "auto",
                            padding: "9px 14px",
                            borderTop: "1px solid #263247",
                            background: "#0F1520",
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            fontSize: 11,
                            color: "#64748B",
                          }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                              <span style={{ width: 6, height: 6, borderRadius: "50%", background: engineStatus.color, boxShadow: `0 0 6px ${engineStatus.color}60` }} />
                              <span style={{ color: "#94A3B8", fontWeight: 500 }}>{engineStatus.label}</span>
                              {activeBranch && (
                                <>
                                  <span style={{ color: "#334155" }}>•</span>
                                  <span style={{ fontFamily: "var(--font-mono, monospace)", color: "#64748B" }}>{activeBranch}</span>
                                </>
                              )}
                            </div>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, fontFamily: "var(--font-mono, monospace)", fontSize: 10 }}>
                              <span>
                                {globalSearchQuery.trim()
                                  ? `${filteredAnalyses.length} of ${analyses.length} runs`
                                  : `${analyses.length} ${analyses.length === 1 ? "run" : "runs"} indexed`}
                              </span>
                            </div>
                          </div>
                        </div>

                        {/* RIGHT COLUMN: Risk Overview + Architecture Health + Quick Actions */}
                        <div className="lg:col-span-5 flex flex-col gap-3.5">
                          {/* 1. Risk Overview Card */}
                          <div style={{
                            background: "#141C29",
                            border: "1px solid #263247",
                            borderRadius: 8,
                            padding: "14px 16px",
                            boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                          }}>
                            <div style={{
                              fontSize: 11,
                              fontWeight: 600,
                              color: "#94A3B8",
                              textTransform: "uppercase",
                              letterSpacing: "0.07em",
                              marginBottom: 10,
                            }}>
                              Risk Overview
                            </div>
                            {latestAnalysis ? (() => {
                              const score = Math.round(latestAnalysis.risk?.score ?? 0);
                              const riskColor = getRiskColor(latestAnalysis.risk?.level);
                              const riskLabel = (latestAnalysis.risk?.level || "LOW").toUpperCase();

                              return (
                                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                                  <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                                    <div style={{
                                      fontSize: 32,
                                      fontWeight: 800,
                                      color: riskColor,
                                      fontFamily: "var(--font-mono, monospace)",
                                      lineHeight: 1,
                                    }}>
                                      {score}
                                    </div>
                                    <div>
                                      <span style={{
                                        background: `${riskColor}1A`,
                                        color: riskColor,
                                        border: `1px solid ${riskColor}40`,
                                        borderRadius: 4,
                                        fontSize: 11,
                                        fontWeight: 700,
                                        padding: "2px 8px",
                                        fontFamily: "monospace",
                                      }}>
                                        {riskLabel}
                                      </span>
                                      <div style={{ fontSize: 10, color: "#64748B", marginTop: 3 }}>
                                        Score out of 100
                                      </div>
                                    </div>
                                  </div>
                                  <div style={{ height: 6, background: "#263247", borderRadius: 99, overflow: "hidden" }}>
                                    <div style={{
                                      height: "100%",
                                      width: `${Math.min(100, Math.max(0, score))}%`,
                                      background: "linear-gradient(90deg, #22C58B, #F5B942, #F06464)",
                                      borderRadius: 99,
                                    }} />
                                  </div>
                                  <div style={{
                                    display: "flex",
                                    alignItems: "center",
                                    justifyContent: "space-between",
                                    fontSize: 11,
                                    color: "#64748B",
                                    paddingTop: 2,
                                  }}>
                                    <div style={{ display: "flex", alignItems: "center", gap: 4, minWidth: 0 }}>
                                      <span>Analysis:</span>
                                      <span style={{ fontFamily: "monospace", color: "#94A3B8", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 120 }}>
                                        {latestAnalysis.id}
                                      </span>
                                    </div>
                                    <button
                                      onClick={() => openInvestigation(latestAnalysis.id)}
                                      style={{
                                        background: "transparent",
                                        border: "none",
                                        color: "#398BFF",
                                        fontSize: 11,
                                        fontWeight: 500,
                                        cursor: "pointer",
                                        display: "flex",
                                        alignItems: "center",
                                        gap: 3,
                                      }}
                                    >
                                      Details <ArrowRight style={{ width: 11, height: 11 }} />
                                    </button>
                                  </div>
                                </div>
                              );
                            })() : (
                              <div style={{ textAlign: "center", padding: "16px 0", color: "#64748B", fontSize: 12 }}>
                                No risk evaluation recorded yet.
                              </div>
                            )}
                          </div>

                          {/* 2. Architecture Health Card */}
                          <div style={{
                            background: "#141C29",
                            border: "1px solid #263247",
                            borderRadius: 8,
                            padding: "14px 16px",
                            boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                          }}>
                            <div style={{
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "space-between",
                              marginBottom: 10,
                            }}>
                              <div style={{
                                fontSize: 11,
                                fontWeight: 600,
                                color: "#94A3B8",
                                textTransform: "uppercase",
                                letterSpacing: "0.07em",
                              }}>
                                Architecture Health
                              </div>
                              <button
                                onClick={() => setActiveTab("Modules")}
                                style={{
                                  background: "transparent",
                                  border: "none",
                                  color: "#398BFF",
                                  fontSize: 11,
                                  fontWeight: 500,
                                  cursor: "pointer",
                                  display: "flex",
                                  alignItems: "center",
                                  gap: 3,
                                }}
                              >
                                Insights <ArrowRight style={{ width: 11, height: 11 }} />
                              </button>
                            </div>
                            {healthMetrics ? (
                              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                                  <span
                                    style={{ fontSize: 11, color: "#94A3B8" }}
                                    title="Direct AST file-level circular import loops. Package-level module coupling is analyzed in Architecture."
                                  >
                                    File Import Cycles
                                  </span>
                                  <span style={{
                                    fontSize: 12,
                                    fontWeight: 700,
                                    fontFamily: "var(--font-mono, monospace)",
                                    color: circDepsCount > 0 ? "#F97316" : "#22C58B",
                                  }}>
                                    {circDepsCount}
                                  </span>
                                </div>
                                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                                  <span style={{ fontSize: 11, color: "#94A3B8" }}>Dead Code Ratio</span>
                                  <span style={{
                                    fontSize: 12,
                                    fontWeight: 700,
                                    fontFamily: "var(--font-mono, monospace)",
                                    color: deadCodeDisplay.includes("%") && parseInt(deadCodeDisplay, 10) > 15 ? "#F97316" : "#22C58B",
                                  }}>
                                    {deadCodeDisplay}
                                  </span>
                                </div>
                                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                                  <span style={{ fontSize: 11, color: "#94A3B8" }}>Avg Complexity</span>
                                  <span style={{
                                    fontSize: 12,
                                    fontWeight: 700,
                                    fontFamily: "var(--font-mono, monospace)",
                                    color: avgCompDisplay !== "—" && parseFloat(avgCompDisplay) > 10 ? "#F97316" : "#22C58B",
                                  }}>
                                    {avgCompDisplay}
                                  </span>
                                </div>
                              </div>
                            ) : (
                              <div style={{ fontSize: 11, color: "#64748B", textAlign: "center", padding: "8px 0" }}>
                                Index repository to calculate health metrics.
                              </div>
                            )}
                          </div>

                          {/* 3. Quick Actions Card */}
                          <div style={{
                            background: "#141C29",
                            border: "1px solid #263247",
                            borderRadius: 8,
                            padding: "14px 16px",
                            boxShadow: "inset 0 1px 0 0 rgba(255, 255, 255, 0.05)",
                          }}>
                            <div style={{
                              fontSize: 11,
                              fontWeight: 600,
                              color: "#94A3B8",
                              textTransform: "uppercase",
                              letterSpacing: "0.07em",
                              marginBottom: 8,
                            }}>
                              Quick Actions
                            </div>
                            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                              <button
                                onClick={() => openNewAnalysisModal("dashboard_quick_actions")}
                                style={{
                                  display: "flex",
                                  alignItems: "center",
                                  justifyContent: "center",
                                  gap: 7,
                                  width: "100%",
                                  background: "#398BFF",
                                  border: "none",
                                  color: "#FFFFFF",
                                  borderRadius: 6,
                                  fontSize: 12,
                                  fontWeight: 600,
                                  padding: "8px 12px",
                                  cursor: "pointer",
                                  transition: "all 0.12s ease",
                                }}
                              >
                                <Play style={{ width: 13, height: 13 }} />
                                New Analysis
                              </button>

                              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6, marginTop: 2 }}>
                                <button
                                  onClick={() => setActiveTab("Dependencies")}
                                  style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: 6,
                                    background: "#0F1520",
                                    border: "1px solid #263247",
                                    color: "#94A3B8",
                                    borderRadius: 6,
                                    fontSize: 11,
                                    fontWeight: 500,
                                    padding: "7px 9px",
                                    cursor: "pointer",
                                    textAlign: "left",
                                    transition: "all 0.12s ease",
                                  }}
                                  onMouseEnter={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "rgba(57,139,255,0.4)";
                                    (e.currentTarget as HTMLButtonElement).style.color = "#F1F5F9";
                                  }}
                                  onMouseLeave={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "#263247";
                                    (e.currentTarget as HTMLButtonElement).style.color = "#94A3B8";
                                  }}
                                >
                                  <Network style={{ width: 12, height: 12, color: "#398BFF", flexShrink: 0 }} />
                                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>Graph</span>
                                </button>

                                <button
                                  onClick={() => setActiveTab("Modules")}
                                  style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: 6,
                                    background: "#0F1520",
                                    border: "1px solid #263247",
                                    color: "#94A3B8",
                                    borderRadius: 6,
                                    fontSize: 11,
                                    fontWeight: 500,
                                    padding: "7px 9px",
                                    cursor: "pointer",
                                    textAlign: "left",
                                    transition: "all 0.12s ease",
                                  }}
                                  onMouseEnter={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "rgba(57,139,255,0.4)";
                                    (e.currentTarget as HTMLButtonElement).style.color = "#F1F5F9";
                                  }}
                                  onMouseLeave={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "#263247";
                                    (e.currentTarget as HTMLButtonElement).style.color = "#94A3B8";
                                  }}
                                >
                                  <Boxes style={{ width: 12, height: 12, color: "#398BFF", flexShrink: 0 }} />
                                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>Modules</span>
                                </button>

                                <button
                                  onClick={() => setActiveTab("Security")}
                                  style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: 6,
                                    background: "#0F1520",
                                    border: "1px solid #263247",
                                    color: "#94A3B8",
                                    borderRadius: 6,
                                    fontSize: 11,
                                    fontWeight: 500,
                                    padding: "7px 9px",
                                    cursor: "pointer",
                                    textAlign: "left",
                                    transition: "all 0.12s ease",
                                  }}
                                  onMouseEnter={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "rgba(57,139,255,0.4)";
                                    (e.currentTarget as HTMLButtonElement).style.color = "#F1F5F9";
                                  }}
                                  onMouseLeave={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "#263247";
                                    (e.currentTarget as HTMLButtonElement).style.color = "#94A3B8";
                                  }}
                                >
                                  <ShieldAlert style={{ width: 12, height: 12, color: "#F5B942", flexShrink: 0 }} />
                                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>Security</span>
                                </button>

                                <button
                                  onClick={() => setActiveTab("Risk Policies")}
                                  style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: 6,
                                    background: "#0F1520",
                                    border: "1px solid #263247",
                                    color: "#94A3B8",
                                    borderRadius: 6,
                                    fontSize: 11,
                                    fontWeight: 500,
                                    padding: "7px 9px",
                                    cursor: "pointer",
                                    textAlign: "left",
                                    transition: "all 0.12s ease",
                                  }}
                                  onMouseEnter={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "rgba(57,139,255,0.4)";
                                    (e.currentTarget as HTMLButtonElement).style.color = "#F1F5F9";
                                  }}
                                  onMouseLeave={(e) => {
                                    (e.currentTarget as HTMLButtonElement).style.borderColor = "#263247";
                                    (e.currentTarget as HTMLButtonElement).style.color = "#94A3B8";
                                  }}
                                >
                                  <ShieldCheck style={{ width: 12, height: 12, color: "#22C58B", flexShrink: 0 }} />
                                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>Policies</span>
                                </button>
                              </div>
                            </div>
                          </div>
                        </div>
                      </div>
                    )}
                  </>
                );
              })()}
            </div>
          )}

          {/* ============================================================== */}
          {/* TAB 2: INVESTIGATIONS (3-PANEL ANALYSIS WORKSPACE)             */}
          {/* ============================================================== */}
          {activeTab === "Analyses" && (
            <div className="space-y-4 cr-animate-in">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h1 className="text-xl font-bold tracking-tight">Investigation Workspace</h1>
                  <p className="text-xs text-muted-foreground">
                    Inspect modified symbols, dependency blast radius, deterministic risk drivers, and recommended tests.
                  </p>
                </div>
                <Button size="sm" onClick={() => openNewAnalysisModal("analyses_header")}>
                  <Plus className="size-3.5 mr-1" /> New Analysis
                </Button>
              </div>

              {/* Compact Run Selector Strip */}
              {filteredAnalyses.length > 0 && (
                <div className="flex items-center gap-2 overflow-x-auto pb-1">
                  {filteredAnalyses.map((anl) => {
                    const isSelected = latestAnalysis?.id === anl.id;
                    return (
                      <button
                        key={anl.id}
                        type="button"
                        onClick={() => setSelectedAnalysisId(anl.id)}
                        className={`flex items-center gap-2 shrink-0 rounded-lg border px-3 py-1.5 text-xs transition-colors ${
                          isSelected
                            ? "border-primary bg-primary/10 text-primary font-semibold"
                            : "border-border bg-surface text-muted-foreground hover:text-foreground"
                        }`}
                      >
                        <GitCommit className="size-3.5 shrink-0" />
                        <span className="font-mono truncate max-w-[130px]">{anl.id}</span>
                        <Badge variant={levelVariant(anl.risk.level)} className="text-[10px]">
                          {Math.round(anl.risk.score)}
                        </Badge>
                      </button>
                    );
                  })}
                </div>
              )}

              <AnalysisWorkspace
                analysis={selectedAnalysisId === null ? null : latestAnalysis}
                analyses={filteredAnalyses}
                selectedAnalysisId={selectedAnalysisId}
                onSelectAnalysis={setSelectedAnalysisId}
                knowledgeGraph={knowledgeGraph}
                healthMetrics={healthMetrics}
                activeRepoId={activeRepoId}
                repositoryName={activeRepo?.name}
                onSelectRule={(item) => setSelectedRuleModal(item)}
                onDeleteAnalysis={handleDeleteAnalysis}
                onStartNewAnalysis={() => openNewAnalysisModal("workspace_empty")}
              />
            </div>
          )}

          {/* ============================================================== */}
          {/* TAB 3: PULL REQUESTS                                           */}
          {/* ============================================================== */}
          {activeTab === "Pull Requests" && (
            <div className="cr-animate-in" style={{ display: "flex", flexDirection: "column", gap: 20 }}>
              {/* Header */}
              <div style={{ borderBottom: "1px solid #263247", paddingBottom: 16 }}>
                <h1 style={{ fontSize: 18, fontWeight: 700, color: "#F1F5F9", letterSpacing: "-0.01em", margin: 0 }}>
                  Pull Requests
                </h1>
                <p style={{ fontSize: 12, color: "#94A3B8", marginTop: 4 }}>
                  GitHub PR sync &amp; local branch simulation
                </p>
              </div>

              {/* Two-panel split (responsive 1-col on mobile/tablet, 2-col on desktop) */}
              <div className="grid grid-cols-1 lg:grid-cols-[1fr_340px] gap-4 items-start">
                {/* LEFT: GitHub PRs */}
                <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, overflow: "hidden" }}>
                  <div style={{ padding: "12px 16px", borderBottom: "1px solid #263247", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <GitPullRequest style={{ width: 14, height: 14, color: "#398BFF" }} />
                      <span style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9" }}>GitHub Pull Requests</span>
                    </div>
                    {pullRequests.length > 0 && (
                      <span style={{ fontSize: 11, color: "#94A3B8", fontFamily: "monospace" }}>
                        {pullRequests.length} open
                      </span>
                    )}
                  </div>

                  {pullRequests.length === 0 ? (
                    <div style={{ padding: "48px 24px", textAlign: "center" }}>
                      <div style={{ width: 40, height: 40, background: "rgba(57,139,255,0.1)", border: "1px solid rgba(57,139,255,0.2)", borderRadius: 8, display: "flex", alignItems: "center", justifyContent: "center", margin: "0 auto 12px" }}>
                        <GitPullRequest style={{ width: 18, height: 18, color: "#398BFF" }} />
                      </div>
                      <p style={{ fontSize: 13, fontWeight: 600, color: "#F1F5F9", marginBottom: 6 }}>No GitHub PRs synced</p>
                      <p style={{ fontSize: 12, color: "#94A3B8", maxWidth: 320, margin: "0 auto 16px", lineHeight: 1.5 }}>
                        Connect a GitHub token to sync open pull requests and run automated risk gate checks on each PR.
                      </p>
                      <button
                        onClick={() => setActiveTab("Settings")}
                        style={{ background: "#398BFF", color: "#fff", border: "none", borderRadius: 6, padding: "6px 14px", fontSize: 12, fontWeight: 500, cursor: "pointer" }}
                      >
                        Configure GitHub Token
                      </button>
                    </div>
                  ) : (
                    <div style={{ overflowX: "auto" }}>
                      {/* Table header */}
                      <div style={{ display: "grid", gridTemplateColumns: "60px 1fr 100px 120px 60px 70px 70px", gap: 8, minWidth: 580, padding: "8px 16px", borderBottom: "1px solid #263247", fontSize: 10, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                        <span>#PR</span>
                        <span>Title</span>
                        <span>Author</span>
                        <span>Base → Head</span>
                        <span>Files</span>
                        <span>Risk</span>
                        <span>Status</span>
                      </div>
                      {pullRequests.map((pr) => (
                        <div
                          key={pr.id || pr.number}
                          style={{ display: "grid", gridTemplateColumns: "60px 1fr 100px 120px 60px 70px 70px", gap: 8, minWidth: 580, padding: "10px 16px", borderBottom: "1px solid #263247", alignItems: "center" }}
                        >
                          <span style={{ fontFamily: "monospace", fontSize: 12, color: "#398BFF", fontWeight: 600 }}>#{pr.number}</span>
                          <div style={{ minWidth: 0 }}>
                            <div style={{ fontSize: 12, fontWeight: 500, color: "#F1F5F9", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                              {pr.title}
                            </div>
                            {pr.html_url && (
                              <a href={pr.html_url} target="_blank" rel="noreferrer" style={{ fontSize: 10, color: "#398BFF", textDecoration: "none" }}>
                                View on GitHub ↗
                              </a>
                            )}
                          </div>
                          <span style={{ fontSize: 11, color: "#94A3B8", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{pr.user}</span>
                          <span style={{ fontFamily: "monospace", fontSize: 10, color: "#94A3B8" }}>
                            {pr.base_ref || "main"} → {pr.head_ref || "branch"}
                          </span>
                          <span style={{ fontSize: 11, color: "#94A3B8" }}>—</span>
                          <span style={{ fontSize: 11, color: "#94A3B8" }}>—</span>
                          <span style={{ display: "inline-block", fontSize: 10, fontWeight: 500, padding: "2px 6px", borderRadius: 4, background: pr.state === "open" ? "rgba(34,197,139,0.12)" : "rgba(100,116,139,0.15)", color: pr.state === "open" ? "#22C58B" : "#94A3B8", border: `1px solid ${pr.state === "open" ? "rgba(34,197,139,0.25)" : "rgba(100,116,139,0.25)"}` }}>
                            {pr.state?.toUpperCase()}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* RIGHT: Branch Simulation */}
                <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, overflow: "hidden" }}>
                  <div style={{ padding: "12px 16px", borderBottom: "1px solid #263247" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 2 }}>
                      <Play style={{ width: 13, height: 13, color: "#398BFF" }} />
                      <span style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9" }}>Branch Simulation</span>
                    </div>
                    <p style={{ fontSize: 11, color: "#94A3B8", marginTop: 2 }}>Simulate a local git diff without GitHub webhook</p>
                  </div>
                  <div style={{ padding: 16, display: "flex", flexDirection: "column", gap: 12 }}>
                    <div>
                      <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 6 }}>Base Branch / Ref</label>
                      <input
                        type="text"
                        list="cr-base-refs"
                        value={simBaseBranch}
                        onChange={(e) => setSimBaseBranch(e.target.value)}
                        placeholder="HEAD~1 or main"
                        style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", fontSize: 12, padding: "7px 10px", fontFamily: "monospace", outline: "none", boxSizing: "border-box" }}
                      />
                    </div>
                    <div>
                      <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 6 }}>Head Branch / Ref</label>
                      <input
                        type="text"
                        list="cr-head-refs"
                        value={simHeadBranch}
                        onChange={(e) => setSimHeadBranch(e.target.value)}
                        placeholder="HEAD"
                        style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", fontSize: 12, padding: "7px 10px", fontFamily: "monospace", outline: "none", boxSizing: "border-box" }}
                      />
                    </div>
                    <button
                      onClick={handleSimulatePr}
                      disabled={simulatingPr || !activeRepoId}
                      style={{ width: "100%", background: simulatingPr || !activeRepoId ? "#1D293B" : "#398BFF", color: simulatingPr || !activeRepoId ? "#64748B" : "#fff", border: "none", borderRadius: 6, padding: "8px 14px", fontSize: 12, fontWeight: 500, cursor: simulatingPr || !activeRepoId ? "not-allowed" : "pointer", display: "flex", alignItems: "center", justifyContent: "center", gap: 6, marginTop: 4 }}
                    >
                      {simulatingPr ? (
                        <RefreshCcw style={{ width: 13, height: 13, animation: "spin 1s linear infinite" }} />
                      ) : (
                        <Play style={{ width: 13, height: 13 }} />
                      )}
                      {simulatingPr ? "Simulating..." : "Simulate Diff"}
                    </button>
                    {simulateError && (
                      <div style={{ background: "rgba(240,100,100,0.08)", border: "1px solid rgba(240,100,100,0.25)", borderRadius: 6, padding: "8px 12px", fontSize: 11, color: "#F06464", display: "flex", alignItems: "center", gap: 6 }}>
                        <ShieldAlert style={{ width: 13, height: 13, flexShrink: 0 }} />
                        <span>{simulateError}</span>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* ============================================================== */}
          {/* TAB 4: ARCHITECTURE & CODE QUALITY                             */}
          {/* ============================================================== */}
          {activeTab === "Modules" && (
            <div className="cr-animate-in" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              <ArchitectureDashboard
                repositoryId={activeRepoId || activeRepo?.id || null}
                repositoryName={activeRepo?.name || activeRepoId || undefined}
              />
            </div>
          )}

          {/* ============================================================== */}
          {/* TAB 5: DEPENDENCY GRAPH                                        */}
          {/* ============================================================== */}
          {activeTab === "Dependencies" && (
            <div className="space-y-4 cr-animate-in">
              <div>
                <h1 className="text-xl font-bold tracking-tight">Dependency Matrix & Graph Inspector</h1>
                <p className="text-xs text-muted-foreground">
                  Complete AST import graph, circular dependencies, orphan candidates, and test coverage gaps.
                </p>
              </div>

              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <Card className="border-border bg-surface">
                  <CardHeader className="pb-2">
                    <CardTitle className="text-xs font-mono uppercase text-muted-foreground">AST Files</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <div className="text-2xl font-bold tabular-nums">{healthMetrics?.total_files ?? "--"}</div>
                    <div className="text-xs text-muted-foreground mt-1">Parsed source files</div>
                  </CardContent>
                </Card>

                <Card className="border-border bg-surface">
                  <CardHeader className="pb-2">
                    <CardTitle
                      className="text-xs font-mono uppercase text-muted-foreground"
                      title="Direct file-to-file AST import cycles"
                    >
                      File Import Cycles
                    </CardTitle>
                  </CardHeader>
                  <CardContent>
                    <div className="text-2xl font-bold text-success tabular-nums">
                      {healthMetrics?.circular_dependencies !== null && healthMetrics?.circular_dependencies !== undefined
                        ? healthMetrics.circular_dependencies.length
                        : healthMetrics?.status === "UNAVAILABLE"
                        ? "UNAVAILABLE"
                        : "--"}
                    </div>
                    <div
                      className="text-xs text-muted-foreground mt-1"
                      title="Direct file-level AST import cycles. Package-level module coupling is analyzed in the Architecture tab."
                    >
                      AST file cycles (0)
                    </div>
                  </CardContent>
                </Card>

                <Card className="border-border bg-surface">
                  <CardHeader className="pb-2">
                    <CardTitle className="text-xs font-mono uppercase text-muted-foreground">Orphan Candidates</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <div className="text-2xl font-bold text-warning tabular-nums">
                      {healthMetrics?.potential_orphan_candidates?.length ?? healthMetrics?.orphan_modules?.length ?? "--"}
                    </div>
                    <div className="text-xs text-muted-foreground mt-1">0 incoming AST imports</div>
                  </CardContent>
                </Card>

                <Card className="border-border bg-surface">
                  <CardHeader className="pb-2">
                    <CardTitle className="text-xs font-mono uppercase text-muted-foreground">Test Gaps</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <div className="text-2xl font-bold text-warning tabular-nums">
                      {healthMetrics?.potential_test_gaps?.length ?? healthMetrics?.test_coverage_gaps?.length ?? "--"}
                    </div>
                    <div className="text-xs text-muted-foreground mt-1">Modules without test specs</div>
                  </CardContent>
                </Card>
              </div>

              <DependencyGraph
                nodes={knowledgeGraph?.nodes || latestAnalysis?.dependency_graph?.nodes || []}
                edges={knowledgeGraph?.edges || latestAnalysis?.dependency_graph?.edges || []}
                changedFiles={latestAnalysis?.changed_files || []}
                summary={latestAnalysis?.dependency_graph?.summary}
                filtersMeta={latestAnalysis?.dependency_graph?.filters_meta}
                graphHealth={latestAnalysis?.dependency_graph?.graph_health}
              />

              <div className="grid gap-4 lg:grid-cols-2">
                <Card className="border-border bg-surface">
                  <CardHeader>
                    <div className="flex items-start justify-between">
                      <div>
                        <CardTitle className="text-sm">Potential Orphan Candidates</CardTitle>
                        <CardDescription className="text-xs">
                          Source modules with 0 incoming internal imports in the AST graph.
                        </CardDescription>
                      </div>
                      <Badge variant="outline" className="text-[10px]">Candidate != Dead Code</Badge>
                    </div>
                  </CardHeader>
                  <CardContent>
                    <div className="max-h-64 overflow-y-auto space-y-2 text-xs">
                      {healthMetrics?.orphan_candidate_details && healthMetrics.orphan_candidate_details.length > 0 ? (
                        healthMetrics.orphan_candidate_details.map((detail, idx) => (
                          <div key={idx} className="p-2.5 rounded border border-border bg-background/60 space-y-1">
                            <div className="flex items-center justify-between font-mono text-xs">
                              <span className="font-semibold text-foreground truncate max-w-[70%]" title={detail.path}>
                                {detail.path}
                              </span>
                              <Badge variant="outline" className="text-[10px] font-mono">
                                {detail.classification || "SOURCE_MODULE"}
                              </Badge>
                            </div>
                            <div className="text-[11px] text-muted-foreground">{detail.reason}</div>
                          </div>
                        ))
                      ) : (healthMetrics?.potential_orphan_candidates || healthMetrics?.orphan_modules || []).length > 0 ? (
                        (healthMetrics?.potential_orphan_candidates || healthMetrics?.orphan_modules || []).map((item, idx) => (
                          <div key={idx} className="p-2 rounded border border-border bg-background/60 font-mono text-xs truncate">
                            {item}
                          </div>
                        ))
                      ) : (
                        <div className="py-8 text-center text-xs text-muted-foreground">
                          No orphan candidate source modules detected.
                        </div>
                      )}
                    </div>
                  </CardContent>
                </Card>

                <Card className="border-border bg-surface">
                  <CardHeader>
                    <CardTitle className="text-sm">Potential Test Gaps</CardTitle>
                    <CardDescription className="text-xs">
                      Source modules lacking associated unit test specs.
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <div className="max-h-64 overflow-y-auto space-y-1 text-xs font-mono">
                      {(healthMetrics?.potential_test_gaps || healthMetrics?.test_coverage_gaps || []).length === 0 ? (
                        <div className="py-8 text-center text-xs text-muted-foreground font-sans">
                          No test coverage gaps reported.
                        </div>
                      ) : (
                        (healthMetrics?.potential_test_gaps || healthMetrics?.test_coverage_gaps || []).map((item, idx) => (
                          <div key={idx} className="p-2 rounded border border-border bg-background/60 flex items-center justify-between gap-2">
                            <span className="truncate">{item}</span>
                            <Badge variant="warning" className="shrink-0">Gap</Badge>
                          </div>
                        ))
                      )}
                    </div>
                  </CardContent>
                </Card>
              </div>
            </div>
          )}

          {/* ============================================================== */}
          {/* TAB 6: SECURITY & DEPENDENCY AUDIT (PHASE 17)                  */}
          {/* ============================================================== */}
          {activeTab === "Security" && (
            <SecurityDashboard
              repositoryId={activeRepoId || activeRepo?.id || null}
              repositoryName={activeRepo?.name || activeRepoId || undefined}
            />
          )}

          {/* ============================================================== */}
          {/* TAB 7: RISK POLICIES                                           */}
          {/* ============================================================== */}
          {activeTab === "Risk Policies" && (
            <div className="cr-animate-in" style={{ display: "flex", flexDirection: "column", gap: 18 }}>
              {/* Header */}
              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 16,
                  borderBottom: "1px solid #263247",
                  paddingBottom: 16,
                }}
              >
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <ShieldCheck style={{ width: 20, height: 20, color: "#398BFF" }} />
                    <h1 style={{ fontSize: 18, fontWeight: 700, color: "#F1F5F9", letterSpacing: "-0.01em", margin: 0 }}>
                      Risk Policies
                    </h1>
                  </div>
                  <p style={{ fontSize: 12, color: "#94A3B8", marginTop: 4 }}>
                    Active policy:{" "}
                    <strong style={{ color: "#F1F5F9" }}>
                      {selectedPolicy ? selectedPolicy.name : "Default Enterprise Policy"}
                    </strong>
                    {selectedPolicy?.version && (
                      <span style={{ fontFamily: "monospace", color: "#64748B", marginLeft: 6 }}>
                        (v{selectedPolicy.version})
                      </span>
                    )}
                    {selectedPolicy?.is_active && (
                      <span
                        style={{
                          marginLeft: 8,
                          fontSize: 10,
                          fontWeight: 600,
                          padding: "2px 6px",
                          borderRadius: 4,
                          background: "rgba(34, 197, 139, 0.15)",
                          color: "#22C58B",
                          border: "1px solid rgba(34, 197, 139, 0.3)",
                        }}
                      >
                        ACTIVE
                      </span>
                    )}
                  </p>
                </div>

                {/* Right Header actions: Policy Selector + Quick actions */}
                <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
                  {allPolicies.length > 1 && (
                    <div style={{ display: "flex", alignItems: "center", gap: 4, background: "#0F1520", border: "1px solid #263247", borderRadius: 6, padding: "3px 4px" }}>
                      {allPolicies.map((p) => {
                        const isSelected = selectedPolicy?.id === p.id;
                        return (
                          <button
                            key={p.id}
                            type="button"
                            onClick={() => handleSelectPolicy(p.id)}
                            style={{
                              background: isSelected ? "#398BFF" : "transparent",
                              color: isSelected ? "#FFFFFF" : "#94A3B8",
                              border: "none",
                              borderRadius: 4,
                              padding: "4px 10px",
                              fontSize: 11,
                              fontWeight: isSelected ? 600 : 500,
                              cursor: "pointer",
                              transition: "all 0.15s ease",
                            }}
                          >
                            {p.name} {p.is_active ? "★" : ""}
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {selectedPolicy && !selectedPolicy.is_active && (
                    <button
                      type="button"
                      onClick={handleActivateCurrentPolicy}
                      style={{
                        background: "transparent",
                        border: "1px solid #263247",
                        color: "#22C58B",
                        borderRadius: 6,
                        padding: "6px 12px",
                        fontSize: 12,
                        fontWeight: 500,
                        cursor: "pointer",
                      }}
                    >
                      Set Active
                    </button>
                  )}

                  <button
                    type="button"
                    onClick={handleCloneNewVersion}
                    style={{
                      background: "transparent",
                      border: "1px solid #263247",
                      color: "#94A3B8",
                      borderRadius: 6,
                      padding: "6px 12px",
                      fontSize: 12,
                      fontWeight: 500,
                      cursor: "pointer",
                      display: "flex",
                      alignItems: "center",
                      gap: 4,
                    }}
                  >
                    <Layers style={{ width: 13, height: 13, color: "#398BFF" }} />
                    <span>Clone</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setIsCompareOpen(true)}
                    style={{
                      background: "transparent",
                      border: "1px solid #263247",
                      color: "#94A3B8",
                      borderRadius: 6,
                      padding: "6px 12px",
                      fontSize: 12,
                      fontWeight: 500,
                      cursor: "pointer",
                      display: "flex",
                      alignItems: "center",
                      gap: 4,
                    }}
                  >
                    <GitCompare style={{ width: 13, height: 13, color: "#398BFF" }} />
                    <span>Compare</span>
                  </button>

                  {/* Save button: Electric Blue with Saved! feedback */}
                  <button
                    type="button"
                    onClick={handleSaveCurrentPolicy}
                    disabled={policySaving}
                    style={{
                      background: "#398BFF",
                      color: "#FFFFFF",
                      border: "none",
                      borderRadius: 6,
                      padding: "6px 14px",
                      fontSize: 12,
                      fontWeight: 600,
                      cursor: policySaving ? "not-allowed" : "pointer",
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                      transition: "background 0.15s ease",
                      boxShadow: "0 1px 3px rgba(0,0,0,0.3)",
                    }}
                  >
                    {policySaving ? (
                      <>
                        <RefreshCcw style={{ width: 13, height: 13, animation: "spin 1s linear infinite" }} />
                        <span>Saving...</span>
                      </>
                    ) : policyMessage ? (
                      <>
                        <CheckCircle2 style={{ width: 13, height: 13, color: "#FFFFFF" }} />
                        <span>Saved!</span>
                      </>
                    ) : (
                      <>
                        <Save style={{ width: 13, height: 13 }} />
                        <span>Save Policy</span>
                      </>
                    )}
                  </button>
                </div>
              </div>

              {/* Status Message */}
              {policyMessage && (
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    borderRadius: 6,
                    border: "1px solid rgba(34, 197, 139, 0.3)",
                    background: "rgba(34, 197, 139, 0.1)",
                    padding: "10px 14px",
                    fontSize: 12,
                    color: "#22C58B",
                  }}
                >
                  <CheckCircle2 style={{ width: 15, height: 15, flexShrink: 0 }} />
                  <span>{policyMessage}</span>
                </div>
              )}

              {/* Category Filter + Search bar */}
              <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
                <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6 }}>
                  {["all", "architecture", "api", "security", "testing", "database", "infrastructure"].map((cat) => {
                    const isSelected = policyCategoryFilter === cat;
                    const catBadge = cat !== "all" ? getCategoryBadgeStyle(cat) : null;
                    return (
                      <button
                        key={cat}
                        type="button"
                        onClick={() => setPolicyCategoryFilter(cat)}
                        style={{
                          background: isSelected ? (catBadge ? catBadge.bg : "#398BFF") : "#141C29",
                          color: isSelected ? (catBadge ? catBadge.color : "#FFFFFF") : "#94A3B8",
                          border: isSelected
                            ? `1px solid ${catBadge ? catBadge.border : "#398BFF"}`
                            : "1px solid #263247",
                          borderRadius: 6,
                          padding: "5px 12px",
                          fontSize: 11,
                          fontWeight: isSelected ? 600 : 500,
                          textTransform: "capitalize",
                          cursor: "pointer",
                          transition: "all 0.15s ease",
                        }}
                      >
                        {cat}
                      </button>
                    );
                  })}
                </div>

                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    background: "#141C29",
                    border: "1px solid #263247",
                    borderRadius: 6,
                    padding: "6px 12px",
                  }}
                >
                  <Search style={{ width: 13, height: 13, color: "#64748B" }} />
                  <input
                    type="text"
                    placeholder="Search policy rules..."
                    value={policySearchQuery}
                    onChange={(e) => setPolicySearchQuery(e.target.value)}
                    style={{
                      background: "transparent",
                      border: "none",
                      outline: "none",
                      color: "#F1F5F9",
                      fontSize: 12,
                      width: 180,
                    }}
                  />
                </div>
              </div>

              {/* Rules List Header */}
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "0 4px" }}>
                <div style={{ fontSize: 11, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                  Policy Rules ({editingRules.length} total · {editingRules.filter((r) => r.enabled).length} enabled)
                </div>
              </div>

              {/* Rules List Container */}
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {(() => {
                  const filteredRules = editingRules.filter((r) => {
                    const cat = (r.category || "architecture").toLowerCase();
                    if (policyCategoryFilter !== "all" && cat !== policyCategoryFilter.toLowerCase()) return false;
                    if (policySearchQuery.trim()) {
                      const q = policySearchQuery.toLowerCase();
                      return (
                        (r.name || "").toLowerCase().includes(q) ||
                        (r.signal || "").toLowerCase().includes(q) ||
                        (r.description || "").toLowerCase().includes(q)
                      );
                    }
                    return true;
                  });

                  if (filteredRules.length === 0) {
                    return (
                      <div
                        style={{
                          background: "#141C29",
                          border: "1px dashed #263247",
                          borderRadius: 8,
                          padding: "48px 24px",
                          textAlign: "center",
                        }}
                      >
                        <ShieldCheck style={{ width: 32, height: 32, color: "#64748B", margin: "0 auto 10px" }} />
                        <div style={{ fontSize: 13, fontWeight: 600, color: "#F1F5F9", marginBottom: 4 }}>
                          {editingRules.length === 0 ? "No Policy Rules Loaded" : "No Matching Policy Rules"}
                        </div>
                        <p style={{ fontSize: 12, color: "#94A3B8", maxWidth: 360, margin: "0 auto 14px" }}>
                          {editingRules.length === 0
                            ? "No active risk rules found in policy. Load the standard ChangeRadar default rules to begin configuring gates."
                            : "No rules match the current category filter or search query. Reset your filters to view all rules."}
                        </p>
                        {editingRules.length === 0 ? (
                          <button
                            type="button"
                            onClick={() => setEditingRules(DEFAULT_FALLBACK_RULES)}
                            style={{
                              background: "#398BFF",
                              color: "#FFFFFF",
                              border: "none",
                              borderRadius: 6,
                              padding: "6px 14px",
                              fontSize: 12,
                              fontWeight: 500,
                              cursor: "pointer",
                            }}
                          >
                            Load Default Rules
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => {
                              setPolicySearchQuery("");
                              setPolicyCategoryFilter("all");
                            }}
                            style={{
                              background: "transparent",
                              border: "1px solid #263247",
                              color: "#94A3B8",
                              borderRadius: 6,
                              padding: "6px 14px",
                              fontSize: 12,
                              cursor: "pointer",
                            }}
                          >
                            Reset Rule Filters
                          </button>
                        )}
                      </div>
                    );
                  }

                  return filteredRules.map((rule) => (
                    <PolicyRuleCard
                      key={rule.signal}
                      rule={rule}
                      onWeightChange={(newWeight) => {
                        const updated = [...editingRules];
                        const idx = updated.findIndex((r) => r.signal === rule.signal);
                        if (idx !== -1) {
                          updated[idx].weight = newWeight;
                          setEditingRules(updated);
                        }
                      }}
                      onToggleEnabled={(enabled) => {
                        const updated = [...editingRules];
                        const idx = updated.findIndex((r) => r.signal === rule.signal);
                        if (idx !== -1) {
                          updated[idx].enabled = enabled;
                          setEditingRules(updated);
                        }
                      }}
                      onDeleteCustom={
                        rule.custom
                          ? () => setEditingRules(editingRules.filter((r) => r.signal !== rule.signal))
                          : undefined
                      }
                    />
                  ));
                })()}
              </div>

              {/* Bottom Area: Add Rule / Import / Export buttons */}
              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  paddingTop: 12,
                  borderTop: "1px solid #263247",
                }}
              >
                <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
                  <button
                    type="button"
                    onClick={() => setIsAddRuleOpen(true)}
                    style={{
                      background: "transparent",
                      border: "1px solid #263247",
                      color: "#F1F5F9",
                      borderRadius: 6,
                      padding: "6px 12px",
                      fontSize: 12,
                      fontWeight: 500,
                      cursor: "pointer",
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                    }}
                  >
                    <Plus style={{ width: 13, height: 13, color: "#22C58B" }} />
                    <span>Add Custom Rule</span>
                  </button>

                  <label
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                      background: "transparent",
                      border: "1px solid #263247",
                      color: "#94A3B8",
                      borderRadius: 6,
                      padding: "6px 12px",
                      fontSize: 12,
                      fontWeight: 500,
                      cursor: "pointer",
                    }}
                  >
                    <Upload style={{ width: 13, height: 13, color: "#398BFF" }} />
                    <span>Import JSON</span>
                    <input type="file" accept=".json" onChange={handleImportPolicyJson} style={{ display: "none" }} />
                  </label>

                  <button
                    type="button"
                    onClick={handleExportPolicyJson}
                    style={{
                      background: "transparent",
                      border: "1px solid #263247",
                      color: "#94A3B8",
                      borderRadius: 6,
                      padding: "6px 12px",
                      fontSize: 12,
                      fontWeight: 500,
                      cursor: "pointer",
                      display: "flex",
                      alignItems: "center",
                      gap: 6,
                    }}
                  >
                    <Download style={{ width: 13, height: 13 }} />
                    <span>Export JSON</span>
                  </button>
                </div>

                {/* Save button also duplicated at bottom for convenience */}
                <button
                  type="button"
                  onClick={handleSaveCurrentPolicy}
                  disabled={policySaving}
                  style={{
                    background: "#398BFF",
                    color: "#FFFFFF",
                    border: "none",
                    borderRadius: 6,
                    padding: "7px 16px",
                    fontSize: 12,
                    fontWeight: 600,
                    cursor: policySaving ? "not-allowed" : "pointer",
                    display: "flex",
                    alignItems: "center",
                    gap: 6,
                  }}
                >
                  {policySaving ? (
                    <>
                      <RefreshCcw style={{ width: 13, height: 13, animation: "spin 1s linear infinite" }} />
                      <span>Saving...</span>
                    </>
                  ) : policyMessage ? (
                    <>
                      <CheckCircle2 style={{ width: 13, height: 13, color: "#FFFFFF" }} />
                      <span>Saved!</span>
                    </>
                  ) : (
                    <>
                      <Save style={{ width: 13, height: 13 }} />
                      <span>Save Policy</span>
                    </>
                  )}
                </button>
              </div>

              {/* MODAL 1: ADD CUSTOM RULE */}
              {isAddRuleOpen && (
                <div
                  style={{
                    position: "fixed",
                    inset: 0,
                    zIndex: 50,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    background: "rgba(0,0,0,0.7)",
                    backdropFilter: "blur(4px)",
                    padding: 16,
                  }}
                >
                  <div
                    style={{
                      width: "100%",
                      maxWidth: 500,
                      background: "#141C29",
                      border: "1px solid #263247",
                      borderRadius: 10,
                      padding: 20,
                      boxShadow: "0 20px 40px rgba(0,0,0,0.5)",
                      display: "flex",
                      flexDirection: "column",
                      gap: 14,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", borderBottom: "1px solid #263247", paddingBottom: 12 }}>
                      <h3 style={{ fontSize: 14, fontWeight: 600, color: "#F1F5F9", margin: 0 }}>Add Custom Risk Rule</h3>
                      <button onClick={() => setIsAddRuleOpen(false)} style={{ background: "transparent", border: "none", color: "#94A3B8", cursor: "pointer" }}>
                        <X style={{ width: 16, height: 16 }} />
                      </button>
                    </div>

                    <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 12 }}>
                      <div>
                        <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 4 }}>Rule Name</label>
                        <input
                          type="text"
                          placeholder="e.g. Sensitive Payment Gateway Mutation"
                          value={newRuleName}
                          onChange={(e) => {
                            setNewRuleName(e.target.value);
                            setNewRuleSignal(e.target.value.toLowerCase().replace(/[^a-z0-9]/g, "_"));
                          }}
                          style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", padding: "7px 10px", fontSize: 12, outline: "none", boxSizing: "border-box" }}
                        />
                      </div>

                      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                        <div>
                          <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 4 }}>Signal Code</label>
                          <input
                            type="text"
                            value={newRuleSignal}
                            onChange={(e) => setNewRuleSignal(e.target.value)}
                            style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", padding: "7px 10px", fontSize: 12, fontFamily: "monospace", outline: "none", boxSizing: "border-box" }}
                          />
                        </div>
                        <div>
                          <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 4 }}>Category</label>
                          <select
                            value={newRuleCategory}
                            onChange={(e) => setNewRuleCategory(e.target.value)}
                            style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", padding: "7px 10px", fontSize: 12, outline: "none", boxSizing: "border-box" }}
                          >
                            <option value="security">Security</option>
                            <option value="database">Database</option>
                            <option value="api">API</option>
                            <option value="infrastructure">Infrastructure</option>
                            <option value="architecture">Architecture</option>
                            <option value="testing">Testing</option>
                          </select>
                        </div>
                      </div>

                      <div>
                        <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 4 }}>Description</label>
                        <textarea
                          value={newRuleDesc}
                          onChange={(e) => setNewRuleDesc(e.target.value)}
                          rows={2}
                          style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", padding: "7px 10px", fontSize: 12, outline: "none", resize: "none", boxSizing: "border-box" }}
                        />
                      </div>

                      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                        <div>
                          <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 4 }}>Path Markers</label>
                          <input
                            type="text"
                            placeholder="payment/, checkout"
                            value={newRuleMarkers}
                            onChange={(e) => setNewRuleMarkers(e.target.value)}
                            style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", padding: "7px 10px", fontSize: 12, fontFamily: "monospace", outline: "none", boxSizing: "border-box" }}
                          />
                        </div>
                        <div>
                          <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 4 }}>Extensions</label>
                          <input
                            type="text"
                            placeholder=".sql, .env"
                            value={newRuleExts}
                            onChange={(e) => setNewRuleExts(e.target.value)}
                            style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", padding: "7px 10px", fontSize: 12, fontFamily: "monospace", outline: "none", boxSizing: "border-box" }}
                          />
                        </div>
                      </div>

                      <div style={{ display: "grid", gridTemplateColumns: "120px 1fr", gap: 10 }}>
                        <div>
                          <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 4 }}>Weight (pts)</label>
                          <input
                            type="number"
                            step="1"
                            min="-100"
                            max="100"
                            value={newRuleWeight}
                            onChange={(e) => setNewRuleWeight(parseFloat(e.target.value) || 0)}
                            style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", padding: "7px 10px", fontSize: 12, fontFamily: "monospace", outline: "none", boxSizing: "border-box" }}
                          />
                        </div>
                        <div>
                          <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 4 }}>Remediation Recommendation</label>
                          <input
                            type="text"
                            placeholder="e.g. Run integration tests"
                            value={newRuleRec}
                            onChange={(e) => setNewRuleRec(e.target.value)}
                            style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", padding: "7px 10px", fontSize: 12, outline: "none", boxSizing: "border-box" }}
                          />
                        </div>
                      </div>
                    </div>

                    <div style={{ display: "flex", alignItems: "center", justifyContent: "flex-end", gap: 8, borderTop: "1px solid #263247", paddingTop: 12 }}>
                      <button
                        type="button"
                        onClick={() => setIsAddRuleOpen(false)}
                        style={{ background: "transparent", border: "1px solid #263247", color: "#94A3B8", borderRadius: 6, padding: "6px 12px", fontSize: 12, cursor: "pointer" }}
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        onClick={handleAddCustomRuleSubmit}
                        style={{ background: "#398BFF", border: "none", color: "#FFFFFF", borderRadius: 6, padding: "6px 14px", fontSize: 12, fontWeight: 600, cursor: "pointer" }}
                      >
                        Add Rule
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {/* MODAL 2: COMPARE POLICY VERSIONS */}
              {isCompareOpen && (
                <div
                  style={{
                    position: "fixed",
                    inset: 0,
                    zIndex: 50,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    background: "rgba(0,0,0,0.7)",
                    backdropFilter: "blur(4px)",
                    padding: 16,
                  }}
                >
                  <div
                    style={{
                      width: "100%",
                      maxWidth: 580,
                      maxHeight: "85vh",
                      background: "#141C29",
                      border: "1px solid #263247",
                      borderRadius: 10,
                      padding: 20,
                      boxShadow: "0 20px 40px rgba(0,0,0,0.5)",
                      display: "flex",
                      flexDirection: "column",
                      gap: 14,
                      overflowY: "auto",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", borderBottom: "1px solid #263247", paddingBottom: 12 }}>
                      <h3 style={{ fontSize: 14, fontWeight: 600, color: "#F1F5F9", margin: 0, display: "flex", alignItems: "center", gap: 8 }}>
                        <GitCompare style={{ width: 16, height: 16, color: "#398BFF" }} />
                        <span>Compare Policy Versions</span>
                      </h3>
                      <button onClick={() => setIsCompareOpen(false)} style={{ background: "transparent", border: "none", color: "#94A3B8", cursor: "pointer" }}>
                        <X style={{ width: 16, height: 16 }} />
                      </button>
                    </div>

                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, fontSize: 12 }}>
                      <div>
                        <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 4 }}>Baseline Version (A)</label>
                        <select
                          value={comparePolicyAId}
                          onChange={(e) => setComparePolicyAId(e.target.value)}
                          style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", padding: "7px 10px", fontSize: 12, outline: "none", boxSizing: "border-box" }}
                        >
                          <option value="">Select Version A...</option>
                          {allPolicies.map((p) => (
                            <option key={p.id} value={p.id}>{p.name} ({p.version})</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label style={{ fontSize: 11, fontWeight: 500, color: "#94A3B8", display: "block", marginBottom: 4 }}>Target Version (B)</label>
                        <select
                          value={comparePolicyBId}
                          onChange={(e) => setComparePolicyBId(e.target.value)}
                          style={{ width: "100%", background: "#0F1520", border: "1px solid #263247", borderRadius: 6, color: "#F1F5F9", padding: "7px 10px", fontSize: 12, outline: "none", boxSizing: "border-box" }}
                        >
                          <option value="">Select Version B...</option>
                          {allPolicies.map((p) => (
                            <option key={p.id} value={p.id}>{p.name} ({p.version})</option>
                          ))}
                        </select>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={handleCompareSubmit}
                      style={{
                        background: "#398BFF",
                        color: "#FFFFFF",
                        border: "none",
                        borderRadius: 6,
                        padding: "8px 14px",
                        fontSize: 12,
                        fontWeight: 600,
                        cursor: "pointer",
                      }}
                    >
                      Run Version Diff Comparison
                    </button>

                    {comparisonData && (
                      <div style={{ display: "flex", flexDirection: "column", gap: 12, borderTop: "1px solid #263247", paddingTop: 12 }}>
                        <div style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9" }}>
                          Comparison: {comparisonData.policy_a_version} → {comparisonData.policy_b_version}
                        </div>

                        {comparisonData.weight_changes && comparisonData.weight_changes.length > 0 && (
                          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                            <div style={{ fontSize: 11, fontWeight: 600, color: "#F5B942", textTransform: "uppercase" }}>
                              Weight Adjustments ({comparisonData.weight_changes.length})
                            </div>
                            {comparisonData.weight_changes.map((wc) => (
                              <div
                                key={wc.signal}
                                style={{
                                  background: "#0F1520",
                                  border: "1px solid #263247",
                                  borderRadius: 6,
                                  padding: "8px 12px",
                                  display: "flex",
                                  alignItems: "center",
                                  justifyContent: "space-between",
                                  fontSize: 12,
                                  fontFamily: "monospace",
                                }}
                              >
                                <span style={{ color: "#F1F5F9" }}>{wc.name || wc.signal}</span>
                                <span>
                                  <span style={{ color: "#94A3B8" }}>{wc.old_weight} pts</span>
                                  <span style={{ color: "#64748B", margin: "0 6px" }}>→</span>
                                  <strong style={{ color: "#F5B942" }}>{wc.new_weight} pts</strong>
                                </span>
                              </div>
                            ))}
                          </div>
                        )}

                        {comparisonData.status_changes && comparisonData.status_changes.length > 0 && (
                          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                            <div style={{ fontSize: 11, fontWeight: 600, color: "#398BFF", textTransform: "uppercase" }}>
                              Status Changes ({comparisonData.status_changes.length})
                            </div>
                            {comparisonData.status_changes.map((sc) => (
                              <div
                                key={sc.signal}
                                style={{
                                  background: "#0F1520",
                                  border: "1px solid #263247",
                                  borderRadius: 6,
                                  padding: "8px 12px",
                                  display: "flex",
                                  alignItems: "center",
                                  justifyContent: "space-between",
                                  fontSize: 12,
                                }}
                              >
                                <span style={{ color: "#F1F5F9" }}>{sc.name || sc.signal}</span>
                                <span
                                  style={{
                                    fontSize: 10,
                                    fontWeight: 600,
                                    padding: "2px 6px",
                                    borderRadius: 4,
                                    background: sc.new_enabled ? "rgba(34, 197, 139, 0.15)" : "rgba(100, 116, 139, 0.15)",
                                    color: sc.new_enabled ? "#22C58B" : "#94A3B8",
                                    border: `1px solid ${sc.new_enabled ? "rgba(34, 197, 139, 0.3)" : "rgba(100, 116, 139, 0.3)"}`,
                                  }}
                                >
                                  {sc.old_enabled ? "Enabled" : "Disabled"} → {sc.new_enabled ? "Enabled" : "Disabled"}
                                </span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* ============================================================== */}
          {/* TAB 8: ARCHITECTURE & ANALYSIS INSIGHTS                         */}
          {/* ============================================================== */}
          {(activeTab === "Architecture Insights" || activeTab === "AI Insights") && (
            <div className="cr-animate-in" style={{ display: "flex", flexDirection: "column", gap: 18 }}>
              {/* Header */}
              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 16,
                  borderBottom: "1px solid #263247",
                  paddingBottom: 16,
                }}
              >
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <Layers style={{ width: 20, height: 20, color: "#398BFF" }} />
                    <h1 style={{ fontSize: 18, fontWeight: 700, color: "#F1F5F9", letterSpacing: "-0.01em", margin: 0 }}>
                      Analysis Insights
                    </h1>
                  </div>
                  <p style={{ fontSize: 12, color: "#94A3B8", marginTop: 4 }}>
                    Deterministic architectural findings, risk explanations, and evidence-based recommendations.
                  </p>
                </div>

                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  {latestAnalysis && (
                    <button
                      type="button"
                      onClick={handleCopyReport}
                      style={{
                        background: "transparent",
                        border: "1px solid #263247",
                        color: "#94A3B8",
                        borderRadius: 6,
                        padding: "6px 12px",
                        fontSize: 12,
                        cursor: "pointer",
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                      }}
                    >
                      {copied ? <Check style={{ width: 13, height: 13, color: "#22C58B" }} /> : <Copy style={{ width: 13, height: 13 }} />}
                      <span>{copied ? "Copied" : "Copy Report"}</span>
                    </button>
                  )}
                  <span
                    style={{
                      fontSize: 10,
                      fontWeight: 600,
                      fontFamily: "monospace",
                      padding: "4px 8px",
                      borderRadius: 4,
                      background: "rgba(57, 139, 255, 0.12)",
                      color: "#398BFF",
                      border: "1px solid rgba(57, 139, 255, 0.25)",
                    }}
                  >
                    Deterministic Engine
                  </span>
                </div>
              </div>

              {latestAnalysis ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
                  {/* Top Key Metrics Strip: Balanced 5-Column Grid */}
                  <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3.5">
                    {/* 1. Target */}
                    <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "14px 16px", display: "flex", flexDirection: "column", justifyContent: "space-between", minHeight: 92 }}>
                      <div style={{ fontSize: 10, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                        Analysis Target
                      </div>
                      <div style={{ fontSize: 13, fontWeight: 700, fontFamily: "monospace", color: "#398BFF", marginTop: 4, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={latestAnalysis.id}>
                        {latestAnalysis.id}
                      </div>
                      <div style={{ fontSize: 10, color: "#94A3B8", marginTop: 2 }}>
                        Trigger: {latestAnalysis.trigger || "manual"}
                      </div>
                    </div>

                    {/* 2. Risk Score */}
                    <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "14px 16px", display: "flex", flexDirection: "column", justifyContent: "space-between", minHeight: 92 }}>
                      <div style={{ fontSize: 10, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                        Risk Score
                      </div>
                      <div style={{ display: "flex", alignItems: "baseline", gap: 6, marginTop: 4 }}>
                        <span style={{ fontSize: 20, fontWeight: 700, fontFamily: "monospace", color: "#F1F5F9" }}>
                          {Math.round(latestAnalysis.risk.score)}
                        </span>
                        <span style={{ fontSize: 11, color: "#64748B" }}>/ 100</span>
                        <span
                          style={{
                            fontSize: 10,
                            fontWeight: 700,
                            textTransform: "uppercase",
                            padding: "1px 6px",
                            borderRadius: 4,
                            marginLeft: "auto",
                            background:
                              String(latestAnalysis.risk.level).toLowerCase() === "critical"
                                ? "rgba(240, 100, 100, 0.15)"
                                : String(latestAnalysis.risk.level).toLowerCase() === "high"
                                ? "rgba(249, 115, 22, 0.15)"
                                : String(latestAnalysis.risk.level).toLowerCase() === "medium"
                                ? "rgba(245, 185, 66, 0.15)"
                                : "rgba(34, 197, 139, 0.15)",
                            color:
                              String(latestAnalysis.risk.level).toLowerCase() === "critical"
                                ? "#F06464"
                                : String(latestAnalysis.risk.level).toLowerCase() === "high"
                                ? "#F97316"
                                : String(latestAnalysis.risk.level).toLowerCase() === "medium"
                                ? "#F5B942"
                                : "#22C58B",
                            border: `1px solid ${
                              String(latestAnalysis.risk.level).toLowerCase() === "critical"
                                ? "rgba(240, 100, 100, 0.3)"
                                : String(latestAnalysis.risk.level).toLowerCase() === "high"
                                ? "rgba(249, 115, 22, 0.3)"
                                : String(latestAnalysis.risk.level).toLowerCase() === "medium"
                                ? "rgba(245, 185, 66, 0.3)"
                                : "rgba(34, 197, 139, 0.3)"
                            }`,
                          }}
                        >
                          {latestAnalysis.risk.level}
                        </span>
                      </div>
                      <div style={{ fontSize: 10, color: "#94A3B8", marginTop: 2 }}>
                        Policy Gate: {latestAnalysis.risk.score >= 60 ? "BLOCKED" : latestAnalysis.risk.score >= 30 ? "WARNING" : "PASSED"}
                      </div>
                    </div>

                    {/* 3. Changed Files */}
                    <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "14px 16px", display: "flex", flexDirection: "column", justifyContent: "space-between", minHeight: 92 }}>
                      <div style={{ fontSize: 10, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                        Changed Files
                      </div>
                      <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "monospace", color: "#F1F5F9", marginTop: 4 }}>
                        {latestAnalysis.changed_files.length}
                      </div>
                      <div style={{ fontSize: 10, color: "#94A3B8", marginTop: 2 }}>
                        Modified source paths
                      </div>
                    </div>

                    {/* 4. Affected Modules */}
                    <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "14px 16px", display: "flex", flexDirection: "column", justifyContent: "space-between", minHeight: 92 }}>
                      <div style={{ fontSize: 10, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                        Affected Modules
                      </div>
                      <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "monospace", color: "#F1F5F9", marginTop: 4 }}>
                        {latestAnalysis.impacted_modules.length}
                      </div>
                      <div style={{ fontSize: 10, color: "#94A3B8", marginTop: 2 }}>
                        Downstream packages
                      </div>
                    </div>

                    {/* 5. Blast Radius */}
                    <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "14px 16px", display: "flex", flexDirection: "column", justifyContent: "space-between", minHeight: 92 }}>
                      <div style={{ fontSize: 10, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                        Blast Radius
                      </div>
                      <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "monospace", color: "#F5B942", marginTop: 4 }}>
                        {latestAnalysis.impact_metrics?.total_blast_radius ?? latestAnalysis.dependency_graph?.nodes?.length ?? 0}
                      </div>
                      <div style={{ fontSize: 10, color: "#94A3B8", marginTop: 2 }}>
                        Direct + transitive reach
                      </div>
                    </div>
                  </div>

                  {/* Top-Aligned 2-Column Grid: Evaluation Findings (Left) & Architectural Recommendations (Right) */}
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
                    {/* Left Column: Analysis Evaluation Box */}
                    <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "18px 20px", display: "flex", flexDirection: "column", gap: 14 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <FileCode style={{ width: 15, height: 15, color: "#398BFF" }} />
                        <span style={{ fontSize: 13, fontWeight: 600, color: "#F1F5F9" }}>
                          Deterministic Risk &amp; Architecture Evaluation
                        </span>
                      </div>

                      <div style={{ background: "#0F1520", border: "1px solid #263247", borderRadius: 6, padding: 14 }}>
                        <div style={{ fontSize: 11, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 6 }}>
                          Evaluation Summary
                        </div>
                        <p style={{ fontSize: 12, color: "#F1F5F9", lineHeight: 1.6, margin: 0 }}>
                          {latestAnalysis.risk.score_description ||
                            "Change impact evaluated deterministically using modified AST symbols, call graph blast radius depth, and configured RiskPolicy rules."}
                        </p>

                        {latestAnalysis.ai_report && (
                          <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid #1D293B" }}>
                            <div style={{ fontSize: 11, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 6 }}>
                              Structured Findings
                            </div>
                            <pre style={{ fontSize: 11, fontFamily: "monospace", color: "#94A3B8", whiteSpace: "pre-wrap", margin: 0, maxHeight: 180, overflowY: "auto", lineHeight: 1.5 }}>
                              {latestAnalysis.ai_report}
                            </pre>
                          </div>
                        )}
                      </div>

                      {/* Triggered Rules Breakdown */}
                      {latestAnalysis.risk.risk_breakdown && latestAnalysis.risk.risk_breakdown.length > 0 && (
                        <div>
                          <div style={{ fontSize: 11, fontWeight: 600, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 8 }}>
                            Triggered Risk Signals ({latestAnalysis.risk.risk_breakdown.length})
                          </div>
                          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                            {latestAnalysis.risk.risk_breakdown.map((item, idx) => (
                              <div
                                key={idx}
                                style={{
                                  background: "#0F1520",
                                  border: "1px solid #263247",
                                  borderRadius: 6,
                                  padding: "8px 12px",
                                  display: "flex",
                                  alignItems: "center",
                                  justifyContent: "space-between",
                                  gap: 12,
                                }}
                              >
                                <div style={{ minWidth: 0 }}>
                                  <div style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9", display: "flex", alignItems: "center", gap: 6 }}>
                                    <span>{item.name || item.rule}</span>
                                    <span
                                      style={{
                                        fontSize: 9,
                                        fontWeight: 600,
                                        textTransform: "uppercase",
                                        padding: "1px 5px",
                                        borderRadius: 3,
                                        background: "rgba(57, 139, 255, 0.15)",
                                        color: "#398BFF",
                                      }}
                                    >
                                      {item.category || "rule"}
                                    </span>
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
                        </div>
                      )}
                    </div>

                    {/* Right Column: Architectural Recommendations */}
                    <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "18px 20px", display: "flex", flexDirection: "column", gap: 14 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <CheckCircle2 style={{ width: 15, height: 15, color: "#22C58B" }} />
                        <span style={{ fontSize: 13, fontWeight: 600, color: "#F1F5F9" }}>
                          Architectural Recommendations
                        </span>
                      </div>

                      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                        {latestAnalysis.risk.recommendations && latestAnalysis.risk.recommendations.length > 0 ? (
                          latestAnalysis.risk.recommendations.map((rec, idx) => (
                            <div
                              key={idx}
                              style={{
                                background: "#0F1520",
                                border: "1px solid #263247",
                                borderRadius: 6,
                                padding: 12,
                                display: "flex",
                                flexDirection: "column",
                                gap: 4,
                              }}
                            >
                              <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, fontWeight: 600, color: "#22C58B" }}>
                                <CheckCircle2 style={{ width: 12, height: 12, flexShrink: 0 }} />
                                <span>{rec.statement_type || "RECOMMENDATION"}</span>
                              </div>
                              <p style={{ fontSize: 11, color: "#F1F5F9", lineHeight: 1.5, margin: 0 }}>
                                {rec.claim}
                              </p>
                              {rec.source_evidence && (
                                <div style={{ fontSize: 10, fontFamily: "monospace", color: "#64748B", marginTop: 2 }}>
                                  {rec.source_evidence}
                                </div>
                              )}
                            </div>
                          ))
                        ) : latestAnalysis.risk.risk_breakdown && latestAnalysis.risk.risk_breakdown.some((r) => r.recommendation) ? (
                          latestAnalysis.risk.risk_breakdown
                            .filter((r) => r.recommendation)
                            .slice(0, 5)
                            .map((item, idx) => (
                              <div
                                key={idx}
                                style={{
                                  background: "#0F1520",
                                  border: "1px solid #263247",
                                  borderRadius: 6,
                                  padding: 12,
                                  display: "flex",
                                  flexDirection: "column",
                                  gap: 4,
                                }}
                              >
                                <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, fontWeight: 600, color: "#F5B942" }}>
                                  <AlertTriangle style={{ width: 12, height: 12, flexShrink: 0 }} />
                                  <span>{item.name || item.rule}</span>
                                </div>
                                <p style={{ fontSize: 11, color: "#F1F5F9", lineHeight: 1.5, margin: 0 }}>
                                  {item.recommendation}
                                </p>
                              </div>
                            ))
                        ) : (
                          <div
                            style={{
                              background: "#0F1520",
                              border: "1px dashed #263247",
                              borderRadius: 6,
                              padding: "36px 16px",
                              textAlign: "center",
                            }}
                          >
                            <CheckCircle2 style={{ width: 24, height: 24, color: "#22C58B", margin: "0 auto 8px" }} />
                            <div style={{ fontSize: 12, fontWeight: 600, color: "#F1F5F9" }}>
                              All Clear: No Violations
                            </div>
                            <p style={{ fontSize: 11, color: "#94A3B8", marginTop: 4, margin: 0 }}>
                              No high-risk architectural violations or breaking changes detected.
                            </p>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Full-Width Repository Architecture Health Section */}
                  <div style={{ background: "#141C29", border: "1px solid #263247", borderRadius: 8, padding: "18px 20px", display: "flex", flexDirection: "column", gap: 14 }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <Boxes style={{ width: 15, height: 15, color: "#398BFF" }} />
                        <span style={{ fontSize: 13, fontWeight: 600, color: "#F1F5F9" }}>
                          Repository Architecture Health
                        </span>
                        <span style={{ fontSize: 11, color: "#64748B" }}>
                          System-wide structural coupling and maintainability metrics
                        </span>
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        {healthMetrics?.quality_gate?.analysis_quality && (
                          <span
                            style={{
                              fontSize: 10,
                              fontWeight: 600,
                              padding: "2px 8px",
                              borderRadius: 4,
                              background: "rgba(34, 197, 139, 0.15)",
                              color: "#22C58B",
                              border: "1px solid rgba(34, 197, 139, 0.3)",
                            }}
                          >
                            Gate: {healthMetrics.quality_gate.analysis_quality}
                          </span>
                        )}
                        <button
                          onClick={() => setActiveTab("Modules")}
                          style={{
                            background: "transparent",
                            border: "1px solid #263247",
                            borderRadius: 5,
                            color: "#398BFF",
                            fontSize: 11,
                            fontWeight: 500,
                            padding: "4px 8px",
                            cursor: "pointer",
                            display: "flex",
                            alignItems: "center",
                            gap: 4,
                          }}
                        >
                          Deep Inspection <ArrowRight style={{ width: 11, height: 11 }} />
                        </button>
                      </div>
                    </div>

                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
                      <div style={{ background: "#0F1520", border: "1px solid #263247", borderRadius: 6, padding: "12px 14px", display: "flex", flexDirection: "column", justifyContent: "space-between", minHeight: 74 }}>
                        <div style={{ fontSize: 10, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em", fontWeight: 600 }}>Total Files</div>
                        <div style={{ fontSize: 18, fontWeight: 700, fontFamily: "monospace", color: "#F1F5F9", marginTop: 4 }}>
                          {healthMetrics?.total_files ?? "--"}
                        </div>
                        <div style={{ fontSize: 10, color: "#94A3B8", marginTop: 2 }}>Source modules indexed</div>
                      </div>

                      <div style={{ background: "#0F1520", border: "1px solid #263247", borderRadius: 6, padding: "12px 14px", display: "flex", flexDirection: "column", justifyContent: "space-between", minHeight: 74 }}>
                        <div style={{ fontSize: 10, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em", fontWeight: 600 }}>File Import Cycles</div>
                        <div
                          style={{
                            fontSize: 18,
                            fontWeight: 700,
                            fontFamily: "monospace",
                            color:
                              healthMetrics?.circular_dependencies && healthMetrics.circular_dependencies.length > 0
                                ? "#F06464"
                                : "#22C58B",
                            marginTop: 4,
                          }}
                        >
                          {healthMetrics?.circular_dependencies !== null && healthMetrics?.circular_dependencies !== undefined
                            ? healthMetrics.circular_dependencies.length
                            : 0}
                        </div>
                        <div style={{ fontSize: 10, color: "#94A3B8", marginTop: 2 }}>Direct import loops</div>
                      </div>

                      <div style={{ background: "#0F1520", border: "1px solid #263247", borderRadius: 6, padding: "12px 14px", display: "flex", flexDirection: "column", justifyContent: "space-between", minHeight: 74 }}>
                        <div style={{ fontSize: 10, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em", fontWeight: 600 }}>Orphan Candidates</div>
                        <div style={{ fontSize: 18, fontWeight: 700, fontFamily: "monospace", color: "#F5B942", marginTop: 4 }}>
                          {healthMetrics?.potential_orphan_candidates?.length ?? healthMetrics?.orphan_modules?.length ?? 0}
                        </div>
                        <div style={{ fontSize: 10, color: "#94A3B8", marginTop: 2 }}>0 incoming dependencies</div>
                      </div>

                      <div style={{ background: "#0F1520", border: "1px solid #263247", borderRadius: 6, padding: "12px 14px", display: "flex", flexDirection: "column", justifyContent: "space-between", minHeight: 74 }}>
                        <div style={{ fontSize: 10, color: "#64748B", textTransform: "uppercase", letterSpacing: "0.06em", fontWeight: 600 }}>Test Gaps</div>
                        <div style={{ fontSize: 18, fontWeight: 700, fontFamily: "monospace", color: "#F5B942", marginTop: 4 }}>
                          {healthMetrics?.potential_test_gaps?.length ?? healthMetrics?.test_coverage_gaps?.length ?? 0}
                        </div>
                        <div style={{ fontSize: 10, color: "#94A3B8", marginTop: 2 }}>Missing test coverage</div>
                      </div>
                    </div>
                  </div>
                </div>
              ) : (
                /* Clean Empty State */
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
                    <Layers style={{ width: 22, height: 22, color: "#398BFF" }} />
                  </div>
                  <h3 style={{ fontSize: 14, fontWeight: 600, color: "#F1F5F9", marginBottom: 6 }}>
                    Run an analysis to see architecture insights
                  </h3>
                  <p style={{ fontSize: 12, color: "#94A3B8", maxWidth: 380, margin: "0 auto 16px", lineHeight: 1.5 }}>
                    Execute a change-impact investigation on the Radar dashboard to evaluate architecture health, caller depth, and risk policy gates.
                  </p>
                  <button
                    type="button"
                    onClick={() => setActiveTab("Dashboard")}
                    style={{
                      background: "#398BFF",
                      color: "#FFFFFF",
                      border: "none",
                      borderRadius: 6,
                      padding: "7px 16px",
                      fontSize: 12,
                      fontWeight: 600,
                      cursor: "pointer",
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 6,
                    }}
                  >
                    <Radar style={{ width: 14, height: 14 }} />
                    <span>Go to Radar Dashboard</span>
                  </button>
                </div>
              )}
            </div>
          )}

          {/* ============================================================== */}
          {/* TAB 8: SETTINGS                                                */}
          {/* ============================================================== */}
          {activeTab === "Settings" && (
            <SettingsTab
              repositories={repositories}
              activeRepoId={activeRepoId}
              activeRepo={activeRepo}
              setActiveRepoId={setActiveRepoId}
              setActiveTab={setActiveTab}
              setRepositories={setRepositories}
              setAnalyses={setAnalyses}
              setKnowledgeGraph={setKnowledgeGraph}
              setApiError={setApiError}
            />
          )}
        </div>
      </section>

      {/* Repository Onboarding & Analysis Job Modal */}
      <RepoAnalyzerModal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        repositories={repositories}
        activeRepoId={activeRepoId}
        onJobStarted={(jobId, repoId) => {
          setActiveJobId(jobId);
          setActiveRepoId(repoId);
        }}
        onRepoRegistered={(repoId) => {
          void fetchDashboardData(repoId);
        }}
        onAnalysisComplete={(result, repoId) => {
          setActiveRepoId(repoId);
          setAnalyses((prev) => [result, ...prev.filter((a) => a.id !== result.id)]);
          setSelectedAnalysisId(result.id);
          setActiveTab("Analyses");
        }}
      />

      {/* Traceable Rule Evidence Inspector Modal */}
      {selectedRuleModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4"
          onClick={() => setSelectedRuleModal(null)}
        >
          <div
            className="w-full max-w-lg rounded-xl border border-border bg-surface p-6 shadow-2xl space-y-4 text-xs"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-border pb-3">
              <div>
                <h3 className="text-base font-semibold text-primary">
                  {selectedRuleModal.name || selectedRuleModal.rule}
                </h3>
                <span className="font-mono text-[10px] text-muted-foreground">{selectedRuleModal.rule}</span>
                <div className="flex items-center gap-2 mt-1">
                  <span className="text-muted-foreground uppercase text-[10px] tracking-wider">
                    Category: {selectedRuleModal.category} · Points: +{selectedRuleModal.points}
                  </span>
                </div>
              </div>
              <Button size="icon" variant="ghost" onClick={() => setSelectedRuleModal(null)}>
                <X className="size-4" />
              </Button>
            </div>

            <div>
              <label className="font-semibold text-muted-foreground">Deterministic Evidence:</label>
              <p className="mt-1 p-2.5 rounded-md border border-border bg-background/60 font-mono text-xs">
                {selectedRuleModal.evidence}
              </p>
            </div>

            {selectedRuleModal.threshold && (
              <div>
                <label className="font-semibold text-muted-foreground">Threshold Trigger:</label>
                <p className="mt-0.5 font-medium">{selectedRuleModal.threshold}</p>
              </div>
            )}

            <div>
              <label className="font-semibold text-muted-foreground">Recommended Action:</label>
              <p className="mt-1 p-2.5 rounded-md border border-success/20 bg-success/10 text-success">
                {selectedRuleModal.recommendation || "Validate and run tests before deployment."}
              </p>
            </div>

            {selectedRuleModal.affected_files && selectedRuleModal.affected_files.length > 0 && (
              <div>
                <label className="font-semibold text-muted-foreground">
                  Affected Files ({selectedRuleModal.affected_files.length}):
                </label>
                <div className="mt-1 max-h-36 overflow-y-auto space-y-1 font-mono text-[11px] p-2 rounded border border-border bg-background/60">
                  {selectedRuleModal.affected_files.map((file: string, idx: number) => (
                    <div key={idx} className="truncate text-foreground">• {file}</div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex justify-end pt-2">
              <Button size="sm" variant="outline" onClick={() => setSelectedRuleModal(null)}>
                Close Inspector
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ChangeRadar Documentation & Help Notes */}
      <HelpNotesModal
        isOpen={isHelpOpen}
        onClose={() => setIsHelpOpen(false)}
        onNavigateTab={(tab) => setActiveTab(tab)}
        onOpenScanModal={() => setIsModalOpen(true)}
      />
    </main>
  );
}
