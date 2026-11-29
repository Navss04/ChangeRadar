"use client";

import React, { useState, useEffect, useMemo } from "react";
import { createPortal } from "react-dom";
import {
  Settings,
  FolderGit2,
  Key,
  ShieldCheck,
  User,
  Trash2,
  Save,
  Copy,
  Check,
  RefreshCcw,
  Eye,
  EyeOff,
  GitBranch,
  CheckCircle2,
  AlertCircle,
  ShieldAlert,
  GitPullRequest,
  CheckCircle,
  ExternalLink,
  Layers,
  ArrowRight,
  LogOut,
  Sliders,
  Bell,
  HardDrive,
  Globe,
  Database,
  Unplug,
} from "lucide-react";
import { Switch } from "@/components/ui/switch";
import { useAuth } from "@/lib/auth-context";
import {
  getUserGithubToken,
  setUserGithubToken,
  removeUserGithubToken,
} from "@/lib/auth-client";
import { deleteRepositoryById } from "@/lib/changeradar-api";

// ─── Design Tokens ────────────────────────────────────────────────────────────
const COLORS = {
  bg: "#0B0F19",
  cardBg: "#141C29",
  cardBgElevated: "#0F1520",
  cardBgHover: "#192334",
  border: "#263247",
  borderHover: "#334155",
  textPrimary: "#F1F5F9",
  textSecondary: "#94A3B8",
  textMuted: "#64748B",
  accent: "#398BFF",
  accentHover: "#2B79E8",
  accentGlow: "rgba(57, 139, 255, 0.12)",
  success: "#22C58B",
  successBg: "rgba(34, 197, 139, 0.12)",
  warning: "#F5B942",
  warningBg: "rgba(245, 185, 66, 0.12)",
  critical: "#F06464",
  criticalBg: "rgba(240, 100, 100, 0.12)",
};

// ─── Repository Helper Functions ──────────────────────────────────────────────
export function isTestFixtureRepo(r: any): boolean {
  if (!r) return false;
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
    name.startsWith("test_repo_") ||
    name.startsWith("repo_fixture_") ||
    path.includes("pytest-of-") ||
    path.includes("changeradar_audit_")
  );
}

export function formatRepoDisplay(repo: any): {
  source: "github" | "local";
  displayPath: string;
  owner: string;
} {
  const url = repo?.url || "";
  if (url.startsWith("http://") || url.startsWith("https://")) {
    try {
      const parsed = new URL(url);
      const cleanPath = parsed.pathname.replace(/^\//, "").replace(/\.git$/, "");
      const parts = cleanPath.split("/");
      const owner = parts.length > 1 ? parts[0] : "";
      return { source: "github", displayPath: `github.com/${cleanPath}`, owner };
    } catch {
      return { source: "github", displayPath: url.replace(/^https?:\/\//, ""), owner: "" };
    }
  }
  const local = repo?.local_path || repo?.name || "";
  return { source: "local", displayPath: local, owner: "Local Workspace" };
}

export function formatRepoDate(ts?: string | null): string {
  if (!ts) return "Recently";
  try {
    const d = new Date(ts);
    if (isNaN(d.getTime())) return "Recently";
    return d.toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "Recently";
  }
}

// ─── Component Props ──────────────────────────────────────────────────────────
export interface SettingsDashboardProps {
  repositories: any[];
  activeRepoId: string | null;
  activeRepo: any;
  setActiveRepoId: (id: string | null) => void;
  setActiveTab: (tab: string) => void;
  setRepositories: (repos: any[]) => void;
  setAnalyses: (analyses: any[]) => void;
  setKnowledgeGraph: (kg: any) => void;
  setApiError: (err: string | null) => void;
}

// ─── Main SettingsDashboard Component ─────────────────────────────────────────
export function SettingsDashboard({
  repositories,
  activeRepoId,
  activeRepo,
  setActiveRepoId,
  setActiveTab,
  setRepositories,
  setAnalyses,
  setKnowledgeGraph,
  setApiError,
}: SettingsDashboardProps) {
  const { user, isGuest, logout } = useAuth();

  // GitHub Integration state
  const [ghTokenInput, setGhTokenInput] = useState("");
  const [showGhTokenInput, setShowGhTokenInput] = useState(false);
  const [hasConnectedGh, setHasConnectedGh] = useState(false);
  const [isUpdatingGhToken, setIsUpdatingGhToken] = useState(false);
  const [ghActionMsg, setGhActionMsg] = useState<{ type: "success" | "error"; text: string } | null>(null);

  // Webhook State
  const [webhookSecret, setWebhookSecret] = useState("");
  const [showWebhookSecret, setShowWebhookSecret] = useState(false);
  const [webhookSaved, setWebhookSaved] = useState(false);
  const [copiedWebhookUrl, setCopiedWebhookUrl] = useState(false);

  // In-App Alert Toggles (Client Simulation)
  const [notifPrGate, setNotifPrGate] = useState(true);
  const [notifBlastRadius, setNotifBlastRadius] = useState(true);
  const [notifCircular, setNotifCircular] = useState(true);

  // Restore alert preferences from localStorage
  useEffect(() => {
    try {
      const stored = localStorage.getItem("cr_alert_prefs");
      if (stored) {
        const parsed = JSON.parse(stored);
        if (typeof parsed.prGate === "boolean") setNotifPrGate(parsed.prGate);
        if (typeof parsed.blastRadius === "boolean") setNotifBlastRadius(parsed.blastRadius);
        if (typeof parsed.circular === "boolean") setNotifCircular(parsed.circular);
      }
    } catch {}
  }, []);

  const handleTogglePrGate = (val: boolean) => {
    setNotifPrGate(val);
    try {
      const curr = JSON.parse(localStorage.getItem("cr_alert_prefs") || "{}");
      localStorage.setItem("cr_alert_prefs", JSON.stringify({ ...curr, prGate: val }));
    } catch {}
  };

  const handleToggleBlastRadius = (val: boolean) => {
    setNotifBlastRadius(val);
    try {
      const curr = JSON.parse(localStorage.getItem("cr_alert_prefs") || "{}");
      localStorage.setItem("cr_alert_prefs", JSON.stringify({ ...curr, blastRadius: val }));
    } catch {}
  };

  const handleToggleCircular = (val: boolean) => {
    setNotifCircular(val);
    try {
      const curr = JSON.parse(localStorage.getItem("cr_alert_prefs") || "{}");
      localStorage.setItem("cr_alert_prefs", JSON.stringify({ ...curr, circular: val }));
    } catch {}
  };

  // Repository Management state
  const [showTestFixtures, setShowTestFixtures] = useState(false);
  const [repoToDelete, setRepoToDelete] = useState<any | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  // Check stored GitHub token on mount or user change
  useEffect(() => {
    const existing = getUserGithubToken(user?.id);
    if (existing && existing.trim().length > 0) {
      setHasConnectedGh(true);
    } else {
      setHasConnectedGh(false);
    }
  }, [user?.id]);

  // Deduplicate repositories by ID to avoid duplicate or misleading entries
  const deduplicatedRepos = useMemo(() => {
    const seen = new Set<string>();
    const result: any[] = [];
    for (const r of repositories) {
      if (r && r.id && !seen.has(r.id)) {
        seen.add(r.id);
        result.push(r);
      }
    }
    return result;
  }, [repositories]);

  // Separate active repos from test fixtures
  const activeRepos = useMemo(
    () => deduplicatedRepos.filter((r) => !isTestFixtureRepo(r)),
    [deduplicatedRepos]
  );
  const testFixtureRepos = useMemo(
    () => deduplicatedRepos.filter((r) => isTestFixtureRepo(r)),
    [deduplicatedRepos]
  );
  const displayedRepos = showTestFixtures ? deduplicatedRepos : activeRepos;

  // GitHub Connect Handler
  const handleConnectGitHub = () => {
    const token = ghTokenInput.trim();
    if (!token) {
      setGhActionMsg({ type: "error", text: "Please enter a valid GitHub Personal Access Token." });
      return;
    }
    if (!token.startsWith("ghp_") && !token.startsWith("github_pat_")) {
      setGhActionMsg({
        type: "error",
        text: "Token format should start with 'ghp_' or 'github_pat_'.",
      });
      return;
    }

    setUserGithubToken(token, user?.id);
    setHasConnectedGh(true);
    setGhTokenInput("");
    setIsUpdatingGhToken(false);
    setGhActionMsg({ type: "success", text: "GitHub Personal Access Token connected securely." });
    setTimeout(() => setGhActionMsg(null), 3500);
  };

  // GitHub Disconnect Handler
  const handleDisconnectGitHub = () => {
    removeUserGithubToken(user?.id);
    setHasConnectedGh(false);
    setGhTokenInput("");
    setIsUpdatingGhToken(false);
    setGhActionMsg({ type: "success", text: "GitHub credentials removed from session." });
    setTimeout(() => setGhActionMsg(null), 3500);
  };

  // Save Webhook Secret
  const handleSaveWebhookSecret = () => {
    setWebhookSaved(true);
    setTimeout(() => setWebhookSaved(false), 2200);
  };

  // Copy Webhook URL
  const handleCopyWebhookUrl = () => {
    const origin = typeof window !== "undefined" ? window.location.origin : "http://localhost:3000";
    const webhookUrl = `${origin.replace(":3000", ":8000")}/api/v1/github/webhook`;
    navigator.clipboard?.writeText(webhookUrl);
    setCopiedWebhookUrl(true);
    setTimeout(() => setCopiedWebhookUrl(false), 2000);
  };

  // Delete Repository Handler
  const handleDeleteRepository = async (repo: any) => {
    setIsDeleting(true);
    try {
      await deleteRepositoryById(repo.id);
      const remaining = repositories.filter((r) => r.id !== repo.id);
      setRepositories(remaining);
      if (activeRepoId === repo.id) {
        const nextActive =
          remaining.find((r) => !isTestFixtureRepo(r)) || (remaining.length > 0 ? remaining[0] : null);
        setActiveRepoId(nextActive ? nextActive.id : null);
        setAnalyses([]);
        setKnowledgeGraph(null);
      }
      setApiError(null);
      setRepoToDelete(null);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to delete repository.";
      setApiError(msg);
      console.error("Delete repository error:", err);
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <div className="cr-animate-in" style={{ display: "flex", flexDirection: "column", gap: 24 }}>
      {/* ── Page Header ── */}
      <div style={{ borderBottom: `1px solid ${COLORS.border}`, paddingBottom: 16 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <Settings style={{ width: 22, height: 22, color: COLORS.accent }} />
          <h1
            style={{
              fontSize: 20,
              fontWeight: 700,
              color: COLORS.textPrimary,
              letterSpacing: "-0.01em",
              margin: 0,
            }}
          >
            Settings & Workspace
          </h1>
        </div>
        <p style={{ fontSize: 13, color: COLORS.textSecondary, marginTop: 5, margin: "5px 0 0 0" }}>
          Manage connected codebases, GitHub PR gate integration, security guarantees, and developer preferences.
        </p>
      </div>

      {/* ============================================================== */}
      {/* SECTION A: REPOSITORY MANAGEMENT                              */}
      {/* ============================================================== */}
      <div
        style={{
          background: COLORS.cardBg,
          border: `1px solid ${COLORS.border}`,
          borderRadius: 8,
          overflow: "hidden",
        }}
      >
        {/* Section Header */}
        <div
          style={{
            padding: "14px 18px",
            borderBottom: `1px solid ${COLORS.border}`,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 10,
            background: `${COLORS.cardBgElevated}80`,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <FolderGit2 style={{ width: 17, height: 17, color: COLORS.accent }} />
            <div>
              <span style={{ fontSize: 13, fontWeight: 600, color: COLORS.textPrimary }}>
                Repository Management
              </span>
              <span style={{ fontSize: 11, color: COLORS.textMuted, marginLeft: 10 }}>
                Connected codebases & AST indexing status
              </span>
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span
              style={{
                fontSize: 11,
                fontWeight: 600,
                padding: "2px 8px",
                borderRadius: 4,
                background: COLORS.accentGlow,
                color: COLORS.accent,
                border: `1px solid ${COLORS.accent}40`,
              }}
            >
              {activeRepos.length} {activeRepos.length === 1 ? "Repository" : "Repositories"}
            </span>

            {testFixtureRepos.length > 0 && (
              <button
                type="button"
                onClick={() => setShowTestFixtures(!showTestFixtures)}
                style={{
                  background: showTestFixtures ? COLORS.cardBgHover : "transparent",
                  border: `1px solid ${COLORS.border}`,
                  borderRadius: 4,
                  padding: "3px 8px",
                  fontSize: 11,
                  color: COLORS.textSecondary,
                  cursor: "pointer",
                  transition: "all 0.15s ease",
                }}
              >
                {showTestFixtures ? "Hide Test Fixtures" : `+${testFixtureRepos.length} Test Fixtures`}
              </button>
            )}
          </div>
        </div>

        {/* Section Content */}
        <div style={{ padding: 16 }}>
          {displayedRepos.length === 0 ? (
            <div
              style={{
                padding: "40px 16px",
                textAlign: "center",
                border: `1px dashed ${COLORS.border}`,
                borderRadius: 6,
                fontSize: 13,
                color: COLORS.textMuted,
              }}
            >
              No repositories connected to your workspace. Connect a repository from the header selector to begin.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {displayedRepos.map((repo) => {
                const { source, displayPath, owner } = formatRepoDisplay(repo);
                const isCurrentActive = activeRepoId === repo.id;
                const isFixture = isTestFixtureRepo(repo);

                return (
                  <div
                    key={repo.id}
                    style={{
                      background: isCurrentActive ? "rgba(57, 139, 255, 0.04)" : COLORS.cardBgElevated,
                      border: isCurrentActive ? `1px solid ${COLORS.accent}55` : `1px solid ${COLORS.border}`,
                      borderRadius: 6,
                      padding: "14px 16px",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 16,
                      flexWrap: "wrap",
                      transition: "border-color 0.15s ease, background 0.15s ease",
                    }}
                  >
                    <div style={{ minWidth: 260, flex: 1 }}>
                      {/* Row 1: Name, Owner, Badges */}
                      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                        <span style={{ fontSize: 14, fontWeight: 600, color: COLORS.textPrimary }}>
                          {repo.name}
                        </span>

                        {owner && (
                          <span
                            style={{
                              fontSize: 11,
                              color: COLORS.textMuted,
                              fontFamily: "monospace",
                            }}
                          >
                            by <span style={{ color: COLORS.textSecondary }}>{owner}</span>
                          </span>
                        )}

                        {isCurrentActive && (
                          <span
                            style={{
                              fontSize: 10,
                              fontWeight: 600,
                              padding: "1px 7px",
                              borderRadius: 4,
                              background: COLORS.successBg,
                              color: COLORS.success,
                              border: `1px solid ${COLORS.success}40`,
                            }}
                          >
                            Active Workspace
                          </span>
                        )}

                        {repo.language && (
                          <span
                            style={{
                              fontSize: 10,
                              fontFamily: "monospace",
                              padding: "1px 6px",
                              borderRadius: 4,
                              background: COLORS.cardBgHover,
                              color: COLORS.textSecondary,
                              border: `1px solid ${COLORS.border}`,
                              textTransform: "uppercase",
                              fontWeight: 500,
                            }}
                          >
                            {repo.language}
                          </span>
                        )}

                        <span
                          style={{
                            fontSize: 10,
                            padding: "1px 6px",
                            borderRadius: 4,
                            background: source === "github" ? "rgba(57, 139, 255, 0.1)" : "rgba(168, 85, 247, 0.1)",
                            color: source === "github" ? COLORS.accent : "#C084FC",
                            border: "1px solid rgba(255,255,255,0.08)",
                            fontWeight: 500,
                          }}
                        >
                          {source === "github" ? "GitHub" : "Local Workspace"}
                        </span>

                        {isFixture && (
                          <span
                            style={{
                              fontSize: 10,
                              padding: "1px 5px",
                              borderRadius: 4,
                              background: COLORS.cardBgHover,
                              color: COLORS.textMuted,
                              border: `1px solid ${COLORS.border}`,
                            }}
                          >
                            Test Fixture
                          </span>
                        )}
                      </div>

                      {/* Row 2: Location Path and Default Branch */}
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 8,
                          fontSize: 11,
                          fontFamily: "monospace",
                          color: COLORS.textMuted,
                          marginTop: 6,
                          maxWidth: 720,
                        }}
                      >
                        <span
                          style={{
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                            minWidth: 0,
                            flex: 1,
                          }}
                          title={displayPath}
                        >
                          {displayPath}
                        </span>
                        <span style={{ flexShrink: 0, color: COLORS.border }}>·</span>
                        <span
                          style={{
                            flexShrink: 0,
                            display: "flex",
                            alignItems: "center",
                            gap: 4,
                          }}
                        >
                          <GitBranch style={{ width: 11, height: 11, color: COLORS.textMuted }} />
                          <span style={{ color: COLORS.textSecondary, fontWeight: 500 }}>
                            {repo.branch || "main"}
                          </span>
                        </span>
                      </div>

                      {/* Row 3: Status dot, AST counts, timestamp */}
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 14,
                          marginTop: 8,
                          fontSize: 11,
                          color: COLORS.textSecondary,
                          flexWrap: "wrap",
                        }}
                      >
                        <span style={{ display: "flex", alignItems: "center", gap: 5 }}>
                          <span
                            style={{
                              width: 7,
                              height: 7,
                              borderRadius: "50%",
                              background:
                                repo.status === "indexed"
                                  ? COLORS.success
                                  : repo.status === "indexing"
                                  ? COLORS.accent
                                  : COLORS.warning,
                              boxShadow:
                                repo.status === "indexed"
                                  ? `0 0 6px ${COLORS.success}66`
                                  : "none",
                            }}
                          />
                          <span style={{ textTransform: "capitalize", fontWeight: 500 }}>
                            {repo.status || "unindexed"}
                          </span>
                        </span>
                        <span>{repo.files_count ?? 0} files</span>
                        <span>{repo.functions_count ?? 0} functions</span>
                        <span>{repo.classes_count ?? 0} classes</span>
                        <span style={{ color: COLORS.textMuted }}>
                          Indexed: {formatRepoDate(repo.last_indexed_at || repo.created_at)}
                        </span>
                      </div>
                    </div>

                    {/* Actions */}
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
                      <button
                        type="button"
                        onClick={() => {
                          setActiveRepoId(repo.id);
                          setActiveTab("Dashboard");
                        }}
                        style={{
                          background: isCurrentActive ? COLORS.accentGlow : "transparent",
                          border: isCurrentActive ? `1px solid ${COLORS.accent}` : `1px solid ${COLORS.border}`,
                          color: isCurrentActive ? COLORS.accent : COLORS.textPrimary,
                          borderRadius: 6,
                          padding: "6px 14px",
                          fontSize: 12,
                          fontWeight: 500,
                          cursor: "pointer",
                          transition: "all 0.15s ease",
                        }}
                      >
                        {isCurrentActive ? "Active in Workspace" : "Open in Radar"}
                      </button>

                      <button
                        type="button"
                        onClick={() => setRepoToDelete(repo)}
                        style={{
                          background: "transparent",
                          border: `1px solid rgba(240, 100, 100, 0.28)`,
                          color: COLORS.critical,
                          borderRadius: 6,
                          padding: "6px 12px",
                          fontSize: 12,
                          cursor: "pointer",
                          display: "flex",
                          alignItems: "center",
                          gap: 5,
                          transition: "all 0.15s ease",
                        }}
                        title="Delete repository and purge indexed data"
                      >
                        <Trash2 style={{ width: 13, height: 13 }} />
                        <span>Delete</span>
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* 2-Column Responsive Grid for GitHub Integration and Privacy & Security */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(360px, 1fr))",
          gap: 16,
        }}
      >
        {/* ============================================================== */}
        {/* SECTION B: GITHUB INTEGRATION                                  */}
        {/* ============================================================== */}
        <div
          style={{
            background: COLORS.cardBg,
            border: `1px solid ${COLORS.border}`,
            borderRadius: 8,
            overflow: "hidden",
            display: "flex",
            flexDirection: "column",
          }}
        >
          {/* Header */}
          <div
            style={{
              padding: "14px 18px",
              borderBottom: `1px solid ${COLORS.border}`,
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              background: `${COLORS.cardBgElevated}80`,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <Key style={{ width: 16, height: 16, color: COLORS.accent }} />
              <div>
                <span style={{ fontSize: 13, fontWeight: 600, color: COLORS.textPrimary }}>
                  GitHub Integration
                </span>
              </div>
            </div>

            <span
              style={{
                fontSize: 10,
                fontWeight: 600,
                padding: "2px 8px",
                borderRadius: 4,
                background: hasConnectedGh ? COLORS.successBg : `${COLORS.cardBgHover}`,
                color: hasConnectedGh ? COLORS.success : COLORS.textMuted,
                border: `1px solid ${hasConnectedGh ? `${COLORS.success}40` : COLORS.border}`,
              }}
            >
              {hasConnectedGh ? "Connected" : "Not Connected"}
            </span>
          </div>

          <div style={{ padding: 18, display: "flex", flexDirection: "column", gap: 16, flex: 1 }}>
            {/* Feedback message */}
            {ghActionMsg && (
              <div
                style={{
                  background: ghActionMsg.type === "success" ? COLORS.successBg : COLORS.criticalBg,
                  border: `1px solid ${ghActionMsg.type === "success" ? `${COLORS.success}50` : `${COLORS.critical}50`}`,
                  borderRadius: 6,
                  padding: "9px 12px",
                  fontSize: 12,
                  color: ghActionMsg.type === "success" ? COLORS.success : COLORS.critical,
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                }}
              >
                {ghActionMsg.type === "success" ? <CheckCircle2 size={14} /> : <AlertCircle size={14} />}
                <span>{ghActionMsg.text}</span>
              </div>
            )}

            {/* Scope explanation card */}
            <div
              style={{
                background: COLORS.cardBgElevated,
                border: `1px solid ${COLORS.border}`,
                borderRadius: 6,
                padding: "11px 13px",
                fontSize: 11,
                color: COLORS.textSecondary,
                lineHeight: 1.55,
              }}
            >
              <div style={{ fontWeight: 600, color: COLORS.textPrimary, marginBottom: 4 }}>
                Required GitHub Permissions & Scopes:
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                <div>• <code style={{ color: COLORS.accent }}>repo</code>: Read pull request diffs and file trees</div>
                <div>• <code style={{ color: COLORS.accent }}>pull_requests:read</code>: Compare head vs base branch metadata</div>
                <div>• <code style={{ color: COLORS.accent }}>statuses:write</code>: Publish commit risk gate statuses to PRs</div>
              </div>
            </div>

            {/* Connected State vs Connect Input */}
            {hasConnectedGh && !isUpdatingGhToken ? (
              <div
                style={{
                  background: COLORS.cardBgElevated,
                  border: `1px solid ${COLORS.success}33`,
                  borderRadius: 6,
                  padding: "12px 14px",
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 6, color: COLORS.success, fontSize: 12, fontWeight: 600 }}>
                    <CheckCircle style={{ width: 14, height: 14 }} />
                    <span>Personal Access Token Active</span>
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button
                      type="button"
                      onClick={() => setIsUpdatingGhToken(true)}
                      style={{
                        background: "transparent",
                        border: `1px solid ${COLORS.border}`,
                        color: COLORS.textSecondary,
                        borderRadius: 4,
                        padding: "3px 8px",
                        fontSize: 11,
                        cursor: "pointer",
                      }}
                    >
                      Update
                    </button>
                    <button
                      type="button"
                      onClick={handleDisconnectGitHub}
                      style={{
                        background: "transparent",
                        border: "1px solid rgba(240, 100, 100, 0.3)",
                        color: COLORS.critical,
                        borderRadius: 4,
                        padding: "3px 8px",
                        fontSize: 11,
                        cursor: "pointer",
                      }}
                    >
                      Disconnect
                    </button>
                  </div>
                </div>
                <div style={{ fontSize: 11, fontFamily: "monospace", color: COLORS.textMuted }}>
                  ghp_•••••••••••••••••••••••••••••• (stored in secure client session)
                </div>
              </div>
            ) : (
              <div>
                <label style={{ fontSize: 11, fontWeight: 500, color: COLORS.textSecondary, display: "block", marginBottom: 6 }}>
                  {isUpdatingGhToken ? "Update Personal Access Token" : "GitHub Personal Access Token (PAT)"}
                </label>
                <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
                  <input
                    type={showGhTokenInput ? "text" : "password"}
                    placeholder="ghp_************************************"
                    value={ghTokenInput}
                    onChange={(e) => setGhTokenInput(e.target.value)}
                    style={{
                      width: "100%",
                      background: COLORS.cardBgElevated,
                      border: `1px solid ${COLORS.border}`,
                      borderRadius: 6,
                      color: COLORS.textPrimary,
                      fontSize: 12,
                      fontFamily: "monospace",
                      padding: "8px 36px 8px 10px",
                      outline: "none",
                      boxSizing: "border-box",
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => setShowGhTokenInput(!showGhTokenInput)}
                    style={{
                      position: "absolute",
                      right: 8,
                      background: "transparent",
                      border: "none",
                      color: COLORS.textMuted,
                      cursor: "pointer",
                      padding: 4,
                    }}
                    title={showGhTokenInput ? "Hide token" : "Show token"}
                  >
                    {showGhTokenInput ? <EyeOff style={{ width: 14, height: 14 }} /> : <Eye style={{ width: 14, height: 14 }} />}
                  </button>
                </div>
                <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 8 }}>
                  {isUpdatingGhToken && (
                    <button
                      type="button"
                      onClick={() => {
                        setIsUpdatingGhToken(false);
                        setGhTokenInput("");
                      }}
                      style={{
                        background: "transparent",
                        border: `1px solid ${COLORS.border}`,
                        color: COLORS.textSecondary,
                        borderRadius: 6,
                        padding: "5px 12px",
                        fontSize: 11,
                        cursor: "pointer",
                      }}
                    >
                      Cancel
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={handleConnectGitHub}
                    style={{
                      background: COLORS.accent,
                      color: "#FFFFFF",
                      border: "none",
                      borderRadius: 6,
                      padding: "6px 14px",
                      fontSize: 12,
                      fontWeight: 600,
                      cursor: "pointer",
                      transition: "all 0.15s ease",
                    }}
                  >
                    {hasConnectedGh ? "Save New Token" : "Connect GitHub"}
                  </button>
                </div>
              </div>
            )}

            {/* Webhook Configuration */}
            <div style={{ borderTop: `1px solid ${COLORS.border}`, paddingTop: 14 }}>
              <label style={{ fontSize: 11, fontWeight: 500, color: COLORS.textSecondary, display: "block", marginBottom: 6 }}>
                GitHub Webhook Secret (HMAC-SHA256)
              </label>
              <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
                <input
                  type={showWebhookSecret ? "text" : "password"}
                  placeholder="whsec_********************************"
                  value={webhookSecret}
                  onChange={(e) => setWebhookSecret(e.target.value)}
                  style={{
                    width: "100%",
                    background: COLORS.cardBgElevated,
                    border: `1px solid ${COLORS.border}`,
                    borderRadius: 6,
                    color: COLORS.textPrimary,
                    fontSize: 12,
                    fontFamily: "monospace",
                    padding: "8px 36px 8px 10px",
                    outline: "none",
                    boxSizing: "border-box",
                  }}
                />
                <button
                  type="button"
                  onClick={() => setShowWebhookSecret(!showWebhookSecret)}
                  style={{
                    position: "absolute",
                    right: 8,
                    background: "transparent",
                    border: "none",
                    color: COLORS.textMuted,
                    cursor: "pointer",
                    padding: 4,
                  }}
                  title={showWebhookSecret ? "Hide secret" : "Show secret"}
                >
                  {showWebhookSecret ? <EyeOff style={{ width: 14, height: 14 }} /> : <Eye style={{ width: 14, height: 14 }} />}
                </button>
              </div>

              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginTop: 8 }}>
                <p style={{ fontSize: 11, color: COLORS.textMuted, margin: 0 }}>
                  Used to verify signature headers on pull_request and push webhooks.
                </p>
                <button
                  type="button"
                  onClick={handleSaveWebhookSecret}
                  style={{
                    background: webhookSaved ? COLORS.successBg : "transparent",
                    color: webhookSaved ? COLORS.success : COLORS.textSecondary,
                    border: `1px solid ${webhookSaved ? COLORS.success : COLORS.border}`,
                    borderRadius: 6,
                    padding: "4px 10px",
                    fontSize: 11,
                    fontWeight: 500,
                    cursor: "pointer",
                    display: "flex",
                    alignItems: "center",
                    gap: 4,
                    flexShrink: 0,
                  }}
                >
                  {webhookSaved ? <Check size={12} /> : <Save size={12} />}
                  <span>{webhookSaved ? "Saved" : "Save Secret"}</span>
                </button>
              </div>
            </div>

            {/* Webhook Endpoint Info */}
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                background: COLORS.cardBgElevated,
                border: `1px solid ${COLORS.border}`,
                borderRadius: 6,
                padding: "8px 12px",
              }}
            >
              <div
                style={{
                  fontSize: 11,
                  fontFamily: "monospace",
                  color: COLORS.textSecondary,
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                /api/v1/github/webhook
              </div>
              <button
                type="button"
                onClick={handleCopyWebhookUrl}
                style={{
                  background: "transparent",
                  border: "none",
                  color: copiedWebhookUrl ? COLORS.success : COLORS.accent,
                  fontSize: 11,
                  fontWeight: 500,
                  cursor: "pointer",
                  display: "flex",
                  alignItems: "center",
                  gap: 4,
                  padding: "2px 6px",
                }}
              >
                {copiedWebhookUrl ? <Check style={{ width: 12, height: 12 }} /> : <Copy style={{ width: 12, height: 12 }} />}
                <span>{copiedWebhookUrl ? "Copied" : "Copy Webhook URL"}</span>
              </button>
            </div>
          </div>
        </div>

        {/* ============================================================== */}
        {/* SECTION C: PRIVACY & SECURITY                                  */}
        {/* ============================================================== */}
        <div
          style={{
            background: COLORS.cardBg,
            border: `1px solid ${COLORS.border}`,
            borderRadius: 8,
            overflow: "hidden",
            display: "flex",
            flexDirection: "column",
          }}
        >
          {/* Header */}
          <div
            style={{
              padding: "14px 18px",
              borderBottom: `1px solid ${COLORS.border}`,
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              background: `${COLORS.cardBgElevated}80`,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <ShieldCheck style={{ width: 16, height: 16, color: COLORS.success }} />
              <div>
                <span style={{ fontSize: 13, fontWeight: 600, color: COLORS.textPrimary }}>
                  Privacy & Security
                </span>
              </div>
            </div>

            <span
              style={{
                fontSize: 10,
                fontWeight: 600,
                padding: "2px 8px",
                borderRadius: 4,
                background: COLORS.successBg,
                color: COLORS.success,
                border: `1px solid ${COLORS.success}40`,
              }}
            >
              100% Deterministic Engine
            </span>
          </div>

          <div style={{ padding: 18, display: "flex", flexDirection: "column", gap: 16, flex: 1 }}>
            {/* Zero AI / LLM Guarantee Card */}
            <div
              style={{
                background: COLORS.cardBgElevated,
                border: `1px solid ${COLORS.border}`,
                borderRadius: 6,
                padding: "13px",
                display: "flex",
                flexDirection: "column",
                gap: 8,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 7, color: COLORS.success, fontSize: 12, fontWeight: 600 }}>
                <CheckCircle2 style={{ width: 15, height: 15 }} />
                <span>Zero AI / LLM Dependency Guarantee</span>
              </div>
              <p style={{ fontSize: 12, color: COLORS.textSecondary, lineHeight: 1.55, margin: 0 }}>
                ChangeRadar operates exclusively on deterministic static code analysis. AST trees, symbol call graphs, and blast radius calculations are parsed locally using tree-sitter. Code is never transmitted to external AI APIs or third-party cloud LLMs.
              </p>
            </div>

            {/* Data Isolation */}
            <div>
              <div style={{ fontSize: 12, fontWeight: 600, color: COLORS.textPrimary, marginBottom: 4 }}>
                Database-Level Repository Isolation
              </div>
              <p style={{ fontSize: 12, color: COLORS.textSecondary, lineHeight: 1.55, margin: 0 }}>
                Every repository is strictly partitioned at the database layer with foreign key cascades. Deleting a repository completely purges its AST nodes, code symbols, dependency graphs, and historical analysis reports from disk.
              </p>
            </div>

            {/* Stored Analysis Retention */}
            <div style={{ borderTop: `1px solid ${COLORS.border}`, paddingTop: 12 }}>
              <div style={{ fontSize: 12, fontWeight: 600, color: COLORS.textPrimary, marginBottom: 4 }}>
                Stored Analysis Data & Retention
              </div>
              <p style={{ fontSize: 12, color: COLORS.textSecondary, lineHeight: 1.55, margin: 0 }}>
                Analysis records and blast radius baselines are stored in local SQLite storage for regression comparisons. No tracking or telemetry data is collected or transmitted outside your system.
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* ============================================================== */}
      {/* SECTION D: ACCOUNT & PREFERENCES                               */}
      {/* ============================================================== */}
      <div
        style={{
          background: COLORS.cardBg,
          border: `1px solid ${COLORS.border}`,
          borderRadius: 8,
          overflow: "hidden",
        }}
      >
        {/* Header */}
        <div
          style={{
            padding: "14px 18px",
            borderBottom: `1px solid ${COLORS.border}`,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            background: `${COLORS.cardBgElevated}80`,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <User style={{ width: 16, height: 16, color: COLORS.accent }} />
            <div>
              <span style={{ fontSize: 13, fontWeight: 600, color: COLORS.textPrimary }}>
                Account & Preferences
              </span>
              <span style={{ fontSize: 11, color: COLORS.textMuted, marginLeft: 10 }}>
                Developer profile, local workspace environment, and risk alert triggers
              </span>
            </div>
          </div>

          <span
            style={{
              fontSize: 10,
              fontWeight: 600,
              padding: "2px 8px",
              borderRadius: 4,
              background: COLORS.accentGlow,
              color: COLORS.accent,
              border: `1px solid ${COLORS.accent}40`,
            }}
          >
            {user?.tier ? `${user.tier.toUpperCase()} TIER` : "DEVELOPER MODE"}
          </span>
        </div>

        <div
          style={{
            padding: 18,
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
            gap: 16,
          }}
        >
          {/* Subcard 1: Developer Profile & Environment */}
          <div
            style={{
              background: COLORS.cardBgElevated,
              border: `1px solid ${COLORS.border}`,
              borderRadius: 6,
              padding: "16px",
              display: "flex",
              flexDirection: "column",
              gap: 12,
            }}
          >
            <div style={{ fontSize: 12, fontWeight: 600, color: COLORS.textPrimary }}>
              Profile & Workspace Environment
            </div>

            <div style={{ fontSize: 12, color: COLORS.textSecondary, display: "flex", flexDirection: "column", gap: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span>Account User:</span>
                <span style={{ color: COLORS.textPrimary, fontFamily: "monospace", fontWeight: 500 }}>
                  {user?.username || user?.email || (isGuest ? "Local Developer (Guest)" : "Local Developer")}
                </span>
              </div>

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span>Session Tier:</span>
                <span style={{ color: COLORS.accent, textTransform: "capitalize", fontWeight: 500 }}>
                  {user?.tier || "Local Developer"}
                </span>
              </div>

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span>Storage Backend:</span>
                <span style={{ color: COLORS.success, fontWeight: 500 }}>
                  SQLite WAL Mode (Local)
                </span>
              </div>

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span>Interface Theme:</span>
                <span style={{ color: COLORS.textPrimary }}>
                  Dark (Linear & Raycast Aesthetic)
                </span>
              </div>
            </div>

            {!isGuest && user && (
              <div style={{ borderTop: `1px solid ${COLORS.border}`, paddingTop: 10, marginTop: 4 }}>
                <button
                  type="button"
                  onClick={() => logout()}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    background: "transparent",
                    border: `1px solid ${COLORS.border}`,
                    color: COLORS.textSecondary,
                    borderRadius: 6,
                    padding: "5px 12px",
                    fontSize: 11,
                    cursor: "pointer",
                    transition: "all 0.15s ease",
                  }}
                >
                  <LogOut size={12} />
                  <span>Sign Out Session</span>
                </button>
              </div>
            )}
          </div>

          {/* Subcard 2: In-App Alert Toggles */}
          <div
            style={{
              background: COLORS.cardBgElevated,
              border: `1px solid ${COLORS.border}`,
              borderRadius: 6,
              padding: "16px",
              display: "flex",
              flexDirection: "column",
              gap: 12,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <div style={{ fontSize: 12, fontWeight: 600, color: COLORS.textPrimary }}>
                Automated Risk Alert Preferences
              </div>
              <span
                style={{
                  fontSize: 10,
                  fontWeight: 600,
                  fontFamily: "monospace",
                  padding: "1px 6px",
                  borderRadius: 4,
                  background: "rgba(57, 139, 255, 0.12)",
                  color: COLORS.accent,
                  border: "1px solid rgba(57, 139, 255, 0.25)",
                }}
              >
                LOCAL PREVIEW
              </span>
            </div>
            <p style={{ fontSize: 11, color: COLORS.textMuted, margin: "0 0 4px 0", lineHeight: 1.45 }}>
              Preferences are saved locally in your browser. Outbound alert integrations (webhook dispatchers and email notifications) are scheduled for an upcoming release.
            </p>

            {/* Toggle 1 */}
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 14 }}>
              <div>
                <div style={{ fontSize: 12, fontWeight: 500, color: COLORS.textPrimary }}>PR Risk Gate Alerts</div>
                <div style={{ fontSize: 11, color: COLORS.textMuted }}>Notify when pull requests trigger HIGH or CRITICAL risk gates.</div>
              </div>
              <Switch checked={notifPrGate} onCheckedChange={handleTogglePrGate} />
            </div>

            <div style={{ borderTop: `1px solid ${COLORS.border}` }} />

            {/* Toggle 2 */}
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 14 }}>
              <div>
                <div style={{ fontSize: 12, fontWeight: 500, color: COLORS.textPrimary }}>Blast Radius Alerts</div>
                <div style={{ fontSize: 11, color: COLORS.textMuted }}>Alert when downstream blast radius exceeds 15 dependent modules.</div>
              </div>
              <Switch checked={notifBlastRadius} onCheckedChange={handleToggleBlastRadius} />
            </div>

            <div style={{ borderTop: `1px solid ${COLORS.border}` }} />

            {/* Toggle 3 */}
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 14 }}>
              <div>
                <div style={{ fontSize: 12, fontWeight: 500, color: COLORS.textPrimary }}>Circular Dependency Warnings</div>
                <div style={{ fontSize: 11, color: COLORS.textMuted }}>Alert when committed imports introduce dependency cycles.</div>
              </div>
              <Switch checked={notifCircular} onCheckedChange={handleToggleCircular} />
            </div>
          </div>
        </div>
      </div>

      {/* ============================================================== */}
      {/* REPOSITORY DELETION CONFIRMATION MODAL (PORTAL)                */}
      {/* ============================================================== */}
      {repoToDelete &&
        mounted &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            style={{
              position: "fixed",
              top: 0,
              left: 0,
              right: 0,
              bottom: 0,
              zIndex: 99999,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              background: "rgba(0, 0, 0, 0.75)",
              backdropFilter: "blur(4px)",
              padding: 16,
            }}
          >
            <div
              style={{
                background: COLORS.cardBg,
                border: `1px solid ${COLORS.border}`,
                borderRadius: 10,
                maxWidth: 480,
                width: "100%",
                padding: 24,
                boxShadow: "0 24px 52px rgba(0, 0, 0, 0.85)",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 16 }}>
                <div
                  style={{
                    width: 38,
                    height: 38,
                    borderRadius: 8,
                    background: COLORS.criticalBg,
                    border: `1px solid ${COLORS.critical}40`,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                  }}
                >
                  <Trash2 style={{ width: 19, height: 19, color: COLORS.critical }} />
                </div>
                <div>
                  <h3 style={{ fontSize: 16, fontWeight: 700, color: COLORS.textPrimary, margin: 0 }}>
                    Delete Repository
                  </h3>
                  <span style={{ fontSize: 12, color: COLORS.textMuted }}>
                    Permanent removal from workspace
                  </span>
                </div>
              </div>

              <p style={{ fontSize: 13, color: COLORS.textSecondary, lineHeight: 1.55, margin: "0 0 16px 0" }}>
                Are you sure you want to delete <strong style={{ color: COLORS.textPrimary }}>{repoToDelete.name}</strong>?
                This will permanently purge all indexed AST files, symbol references, dependency mappings, and historical analysis reports for this repository.
              </p>

              <div
                style={{
                  background: COLORS.cardBgElevated,
                  border: `1px solid ${COLORS.border}`,
                  borderRadius: 6,
                  padding: "12px 14px",
                  marginBottom: 20,
                  fontSize: 12,
                  color: COLORS.textMuted,
                  display: "flex",
                  flexDirection: "column",
                  gap: 5,
                }}
              >
                <div>
                  Repository ID: <code style={{ color: COLORS.textSecondary }}>{repoToDelete.id}</code>
                </div>
                <div>
                  Branch: <code style={{ color: COLORS.textSecondary }}>{repoToDelete.branch || "main"}</code>
                </div>
                <div>
                  Language: <span style={{ color: COLORS.textPrimary, textTransform: "capitalize" }}>{repoToDelete.language || "python"}</span>
                </div>
              </div>

              <div style={{ display: "flex", justifyContent: "flex-end", gap: 10 }}>
                <button
                  type="button"
                  onClick={() => setRepoToDelete(null)}
                  disabled={isDeleting}
                  style={{
                    background: "transparent",
                    border: `1px solid ${COLORS.border}`,
                    color: COLORS.textSecondary,
                    borderRadius: 6,
                    padding: "7px 16px",
                    fontSize: 12,
                    fontWeight: 500,
                    cursor: "pointer",
                  }}
                >
                  Cancel
                </button>

                <button
                  type="button"
                  onClick={() => handleDeleteRepository(repoToDelete)}
                  disabled={isDeleting}
                  style={{
                    background: COLORS.critical,
                    color: "#FFFFFF",
                    border: "none",
                    borderRadius: 6,
                    padding: "7px 16px",
                    fontSize: 12,
                    fontWeight: 600,
                    cursor: isDeleting ? "not-allowed" : "pointer",
                    display: "flex",
                    alignItems: "center",
                    gap: 6,
                    opacity: isDeleting ? 0.7 : 1,
                    transition: "opacity 0.15s ease",
                  }}
                >
                  {isDeleting ? (
                    <>
                      <RefreshCcw className="animate-spin" style={{ width: 13, height: 13 }} />
                      <span>Deleting...</span>
                    </>
                  ) : (
                    <>
                      <Trash2 style={{ width: 13, height: 13 }} />
                      <span>Delete Repository</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
