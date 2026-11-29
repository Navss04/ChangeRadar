"use client";

import React, { useState, useEffect, useMemo, useCallback } from "react";
import {
  AlertCircle,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  ExternalLink,
  FileCode,
  Package,
  RefreshCw,
  Search,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  X,
} from "lucide-react";
import {
  SecurityFindingItem,
  SecurityReportData,
  fetchRepositorySecurityFindings,
  fetchRepositorySecurityReport,
  triggerSecurityAnalysis,
} from "@/lib/changeradar-api";

export interface SecurityDashboardProps {
  repositoryId: string | null;
  repositoryName?: string;
}

// ─── Design Tokens ────────────────────────────────────────────────────────────
const COLORS = {
  cardBg: "#141C29",
  cardBgHover: "#182233",
  cardBgSelected: "#1A2840",
  border: "#263247",
  borderHover: "#334460",
  borderSelected: "#398BFF80",
  textPrimary: "#F1F5F9",
  textSecondary: "#94A3B8",
  textMuted: "#64748B",
  accent: "#398BFF",
  accentHover: "#60A5FA",
  critical: "#F06464",
  high: "#F97316",
  medium: "#F5B942",
  warning: "#F5B942",
  low: "#22C58B",
  info: "#94A3B8",
  success: "#22C58B",
};

// ─── Severity Color Helper ────────────────────────────────────────────────────
function getSeverityColor(sev?: string): string {
  switch (sev?.toLowerCase()) {
    case "critical":
      return COLORS.critical;
    case "high":
      return COLORS.high;
    case "medium":
      return COLORS.medium;
    case "low":
      return COLORS.low;
    case "info":
    case "informational":
    default:
      return COLORS.info;
  }
}

function formatTimeAgo(dateStr?: string | null): string {
  if (!dateStr) return "Never scanned";
  const date = new Date(dateStr);
  const now = new Date();
  const diffSec = Math.floor((now.getTime() - date.getTime()) / 1000);
  if (isNaN(diffSec) || diffSec < 0) return "Just now";
  if (diffSec < 60) return `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHours = Math.floor(diffMin / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays < 30) return `${diffDays}d ago`;
  return date.toLocaleDateString();
}

function formatTimestamp(dateStr?: string | null): string {
  if (!dateStr) return "Never";
  try {
    const d = new Date(dateStr);
    return isNaN(d.getTime())
      ? dateStr
      : d.toISOString().replace("T", " ").substring(0, 19) + " UTC";
  } catch {
    return dateStr;
  }
}

// ─── Severity Badge ───────────────────────────────────────────────────────────
function SeverityBadge({ sev }: { sev: string }) {
  const color = getSeverityColor(sev);
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        justifyContent: "center",
        minWidth: 64,
        padding: "2px 8px",
        borderRadius: 6,
        fontSize: 10,
        fontWeight: 600,
        letterSpacing: "0.05em",
        textTransform: "uppercase",
        background: `${color}18`,
        color: color,
        border: `1px solid ${color}45`,
        lineHeight: "16px",
        userSelect: "none",
        flexShrink: 0,
      }}
    >
      {sev}
    </span>
  );
}

// ─── Finding Type Badge ───────────────────────────────────────────────────────
function TypeBadge({ type }: { type?: string }) {
  const isSast = type?.toLowerCase() === "sast";
  const color = isSast ? COLORS.accent : COLORS.medium;
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "2px 7px",
        borderRadius: 6,
        fontSize: 10,
        fontWeight: 600,
        letterSpacing: "0.04em",
        textTransform: "uppercase",
        background: `${color}18`,
        color: color,
        border: `1px solid ${color}40`,
        fontFamily: "monospace",
        lineHeight: "16px",
        userSelect: "none",
        whiteSpace: "nowrap",
        flexShrink: 0,
      }}
    >
      {type?.toUpperCase() || "FINDING"}
    </span>
  );
}

// ─── Metric Card Component ────────────────────────────────────────────────────
function MetricCard({
  label,
  value,
  valueColor,
  icon,
}: {
  label: string;
  value: number;
  valueColor: string;
  icon?: React.ReactNode;
}) {
  return (
    <div
      style={{
        background: COLORS.cardBg,
        border: `1px solid ${COLORS.border}`,
        borderRadius: 8,
        padding: "14px 16px",
        display: "flex",
        flexDirection: "column",
        gap: 6,
        position: "relative",
        overflow: "hidden",
      }}
    >
      <div
        style={{
          position: "absolute",
          top: 0,
          left: 0,
          right: 0,
          height: 2,
          background: `linear-gradient(90deg, ${valueColor}66, transparent)`,
        }}
      />
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <span
          style={{
            fontSize: 12,
            fontWeight: 500,
            color: COLORS.textSecondary,
            letterSpacing: "0.02em",
          }}
        >
          {label}
        </span>
        {icon}
      </div>
      <span
        style={{
          fontSize: 24,
          fontWeight: 700,
          color: valueColor,
          lineHeight: 1,
          fontVariantNumeric: "tabular-nums",
        }}
      >
        {value}
      </span>
    </div>
  );
}

// ─── Two-Level Finding Card Component ─────────────────────────────────────────
function FindingRow({
  finding,
  isSelected,
  onClick,
}: {
  finding: SecurityFindingItem;
  isSelected: boolean;
  onClick: () => void;
}) {
  const [isHovered, setIsHovered] = useState(false);
  const [copied, setCopied] = useState(false);

  const identifier = finding.cve_id || finding.ghsa_id || null;
  const isSca = finding.finding_type?.toLowerCase() === "sca";

  const targetPath =
    finding.file_path ||
    (finding.package_name
      ? `${finding.package_name}${
          finding.installed_version ? `@${finding.installed_version}` : ""
        }`
      : "—");

  const lineDisplay = finding.start_line
    ? `:L${finding.start_line}${
        finding.end_line && finding.end_line !== finding.start_line
          ? `-${finding.end_line}`
          : ""
      }`
    : "";

  const handleCopy = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (!targetPath || targetPath === "—") return;
    navigator.clipboard.writeText(targetPath);
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };

  return (
    <div
      onClick={onClick}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 8,
        padding: "10px 14px",
        borderRadius: 8,
        border: `1px solid ${
          isSelected
            ? COLORS.borderSelected
            : isHovered
            ? COLORS.borderHover
            : COLORS.border
        }`,
        background: isSelected
          ? COLORS.cardBgSelected
          : isHovered
          ? COLORS.cardBgHover
          : COLORS.cardBg,
        cursor: "pointer",
        transition: "all 0.15s ease",
        position: "relative",
      }}
    >
      {/* ── Level 1: Primary Row ── */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
        }}
      >
        {/* Left: Severity badge, Finding Title, CVE pill */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            minWidth: 0,
            flex: 1,
          }}
        >
          <SeverityBadge sev={finding.severity} />

          <span
            style={{
              fontSize: 13,
              fontWeight: 600,
              color: isSelected ? "#FFFFFF" : COLORS.textPrimary,
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
            }}
            title={finding.title}
          >
            {finding.title}
          </span>

          {identifier && (
            <span
              style={{
                fontSize: 10,
                fontFamily: "monospace",
                color: COLORS.accent,
                background: `${COLORS.accent}14`,
                border: `1px solid ${COLORS.accent}33`,
                borderRadius: 4,
                padding: "1px 6px",
                flexShrink: 0,
                fontWeight: 600,
                letterSpacing: "0.02em",
              }}
            >
              {identifier}
            </span>
          )}
        </div>

        {/* Right: Type Badge, Category, Expand Icon */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            flexShrink: 0,
          }}
        >
          <TypeBadge type={finding.finding_type} />

          {finding.category && (
            <span
              style={{
                fontSize: 11,
                color: COLORS.textMuted,
                textTransform: "capitalize",
                whiteSpace: "nowrap",
                maxWidth: 120,
                overflow: "hidden",
                textOverflow: "ellipsis",
              }}
              title={finding.category.replace(/_/g, " ")}
            >
              {finding.category.replace(/_/g, " ")}
            </span>
          )}

          <ChevronRight
            size={14}
            style={{
              color: isSelected ? COLORS.accent : COLORS.textMuted,
              transform: isSelected ? "rotate(90deg)" : "none",
              transition: "transform 0.15s ease",
              flexShrink: 0,
            }}
          />
        </div>
      </div>

      {/* ── Level 2: Secondary Row ── */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          paddingLeft: 2,
        }}
      >
        {/* Left: Target path / dependency (gracefully truncated), Line number, Copy */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            minWidth: 0,
            flex: 1,
          }}
        >
          {isSca ? (
            <Package size={12} style={{ color: COLORS.textMuted, flexShrink: 0 }} />
          ) : (
            <FileCode size={12} style={{ color: COLORS.textMuted, flexShrink: 0 }} />
          )}

          <span
            style={{
              fontFamily: "monospace",
              fontSize: 11,
              color: COLORS.textSecondary,
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
              maxWidth: 420,
            }}
            title={targetPath}
          >
            {targetPath}
          </span>

          {lineDisplay && (
            <span
              style={{
                fontFamily: "monospace",
                fontSize: 11,
                color: COLORS.accent,
                fontWeight: 600,
                flexShrink: 0,
              }}
            >
              {lineDisplay}
            </span>
          )}

          {targetPath !== "—" && isHovered && (
            <button
              onClick={handleCopy}
              title="Copy path or package"
              style={{
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                width: 18,
                height: 18,
                background: "transparent",
                border: "none",
                borderRadius: 3,
                color: copied ? COLORS.success : COLORS.textMuted,
                cursor: "pointer",
                padding: 0,
                marginLeft: 2,
                flexShrink: 0,
              }}
            >
              {copied ? <Check size={11} /> : <Copy size={11} />}
            </button>
          )}
        </div>

        {/* Right: Rule ID and Confidence badges */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            flexShrink: 0,
          }}
        >
          {finding.rule_id && (
            <span
              style={{
                fontFamily: "monospace",
                fontSize: 10,
                color: COLORS.textMuted,
                background: `${COLORS.cardBgHover}`,
                border: `1px solid ${COLORS.border}`,
                borderRadius: 4,
                padding: "1px 5px",
                whiteSpace: "nowrap",
              }}
            >
              {finding.rule_id}
            </span>
          )}

          {finding.confidence && (
            <span
              style={{
                fontSize: 10,
                color:
                  finding.confidence === "confirmed" || finding.confidence === "high"
                    ? COLORS.warning
                    : COLORS.textMuted,
                background: `${COLORS.cardBgHover}`,
                border: `1px solid ${COLORS.border}`,
                borderRadius: 4,
                padding: "1px 5px",
                textTransform: "capitalize",
                whiteSpace: "nowrap",
              }}
            >
              {finding.confidence}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── Inspection Drawer Component ──────────────────────────────────────────────
function FindingDetailPanel({
  finding,
  onClose,
}: {
  finding: SecurityFindingItem;
  onClose: () => void;
}) {
  const [copiedTarget, setCopiedTarget] = useState(false);
  const sevColor = getSeverityColor(finding.severity);

  const targetPath =
    finding.file_path ||
    (finding.package_name
      ? `${finding.package_name}${
          finding.installed_version ? `@${finding.installed_version}` : ""
        }`
      : "—");

  const handleCopyTarget = () => {
    if (!targetPath || targetPath === "—") return;
    navigator.clipboard.writeText(targetPath);
    setCopiedTarget(true);
    setTimeout(() => setCopiedTarget(false), 1600);
  };

  return (
    <div
      style={{
        background: COLORS.cardBg,
        border: `1px solid ${COLORS.border}`,
        borderRadius: 8,
        position: "sticky",
        top: 16,
        maxHeight: "calc(100vh - 120px)",
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
      }}
    >
      {/* ── Drawer Header ── */}
      <div
        style={{
          padding: "14px 16px",
          borderBottom: `1px solid ${COLORS.border}`,
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 12,
          background: `${COLORS.cardBg}`,
        }}
      >
        <div style={{ flex: 1, minWidth: 0 }}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              marginBottom: 8,
              flexWrap: "wrap",
            }}
          >
            <SeverityBadge sev={finding.severity} />
            <TypeBadge type={finding.finding_type} />
            {finding.cve_id && (
              <span
                style={{
                  fontSize: 10,
                  fontFamily: "monospace",
                  color: COLORS.accent,
                  background: `${COLORS.accent}14`,
                  border: `1px solid ${COLORS.accent}33`,
                  borderRadius: 4,
                  padding: "1px 6px",
                  fontWeight: 600,
                }}
              >
                {finding.cve_id}
              </span>
            )}
            {finding.rule_id && (
              <span
                style={{
                  fontFamily: "monospace",
                  fontSize: 10,
                  color: COLORS.textMuted,
                  background: COLORS.cardBgHover,
                  border: `1px solid ${COLORS.border}`,
                  borderRadius: 4,
                  padding: "1px 6px",
                }}
              >
                {finding.rule_id}
              </span>
            )}
            {finding.confidence && (
              <span
                style={{
                  fontSize: 10,
                  color: COLORS.textMuted,
                  background: COLORS.cardBgHover,
                  border: `1px solid ${COLORS.border}`,
                  borderRadius: 4,
                  padding: "1px 6px",
                  textTransform: "capitalize",
                }}
              >
                {finding.confidence} confidence
              </span>
            )}
          </div>
          <h2
            style={{
              fontSize: 14,
              fontWeight: 600,
              color: COLORS.textPrimary,
              lineHeight: 1.4,
              margin: 0,
            }}
          >
            {finding.title}
          </h2>
        </div>
        <button
          onClick={onClose}
          style={{
            width: 26,
            height: 26,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            background: "transparent",
            border: `1px solid ${COLORS.border}`,
            borderRadius: 6,
            color: COLORS.textSecondary,
            cursor: "pointer",
            flexShrink: 0,
          }}
          title="Close details"
        >
          <X size={14} />
        </button>
      </div>

      {/* ── Drawer Body ── */}
      <div
        style={{
          padding: 16,
          overflowY: "auto",
          display: "flex",
          flexDirection: "column",
          gap: 16,
          fontSize: 12,
        }}
      >
        {/* Description */}
        <div>
          <span
            style={{
              fontSize: 10,
              fontWeight: 600,
              color: COLORS.textMuted,
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              display: "block",
              marginBottom: 5,
            }}
          >
            Description
          </span>
          <p
            style={{
              color: COLORS.textSecondary,
              lineHeight: 1.55,
              margin: 0,
              fontSize: 12,
            }}
          >
            {finding.description || "No description provided."}
          </p>
        </div>

        {/* Affected Target / Location */}
        <div>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              marginBottom: 5,
            }}
          >
            <span
              style={{
                fontSize: 10,
                fontWeight: 600,
                color: COLORS.textMuted,
                textTransform: "uppercase",
                letterSpacing: "0.08em",
              }}
            >
              Affected Target
            </span>
            {targetPath !== "—" && (
              <button
                onClick={handleCopyTarget}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                  background: "transparent",
                  border: "none",
                  color: copiedTarget ? COLORS.success : COLORS.textMuted,
                  fontSize: 10,
                  cursor: "pointer",
                  padding: 0,
                }}
              >
                {copiedTarget ? <Check size={11} /> : <Copy size={11} />}
                {copiedTarget ? "Copied" : "Copy"}
              </button>
            )}
          </div>
          <div
            style={{
              background: COLORS.cardBgHover,
              border: `1px solid ${COLORS.border}`,
              borderRadius: 6,
              padding: "9px 12px",
              fontFamily: "monospace",
              fontSize: 11,
            }}
          >
            <div style={{ color: COLORS.textPrimary, wordBreak: "break-all" }}>
              {targetPath}
            </div>
            {finding.start_line && (
              <div style={{ color: COLORS.accent, marginTop: 4, fontWeight: 500 }}>
                Line {finding.start_line}
                {finding.end_line && finding.end_line !== finding.start_line
                  ? ` – ${finding.end_line}`
                  : ""}
              </div>
            )}
            {finding.symbol_name && (
              <div style={{ color: COLORS.textMuted, marginTop: 3 }}>
                Symbol: <span style={{ color: COLORS.textSecondary }}>{finding.symbol_name}</span>
              </div>
            )}
          </div>
        </div>

        {/* Technical Evidence / Matched Pattern */}
        {(finding.matched_pattern || finding.evidence) && (
          <div>
            <span
              style={{
                fontSize: 10,
                fontWeight: 600,
                color: COLORS.textMuted,
                textTransform: "uppercase",
                letterSpacing: "0.08em",
                display: "block",
                marginBottom: 5,
              }}
            >
              Technical Evidence / Matched Pattern
            </span>
            <pre
              style={{
                margin: 0,
                padding: "10px 12px",
                background: COLORS.cardBgHover,
                border: `1px solid ${sevColor}33`,
                borderRadius: 6,
                fontFamily: "monospace",
                fontSize: 11,
                color: sevColor,
                overflowX: "auto",
                whiteSpace: "pre-wrap",
                wordBreak: "break-all",
                lineHeight: 1.45,
              }}
            >
              {typeof finding.matched_pattern === "string"
                ? finding.matched_pattern
                : typeof finding.evidence === "string"
                ? finding.evidence
                : finding.evidence
                ? JSON.stringify(finding.evidence, null, 2)
                : "No pattern snippet recorded."}
            </pre>
          </div>
        )}

        {/* SCA Package Details */}
        {finding.package_name && (
          <div>
            <span
              style={{
                fontSize: 10,
                fontWeight: 600,
                color: COLORS.textMuted,
                textTransform: "uppercase",
                letterSpacing: "0.08em",
                display: "block",
                marginBottom: 5,
              }}
            >
              Dependency & Advisory Details
            </span>
            <div
              style={{
                background: `${COLORS.accent}0d`,
                border: `1px solid ${COLORS.accent}25`,
                borderRadius: 6,
                padding: "10px 12px",
                display: "flex",
                flexDirection: "column",
                gap: 6,
                fontFamily: "monospace",
                fontSize: 11,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span style={{ color: COLORS.textMuted }}>Package:</span>
                <span style={{ color: COLORS.textPrimary, fontWeight: 600 }}>
                  {finding.package_name}
                </span>
              </div>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span style={{ color: COLORS.textMuted }}>Installed:</span>
                <span style={{ color: COLORS.critical, fontWeight: 600 }}>
                  {finding.installed_version || "unknown"}
                </span>
              </div>
              {finding.fixed_version && (
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span style={{ color: COLORS.textMuted }}>Fixed in:</span>
                  <span style={{ color: COLORS.success, fontWeight: 600 }}>
                    {finding.fixed_version}
                  </span>
                </div>
              )}
              {finding.advisory_url && (
                <div style={{ paddingTop: 6, borderTop: `1px solid ${COLORS.accent}20` }}>
                  <a
                    href={finding.advisory_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 4,
                      color: COLORS.accent,
                      textDecoration: "none",
                      fontSize: 11,
                    }}
                  >
                    View Official Advisory <ExternalLink size={11} />
                  </a>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Remediation Recommendation */}
        <div>
          <span
            style={{
              fontSize: 10,
              fontWeight: 600,
              color: finding.suggested_remediation ? COLORS.success : COLORS.textMuted,
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              display: "block",
              marginBottom: 5,
            }}
          >
            Remediation Recommendation
          </span>
          <div
            style={{
              background: finding.suggested_remediation
                ? `${COLORS.success}0f`
                : COLORS.cardBgHover,
              border: `1px solid ${
                finding.suggested_remediation ? `${COLORS.success}35` : COLORS.border
              }`,
              borderRadius: 6,
              padding: "10px 12px",
              color: finding.suggested_remediation ? COLORS.textPrimary : COLORS.textMuted,
              fontFamily: finding.suggested_remediation ? "monospace" : "inherit",
              fontSize: 11,
              lineHeight: 1.5,
            }}
          >
            {finding.suggested_remediation ||
              "No specific remediation guidance recorded for this rule. Consult security best practices."}
          </div>
        </div>

        {/* Metadata Footer */}
        <div
          style={{
            paddingTop: 8,
            borderTop: `1px solid ${COLORS.border}`,
            display: "flex",
            flexDirection: "column",
            gap: 4,
            fontSize: 11,
            color: COLORS.textMuted,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            <span>Category:</span>
            <span style={{ color: COLORS.textSecondary, textTransform: "capitalize" }}>
              {finding.category ? finding.category.replace(/_/g, " ") : "Uncategorized"}
            </span>
          </div>
          {finding.created_at && (
            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <span>Detected:</span>
              <span style={{ color: COLORS.textSecondary, fontFamily: "monospace" }}>
                {formatTimestamp(finding.created_at)}
              </span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── Main SecurityDashboard Component ─────────────────────────────────────────
export function SecurityDashboard({ repositoryId, repositoryName }: SecurityDashboardProps) {
  const [report, setReport] = useState<SecurityReportData | null>(null);
  const [findings, setFindings] = useState<SecurityFindingItem[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [isScanning, setIsScanning] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [severityFilter, setSeverityFilter] = useState<string>("all");
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState<string>("");

  // Selected finding for inspection drawer
  const [selectedFinding, setSelectedFinding] = useState<SecurityFindingItem | null>(null);

  const loadData = useCallback(async () => {
    if (!repositoryId) return;
    setIsLoading(true);
    setError(null);
    try {
      const [rep, fResp] = await Promise.all([
        fetchRepositorySecurityReport(repositoryId),
        fetchRepositorySecurityFindings(repositoryId, {
          severity: severityFilter !== "all" ? severityFilter : undefined,
          finding_type: typeFilter !== "all" ? typeFilter : undefined,
          category: categoryFilter !== "all" ? categoryFilter : undefined,
          search: searchQuery.trim() || undefined,
          limit: 300,
        }),
      ]);
      setReport(rep);
      setFindings(fResp.findings || []);
    } catch (err: any) {
      console.error("Failed to load security audit data:", err);
      setError(err?.message || "Failed to load security findings.");
    } finally {
      setIsLoading(false);
    }
  }, [repositoryId, severityFilter, typeFilter, categoryFilter, searchQuery]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Reset selected finding when repository changes
  useEffect(() => {
    setSelectedFinding(null);
  }, [repositoryId]);

  const handleTriggerScan = async () => {
    if (!repositoryId) return;
    setIsScanning(true);
    setError(null);
    try {
      await triggerSecurityAnalysis(repositoryId);
      await loadData();
    } catch (err: any) {
      console.error("Security scan failed:", err);
      setError(err?.message || "Failed to execute security analysis.");
    } finally {
      setIsScanning(false);
    }
  };

  // Derive counts safely
  const reportObj = report as any;
  const criticalCount =
    reportObj?.severity_counts?.critical ?? report?.critical_count ?? 0;
  const highCount =
    reportObj?.severity_counts?.high ?? report?.high_count ?? 0;
  const mediumCount =
    reportObj?.severity_counts?.medium ?? report?.medium_count ?? 0;
  const lowCount =
    reportObj?.severity_counts?.low ?? report?.low_count ?? 0;
  const totalFindings = report?.total_findings ?? 0;
  const sastCount = report?.sast_count ?? 0;
  const scaCount = report?.sca_count ?? 0;

  // Scan timestamps and status
  const lastScanRaw =
    reportObj?.last_scan_at || report?.updated_at || report?.created_at || null;
  const lastScanAgo = formatTimeAgo(lastScanRaw);
  const lastScanTimestamp = formatTimestamp(lastScanRaw);

  const isScanCompleted = report?.scan_status === "completed" || !!lastScanRaw;
  const isNotScanned =
    !report ||
    report.scan_status === "not_scanned" ||
    (report.total_findings === 0 && !lastScanRaw && !isLoading && !isScanning);

  // Extract unique categories from report or findings
  const categoriesList = useMemo(() => {
    if (report?.category_summary && Object.keys(report.category_summary).length > 0) {
      return Object.keys(report.category_summary).sort();
    }
    const catSet = new Set<string>();
    findings.forEach((f) => {
      if (f.category) catSet.add(f.category);
    });
    return Array.from(catSet).sort();
  }, [report, findings]);

  // Client-side instant filter enhancements (e.g. Rule ID, file path)
  const filteredFindings = useMemo(() => {
    return findings.filter((f) => {
      // Severity check
      if (severityFilter !== "all" && f.severity?.toLowerCase() !== severityFilter.toLowerCase()) {
        return false;
      }
      // Type check
      if (typeFilter !== "all" && f.finding_type?.toLowerCase() !== typeFilter.toLowerCase()) {
        return false;
      }
      // Category check
      if (categoryFilter !== "all" && f.category?.toLowerCase() !== categoryFilter.toLowerCase()) {
        return false;
      }
      // Search check
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim();
        const matchesTitle = f.title?.toLowerCase().includes(q);
        const matchesFile = f.file_path?.toLowerCase().includes(q);
        const matchesPackage = f.package_name?.toLowerCase().includes(q);
        const matchesCve = f.cve_id?.toLowerCase().includes(q);
        const matchesGhsa = f.ghsa_id?.toLowerCase().includes(q);
        const matchesRule = f.rule_id?.toLowerCase().includes(q);
        const matchesCat = f.category?.toLowerCase().includes(q);
        if (
          !matchesTitle &&
          !matchesFile &&
          !matchesPackage &&
          !matchesCve &&
          !matchesGhsa &&
          !matchesRule &&
          !matchesCat
        ) {
          return false;
        }
      }
      return true;
    });
  }, [findings, severityFilter, typeFilter, categoryFilter, searchQuery]);

  // Export report as JSON
  const handleExportJson = () => {
    const exportData = {
      repository_id: repositoryId,
      repository_name: repositoryName,
      exported_at: new Date().toISOString(),
      summary: {
        total_findings: totalFindings,
        critical_count: criticalCount,
        high_count: highCount,
        medium_count: mediumCount,
        low_count: lowCount,
        sast_count: sastCount,
        sca_count: scaCount,
      },
      findings: filteredFindings,
    };
    const blob = new Blob([JSON.stringify(exportData, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `changeradar-security-${repositoryName || repositoryId}.json`;
    link.click();
    URL.revokeObjectURL(url);
  };

  // Input styles
  const inputStyle: React.CSSProperties = {
    background: COLORS.cardBg,
    border: `1px solid ${COLORS.border}`,
    borderRadius: 6,
    color: COLORS.textPrimary,
    fontSize: 12,
    height: 32,
    outline: "none",
    boxSizing: "border-box",
  };

  if (!repositoryId) {
    return (
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          gap: 12,
          padding: "64px 24px",
          border: `1px dashed ${COLORS.border}`,
          borderRadius: 8,
          background: COLORS.cardBg,
          color: COLORS.textMuted,
          fontSize: 13,
          textAlign: "center",
        }}
      >
        <Shield size={32} style={{ color: COLORS.accent, opacity: 0.6 }} />
        <div>
          <div style={{ color: COLORS.textPrimary, fontWeight: 600, fontSize: 14 }}>
            No repository selected
          </div>
          <div style={{ marginTop: 4, color: COLORS.textMuted }}>
            Select a repository from the header selector to inspect security findings.
          </div>
        </div>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <style>{`
        @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.4; } }
        @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
      `}</style>

      {/* ── 1. HEADER SECTION ────────────────────────────────────────────────── */}
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 16,
          paddingBottom: 12,
          borderBottom: `1px solid ${COLORS.border}`,
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <h1
            style={{
              fontSize: 20,
              fontWeight: 700,
              color: COLORS.textPrimary,
              letterSpacing: "-0.01em",
              margin: 0,
            }}
          >
            Security Analysis
          </h1>
          <div
            style={{
              fontSize: 12,
              color: COLORS.textSecondary,
              display: "flex",
              alignItems: "center",
              gap: 6,
            }}
          >
            <span style={{ color: COLORS.textPrimary, fontWeight: 500 }}>
              {repositoryName || repositoryId}
            </span>
            <span style={{ color: COLORS.border }}>•</span>
            <span>Last scanned {lastScanAgo}</span>
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {findings.length > 0 && (
            <button
              onClick={handleExportJson}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                height: 32,
                padding: "0 12px",
                background: "transparent",
                color: COLORS.textSecondary,
                border: `1px solid ${COLORS.border}`,
                borderRadius: 6,
                fontSize: 12,
                fontWeight: 500,
                cursor: "pointer",
                transition: "all 0.15s ease",
              }}
              title="Export findings as JSON"
            >
              <Download size={13} />
              Export
            </button>
          )}

          <button
            onClick={handleTriggerScan}
            disabled={isScanning || isLoading}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 7,
              height: 32,
              padding: "0 14px",
              background: COLORS.accent,
              color: "#ffffff",
              border: "none",
              borderRadius: 6,
              fontSize: 13,
              fontWeight: 500,
              cursor: isScanning || isLoading ? "not-allowed" : "pointer",
              opacity: isScanning ? 0.75 : 1,
              transition: "opacity 0.15s ease",
              whiteSpace: "nowrap",
            }}
          >
            <ShieldAlert
              size={14}
              style={{ animation: isScanning ? "spin 1s linear infinite" : "none" }}
            />
            {isScanning ? "Scanning..." : "Run Security Scan"}
          </button>
        </div>
      </div>

      {/* ── ERROR STATE (Red banner with retry) ─────────────────────────────── */}
      {error && (
        <div
          style={{
            background: `${COLORS.critical}10`,
            border: `1px solid ${COLORS.critical}50`,
            borderRadius: 8,
            padding: "12px 16px",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            color: COLORS.critical,
            fontSize: 13,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <AlertCircle size={16} style={{ flexShrink: 0 }} />
            <span>{error}</span>
          </div>
          <button
            onClick={loadData}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 5,
              height: 28,
              padding: "0 10px",
              background: `${COLORS.critical}20`,
              border: `1px solid ${COLORS.critical}60`,
              borderRadius: 6,
              color: COLORS.critical,
              fontSize: 12,
              fontWeight: 500,
              cursor: "pointer",
            }}
          >
            <RefreshCw size={12} />
            Retry
          </button>
        </div>
      )}

      {/* ── LOADING SKELETON ─────────────────────────────────────────────────── */}
      {isLoading && !report ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {/* Skeleton metric cards */}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: 10 }}>
            {[0, 1, 2, 3, 4].map((i) => (
              <div
                key={i}
                style={{
                  background: COLORS.cardBg,
                  border: `1px solid ${COLORS.border}`,
                  borderRadius: 8,
                  height: 76,
                  animation: "pulse 1.4s ease-in-out infinite",
                  animationDelay: `${i * 0.1}s`,
                }}
              />
            ))}
          </div>

          {/* Skeleton info strip */}
          <div
            style={{
              background: COLORS.cardBg,
              border: `1px solid ${COLORS.border}`,
              borderRadius: 8,
              height: 36,
              animation: "pulse 1.4s ease-in-out infinite",
            }}
          />

          {/* Skeleton rows */}
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {[0, 1, 2, 3, 4].map((i) => (
              <div
                key={i}
                style={{
                  background: COLORS.cardBg,
                  border: `1px solid ${COLORS.border}`,
                  borderRadius: 8,
                  height: 56,
                  animation: "pulse 1.4s ease-in-out infinite",
                  animationDelay: `${i * 0.08}s`,
                }}
              />
            ))}
          </div>
        </div>
      ) : isNotScanned ? (
        /* ── DISTINCT STATE: NOT SCANNED YET ───────────────────────────────── */
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: 16,
            padding: "56px 24px",
            border: `1px dashed ${COLORS.border}`,
            borderRadius: 8,
            background: COLORS.cardBg,
            textAlign: "center",
          }}
        >
          <div
            style={{
              width: 56,
              height: 56,
              borderRadius: "50%",
              background: `${COLORS.accent}14`,
              border: `1px solid ${COLORS.accent}33`,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <ShieldAlert size={28} style={{ color: COLORS.accent }} />
          </div>

          <div style={{ maxWidth: 440 }}>
            <h3
              style={{
                fontSize: 16,
                fontWeight: 600,
                color: COLORS.textPrimary,
                margin: "0 0 6px 0",
              }}
            >
              No Security Scan Performed Yet
            </h3>
            <p
              style={{
                fontSize: 13,
                color: COLORS.textSecondary,
                lineHeight: 1.5,
                margin: 0,
              }}
            >
              Run an automated security audit to analyze repository code for unsafe patterns
              (SAST) and detect known vulnerable open-source dependencies (SCA).
            </p>
          </div>

          <button
            onClick={handleTriggerScan}
            disabled={isScanning}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 8,
              height: 36,
              padding: "0 18px",
              background: COLORS.accent,
              color: "#ffffff",
              border: "none",
              borderRadius: 6,
              fontSize: 13,
              fontWeight: 600,
              cursor: isScanning ? "not-allowed" : "pointer",
            }}
          >
            <ShieldAlert
              size={15}
              style={{ animation: isScanning ? "spin 1s linear infinite" : "none" }}
            />
            {isScanning ? "Running Security Scan..." : "Run Initial Security Scan"}
          </button>
        </div>
      ) : (
        <>
          {/* ── 2. SUMMARY METRICS ROW ────────────────────────────────────────── */}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: 10 }}>
            <MetricCard
              label="Total Findings"
              value={totalFindings}
              valueColor={totalFindings > 0 ? COLORS.critical : COLORS.textPrimary}
              icon={<Shield size={14} style={{ color: COLORS.textMuted }} />}
            />
            <MetricCard
              label="Critical"
              value={criticalCount}
              valueColor={COLORS.critical}
              icon={
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: "50%",
                    background: COLORS.critical,
                  }}
                />
              }
            />
            <MetricCard
              label="High"
              value={highCount}
              valueColor={COLORS.high}
              icon={
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: "50%",
                    background: COLORS.high,
                  }}
                />
              }
            />
            <MetricCard
              label="Medium"
              value={mediumCount}
              valueColor={COLORS.medium}
              icon={
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: "50%",
                    background: COLORS.medium,
                  }}
                />
              }
            />
            <MetricCard
              label="Low"
              value={lowCount}
              valueColor={COLORS.low}
              icon={
                <span
                  style={{
                    width: 8,
                    height: 8,
                    borderRadius: "50%",
                    background: COLORS.low,
                  }}
                />
              }
            />
          </div>

          {/* ── 3. SCAN INFO STRIP ────────────────────────────────────────────── */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              padding: "8px 14px",
              background: COLORS.cardBg,
              border: `1px solid ${COLORS.border}`,
              borderRadius: 8,
              fontSize: 12,
              color: COLORS.textSecondary,
              overflowX: "auto",
              whiteSpace: "nowrap",
            }}
          >
            <span>
              SAST Code Findings:{" "}
              <strong style={{ color: COLORS.textPrimary, fontWeight: 600 }}>
                {sastCount}
              </strong>
            </span>

            <span style={{ margin: "0 10px", color: COLORS.border }}>|</span>

            <span>
              Vulnerable Dependencies:{" "}
              <strong style={{ color: COLORS.textPrimary, fontWeight: 600 }}>
                {scaCount}
              </strong>
            </span>

            <span style={{ margin: "0 10px", color: COLORS.border }}>|</span>

            <span>
              Status:{" "}
              <span
                style={{
                  color:
                    criticalCount > 0
                      ? COLORS.critical
                      : totalFindings === 0
                      ? COLORS.success
                      : COLORS.warning,
                  fontWeight: 600,
                  textTransform: "capitalize",
                }}
              >
                {report?.scan_status || "Completed"}
              </span>
            </span>

            <span style={{ margin: "0 10px", color: COLORS.border }}>|</span>

            <span>
              Last Scan:{" "}
              <span style={{ fontFamily: "monospace", color: COLORS.textSecondary }}>
                {lastScanTimestamp}
              </span>
            </span>
          </div>

          {/* ── 4. QUICK SEVERITY PILLS & FILTER BAR ─────────────────────────── */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              flexWrap: "wrap",
            }}
          >
            {/* Quick Severity Filter Pills */}
            <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
              {[
                { id: "all", label: "All", count: totalFindings, color: COLORS.textPrimary },
                { id: "critical", label: "Critical", count: criticalCount, color: COLORS.critical },
                { id: "high", label: "High", count: highCount, color: COLORS.high },
                { id: "medium", label: "Medium", count: mediumCount, color: COLORS.medium },
                { id: "low", label: "Low", count: lowCount, color: COLORS.low },
              ].map((pill) => {
                const isActive = severityFilter === pill.id;
                return (
                  <button
                    key={pill.id}
                    onClick={() => setSeverityFilter(pill.id)}
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 6,
                      height: 32,
                      padding: "0 10px",
                      borderRadius: 6,
                      fontSize: 12,
                      fontWeight: isActive ? 600 : 500,
                      background: isActive ? `${pill.color}20` : COLORS.cardBg,
                      color: isActive ? pill.color : COLORS.textSecondary,
                      border: `1px solid ${isActive ? `${pill.color}66` : COLORS.border}`,
                      cursor: "pointer",
                      transition: "all 0.15s ease",
                    }}
                  >
                    <span>{pill.label}</span>
                    <span
                      style={{
                        fontSize: 10,
                        padding: "1px 5px",
                        borderRadius: 4,
                        background: isActive ? `${pill.color}33` : `${COLORS.cardBgHover}`,
                        color: isActive ? pill.color : COLORS.textMuted,
                        fontFamily: "monospace",
                      }}
                    >
                      {pill.count}
                    </span>
                  </button>
                );
              })}
            </div>

            {/* Search Input */}
            <div style={{ position: "relative", flex: 1, minWidth: 200 }}>
              <Search
                size={13}
                style={{
                  position: "absolute",
                  left: 9,
                  top: "50%",
                  transform: "translateY(-50%)",
                  color: COLORS.textMuted,
                  pointerEvents: "none",
                }}
              />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search CVE, package, file, or rule ID..."
                style={{
                  ...inputStyle,
                  width: "100%",
                  paddingLeft: 28,
                  paddingRight: searchQuery ? 28 : 10,
                }}
              />
              {searchQuery && (
                <button
                  onClick={() => setSearchQuery("")}
                  style={{
                    position: "absolute",
                    right: 8,
                    top: "50%",
                    transform: "translateY(-50%)",
                    background: "transparent",
                    border: "none",
                    color: COLORS.textMuted,
                    cursor: "pointer",
                    padding: 0,
                    display: "flex",
                    alignItems: "center",
                  }}
                >
                  <X size={12} />
                </button>
              )}
            </div>

            {/* Type Dropdown */}
            <div style={{ position: "relative", flexShrink: 0 }}>
              <select
                value={typeFilter}
                onChange={(e) => setTypeFilter(e.target.value)}
                style={{
                  ...inputStyle,
                  paddingLeft: 10,
                  paddingRight: 26,
                  appearance: "none",
                  WebkitAppearance: "none",
                  cursor: "pointer",
                }}
              >
                <option value="all">All Types</option>
                <option value="sast">SAST (Code)</option>
                <option value="sca">SCA (Dependencies)</option>
              </select>
              <ChevronDown
                size={12}
                style={{
                  position: "absolute",
                  right: 8,
                  top: "50%",
                  transform: "translateY(-50%)",
                  color: COLORS.textMuted,
                  pointerEvents: "none",
                }}
              />
            </div>

            {/* Category Dropdown */}
            {categoriesList.length > 0 && (
              <div style={{ position: "relative", flexShrink: 0 }}>
                <select
                  value={categoryFilter}
                  onChange={(e) => setCategoryFilter(e.target.value)}
                  style={{
                    ...inputStyle,
                    paddingLeft: 10,
                    paddingRight: 26,
                    appearance: "none",
                    WebkitAppearance: "none",
                    cursor: "pointer",
                    maxWidth: 160,
                  }}
                >
                  <option value="all">All Categories</option>
                  {categoriesList.map((cat) => (
                    <option key={cat} value={cat}>
                      {cat.replace(/_/g, " ")}
                    </option>
                  ))}
                </select>
                <ChevronDown
                  size={12}
                  style={{
                    position: "absolute",
                    right: 8,
                    top: "50%",
                    transform: "translateY(-50%)",
                    color: COLORS.textMuted,
                    pointerEvents: "none",
                  }}
                />
              </div>
            )}

            {/* Clear Filters Button */}
            {(severityFilter !== "all" ||
              typeFilter !== "all" ||
              categoryFilter !== "all" ||
              searchQuery) && (
              <button
                onClick={() => {
                  setSeverityFilter("all");
                  setTypeFilter("all");
                  setCategoryFilter("all");
                  setSearchQuery("");
                }}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                  height: 32,
                  padding: "0 10px",
                  background: "transparent",
                  border: `1px solid ${COLORS.border}`,
                  borderRadius: 6,
                  color: COLORS.textMuted,
                  fontSize: 11,
                  cursor: "pointer",
                  flexShrink: 0,
                }}
              >
                <X size={12} />
                Reset Filters
              </button>
            )}
          </div>

          {/* ── 5. FINDINGS LIST & INSPECTION DRAWER ─────────────────────────── */}
          <div
            style={{
              display: "grid",
              gridTemplateColumns: selectedFinding ? "1fr 380px" : "1fr",
              gap: 12,
              alignItems: "start",
            }}
          >
            {/* Findings Rows Container */}
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {totalFindings === 0 && isScanCompleted ? (
                /* Clean state: Scan completed with 0 findings */
                <div
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: 12,
                    padding: "60px 24px",
                    border: `1px dashed ${COLORS.border}`,
                    borderRadius: 8,
                    background: COLORS.cardBg,
                    textAlign: "center",
                  }}
                >
                  <div
                    style={{
                      width: 52,
                      height: 52,
                      borderRadius: "50%",
                      background: `${COLORS.success}14`,
                      border: `1px solid ${COLORS.success}33`,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                    }}
                  >
                    <ShieldCheck size={28} style={{ color: COLORS.success }} />
                  </div>
                  <div>
                    <h3
                      style={{
                        fontSize: 15,
                        fontWeight: 600,
                        color: COLORS.textPrimary,
                        margin: "0 0 4px 0",
                      }}
                    >
                      Zero Vulnerabilities Detected
                    </h3>
                    <p style={{ fontSize: 13, color: COLORS.textSecondary, margin: 0 }}>
                      All static analysis rules and open-source dependency checks passed cleanly.
                    </p>
                  </div>
                </div>
              ) : filteredFindings.length === 0 ? (
                /* No findings match filters */
                <div
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: 10,
                    padding: "48px 24px",
                    border: `1px dashed ${COLORS.border}`,
                    borderRadius: 8,
                    background: COLORS.cardBg,
                    textAlign: "center",
                  }}
                >
                  <Search size={28} style={{ color: COLORS.textMuted, opacity: 0.7 }} />
                  <span
                    style={{
                      fontSize: 14,
                      fontWeight: 600,
                      color: COLORS.textPrimary,
                    }}
                  >
                    No matching findings
                  </span>
                  <span style={{ fontSize: 12, color: COLORS.textMuted }}>
                    No security findings match your current search query or filter selection.
                  </span>
                  <button
                    onClick={() => {
                      setSeverityFilter("all");
                      setTypeFilter("all");
                      setCategoryFilter("all");
                      setSearchQuery("");
                    }}
                    style={{
                      marginTop: 6,
                      height: 28,
                      padding: "0 12px",
                      background: COLORS.cardBgHover,
                      border: `1px solid ${COLORS.border}`,
                      borderRadius: 6,
                      color: COLORS.accent,
                      fontSize: 12,
                      cursor: "pointer",
                      fontWeight: 500,
                    }}
                  >
                    Reset Filters
                  </button>
                </div>
              ) : (
                /* Findings list */
                filteredFindings.map((finding) => (
                  <FindingRow
                    key={finding.id}
                    finding={finding}
                    isSelected={selectedFinding?.id === finding.id}
                    onClick={() =>
                      setSelectedFinding(
                        selectedFinding?.id === finding.id ? null : finding
                      )
                    }
                  />
                ))
              )}
            </div>

            {/* Inspection Drawer */}
            {selectedFinding && (
              <FindingDetailPanel
                finding={selectedFinding}
                onClose={() => setSelectedFinding(null)}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}
