"use client";

import { useState, useEffect, useMemo } from "react";
import {
  CircleHelp,
  X,
  Search,
  BookOpen,
  Network,
  ShieldCheck,
  Cpu,
  FileCode,
  GitBranch,
  Terminal,
  Keyboard,
  HelpCircle,
  Copy,
  Check,
  ExternalLink,
  Sparkles,
  Layers,
  Activity,
  AlertTriangle,
  Download,
  FolderCode,
  Sliders,
  Play
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface HelpNotesModalProps {
  isOpen: boolean;
  onClose: () => void;
  onNavigateTab?: (tab: string) => void;
  onOpenScanModal?: () => void;
}

export function HelpNotesModal({
  isOpen,
  onClose,
  onNavigateTab,
  onOpenScanModal,
}: HelpNotesModalProps) {
  const [activeSection, setActiveSection] = useState<string>("quickstart");
  const [searchQuery, setSearchQuery] = useState("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Interactive Risk Simulator state inside Help
  const [simImpactedFiles, setSimImpactedFiles] = useState<number>(6);
  const [simDownstreamNodes, setSimDownstreamNodes] = useState<number>(14);
  const [simHasTestGaps, setSimHasTestGaps] = useState<boolean>(true);
  const [simHasSensitivePaths, setSimHasSensitivePaths] = useState<boolean>(true);

  // Close on Esc key
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape" && isOpen) {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  const copyToClipboard = (text: string, key: string) => {
    navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  // Interactive risk score preview calculation
  const calculatedRisk = useMemo(() => {
    let score = 0;
    // Structural score
    score += Math.min(30, simImpactedFiles * 3.5);
    score += Math.min(30, simDownstreamNodes * 2.0);
    // Sensitive paths (auth/db/crypto)
    if (simHasSensitivePaths) score += 20;
    // Test gaps multiplier
    if (simHasTestGaps) score += 20;

    const finalScore = Math.min(100, Math.round(score));
    const level = finalScore >= 75 ? "CRITICAL" : finalScore >= 50 ? "HIGH" : finalScore >= 25 ? "MEDIUM" : "LOW";
    return { score: finalScore, level };
  }, [simImpactedFiles, simDownstreamNodes, simHasTestGaps, simHasSensitivePaths]);

  const sections = [
    { id: "quickstart", title: "Quick Start Guide", icon: BookOpen, tag: "Essential" },
    { id: "graph", title: "AST & Knowledge Graph", icon: Network, tag: "Engine" },
    { id: "blast-radius", title: "Blast Radius Analysis", icon: Activity, tag: "Core" },
    { id: "risk-engine", title: "Deterministic Risk Engine", icon: ShieldCheck, tag: "Formula" },
    { id: "sarif-cicd", title: "SARIF & CI/CD Automation", icon: Terminal, tag: "Integrations" },
    { id: "providers", title: "Git Providers & Security", icon: GitBranch, tag: "Auth" },
    { id: "shortcuts", title: "Keyboard Shortcuts", icon: Keyboard, tag: "Productivity" },
    { id: "faq", title: "Troubleshooting & FAQ", icon: HelpCircle, tag: "Support" },
  ];

  const filteredSections = useMemo(() => {
    if (!searchQuery) return sections;
    const query = searchQuery.toLowerCase();
    return sections.filter((s) => s.title.toLowerCase().includes(query) || s.id.includes(query));
  }, [sections, searchQuery]);

  if (!isOpen) return null;

  const githubWorkflowExample = `name: ChangeRadar Impact Analysis
on:
  pull_request:
    branches: [main, master]

jobs:
  analyze-blast-radius:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Run ChangeRadar Scan
        run: |
          curl -X POST "https://ChangeRadar.local/api/scan" \\
            -H "Content-Type: application/json" \\
            -d '{"repository_url": "\${{ github.repository }}", "head_ref": "\${{ github.head_ref }}", "base_ref": "\${{ github.base_ref }}"}'

      - name: Upload SARIF to GitHub Security
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: results.sarif
          category: ChangeRadar-risk-analysis`;

  const gitlabCiExample = `ChangeRadar_analysis:
  stage: test
  image: alpine:latest
  script:
    - apk add --no-cache curl jq
    - curl -X POST "$ChangeRadar_API_URL/api/scan" \\
        -H "Content-Type: application/json" \\
        -d "{\\"repository_url\\": \\"$CI_PROJECT_URL\\", \\"head_ref\\": \\"$CI_COMMIT_SHA\\"}"
  artifacts:
    reports:
      sast: gl-sast-report.json`;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6 md:p-10 bg-background/80 backdrop-blur-md animate-in fade-in duration-200">
      <div className="relative flex flex-col h-[90vh] max-h-[860px] w-full max-w-5xl rounded-2xl border border-border bg-card shadow-2xl text-card-foreground overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border/80 bg-surface/90 px-6 py-4 backdrop-blur">
          <div className="flex items-center gap-3">
            <div className="flex size-9 items-center justify-center rounded-xl bg-primary/10 text-primary">
              <CircleHelp className="size-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-lg font-bold">ChangeRadar Documentation & Reference Hub</h2>
                <Badge variant="outline" className="text-[10px] bg-primary/5 text-primary border-primary/20">
                  v0.1.5 Reference
                </Badge>
              </div>
              <p className="text-xs text-muted-foreground">
                Comprehensive guide to AST parsing, deterministic blast radius calculations, risk scoring, and SARIF exports.
              </p>
            </div>
          </div>

          <button
            onClick={onClose}
            className="flex size-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
            aria-label="Close modal"
          >
            <X className="size-5" />
          </button>
        </div>

        {/* Modal Body: Sidebar + Main Content */}
        <div className="flex flex-1 min-h-0 flex-col md:flex-row overflow-hidden">
          {/* Left Sidebar */}
          <aside className="w-full md:w-64 border-b md:border-b-0 md:border-r border-border/80 bg-muted/20 flex flex-col shrink-0">
            {/* Search Input */}
            <div className="p-3 border-b border-border/60">
              <label className="flex h-9 items-center gap-2 rounded-lg border border-border bg-background px-2.5 text-xs text-muted-foreground focus-within:border-primary focus-within:ring-1 focus-within:ring-primary/20">
                <Search className="size-3.5 shrink-0" />
                <input
                  type="search"
                  placeholder="Search docs & notes..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="flex-1 bg-transparent text-xs text-foreground placeholder:text-muted-foreground outline-none"
                />
                {searchQuery && (
                  <button onClick={() => setSearchQuery("")}>
                    <X className="size-3 text-muted-foreground" />
                  </button>
                )}
              </label>
            </div>

            {/* Navigation List */}
            <nav className="flex-1 overflow-y-auto p-2 space-y-1">
              {filteredSections.map((sec) => {
                const Icon = sec.icon;
                const isActive = activeSection === sec.id;
                return (
                  <button
                    key={sec.id}
                    onClick={() => setActiveSection(sec.id)}
                    className={`flex w-full items-center justify-between rounded-lg px-3 py-2.5 text-xs font-medium transition-all ${
                      isActive
                        ? "bg-primary/10 text-primary font-semibold shadow-xs"
                        : "text-muted-foreground hover:bg-muted/60 hover:text-foreground"
                    }`}
                  >
                    <div className="flex items-center gap-2.5 truncate">
                      <Icon className={`size-4 shrink-0 ${isActive ? "text-primary" : "text-muted-foreground"}`} />
                      <span className="truncate">{sec.title}</span>
                    </div>
                    <Badge variant="outline" className="text-[9px] px-1 py-0 text-muted-foreground shrink-0 border-border/60">
                      {sec.tag}
                    </Badge>
                  </button>
                );
              })}
            </nav>

            {/* Sidebar Footer CTA */}
            <div className="p-3 border-t border-border/60 bg-background/50">
              <div className="text-[11px] font-semibold text-foreground">Need quick help?</div>
              <p className="text-[10px] text-muted-foreground mt-0.5">
                Scan your workspace or local folders with AST precision.
              </p>
              {onOpenScanModal && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    onClose();
                    onOpenScanModal();
                  }}
                  className="mt-2 w-full h-7 text-xs bg-surface"
                >
                  <FolderCode className="size-3 mr-1.5" /> Start Scan Now
                </Button>
              )}
            </div>
          </aside>

          {/* Right Main Content Panel */}
          <main className="flex-1 min-w-0 overflow-y-auto p-6 sm:p-8 space-y-6">
            {/* 1. QUICK START */}
            {activeSection === "quickstart" && (
              <div className="space-y-6 animate-in fade-in duration-150">
                <div>
                  <h3 className="text-xl font-bold flex items-center gap-2 text-foreground">
                    <BookOpen className="size-5 text-primary" />
                    Getting Started with ChangeRadar
                  </h3>
                  <p className="mt-1 text-sm text-muted-foreground leading-relaxed">
                    ChangeRadar is an architectural intelligence and blast radius analysis platform that parses source code ASTs to deterministically model dependency risks before pull requests merge.
                  </p>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  <div className="rounded-xl border border-border/80 bg-surface p-4 shadow-xs">
                    <div className="flex size-7 items-center justify-center rounded-lg bg-emerald-500/10 text-emerald-500 font-bold text-xs">
                      1
                    </div>
                    <div className="mt-2.5 font-semibold text-xs text-foreground">Scan Workspace</div>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      Point ChangeRadar to a GitHub repo, GitLab project, or local folder to construct the initial AST Knowledge Graph.
                    </p>
                  </div>
                  <div className="rounded-xl border border-border/80 bg-surface p-4 shadow-xs">
                    <div className="flex size-7 items-center justify-center rounded-lg bg-indigo-500/10 text-indigo-500 font-bold text-xs">
                      2
                    </div>
                    <div className="mt-2.5 font-semibold text-xs text-foreground">Calculate Blast Radius</div>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      ChangeRadar traces direct callers and transitive dependencies up to 3 levels deep to reveal ripple effects.
                    </p>
                  </div>
                  <div className="rounded-xl border border-border/80 bg-surface p-4 shadow-xs">
                    <div className="flex size-7 items-center justify-center rounded-lg bg-amber-500/10 text-amber-500 font-bold text-xs">
                      3
                    </div>
                    <div className="mt-2.5 font-semibold text-xs text-foreground">Review & Export SARIF</div>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      Inspect deterministic risk scores, verify test coverage, and export SARIF v2.1.0 to block risky PRs in CI/CD.
                    </p>
                  </div>
                </div>

                <div className="rounded-xl border border-border bg-muted/20 p-4 space-y-2">
                  <h4 className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                    <Sparkles className="size-4 text-primary" /> Supported Languages & Ecosystems
                  </h4>
                  <p className="text-xs text-muted-foreground">
                    ChangeRadar comes with native AST parsers for <strong>Python</strong> (<code className="text-primary font-mono text-[11px]">.py</code>), <strong>TypeScript / JavaScript</strong> (<code className="text-primary font-mono text-[11px]">.ts</code>, <code className="text-primary font-mono text-[11px]">.tsx</code>, <code className="text-primary font-mono text-[11px]">.js</code>), <strong>Kotlin</strong> (<code className="text-primary font-mono text-[11px]">.kt</code>, <code className="text-primary font-mono text-[11px]">.kts</code>), <strong>Java</strong>, and <strong>Go</strong>.
                  </p>
                </div>
              </div>
            )}

            {/* 2. AST & KNOWLEDGE GRAPH */}
            {activeSection === "graph" && (
              <div className="space-y-6 animate-in fade-in duration-150">
                <div>
                  <h3 className="text-xl font-bold flex items-center gap-2 text-foreground">
                    <Network className="size-5 text-primary" />
                    AST Engine & Dependency Knowledge Graph
                  </h3>
                  <p className="mt-1 text-sm text-muted-foreground">
                    How ChangeRadar resolves module imports, detects circular dependencies, and measures graph resolution quality.
                  </p>
                </div>

                <div className="space-y-3 text-xs">
                  <div className="rounded-xl border border-border p-4 bg-surface space-y-2">
                    <div className="font-semibold text-foreground flex items-center gap-2">
                      <Badge variant="success">VERIFIED</Badge>
                      <span>Graph Quality Statuses</span>
                    </div>
                    <ul className="list-disc list-inside space-y-1.5 text-muted-foreground">
                      <li><strong className="text-foreground">VERIFIED (Resolution &ge; 90%):</strong> Almost all internal module specifiers and package references are mapped to precise AST nodes.</li>
                      <li><strong className="text-foreground">DEGRADED (Resolution &lt; 90%):</strong> Some external packages or dynamic workspace aliases could not be statically resolved. Blast radius calculations still operate safely using fallback dependency heuristics.</li>
                      <li><strong className="text-foreground">POOR (Resolution &lt; 50%):</strong> High number of unmapped relative paths. ChangeRadar flags this state to prompt project path alias verification.</li>
                    </ul>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div className="rounded-xl border border-border p-3.5 bg-surface">
                      <div className="font-semibold text-foreground">Cyclic Dependency Detection</div>
                      <p className="mt-1 text-muted-foreground text-[11px]">
                        Identifies recursive import loops (e.g. Module A &rarr; Module B &rarr; Module A) which can cause runtime initialization crashes during hot-reloads or bundling.
                      </p>
                    </div>
                    <div className="rounded-xl border border-border p-3.5 bg-surface">
                      <div className="font-semibold text-foreground">Orphan Module Candidates</div>
                      <p className="mt-1 text-muted-foreground text-[11px]">
                        Highlights dead code or unreferenced modules with zero in-degree callers across your codebase.
                      </p>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* 3. BLAST RADIUS */}
            {activeSection === "blast-radius" && (
              <div className="space-y-6 animate-in fade-in duration-150">
                <div>
                  <h3 className="text-xl font-bold flex items-center gap-2 text-foreground">
                    <Activity className="size-5 text-primary" />
                    Blast Radius & Downstream Propagation
                  </h3>
                  <p className="mt-1 text-sm text-muted-foreground">
                    Understanding direct callers, transitive impact chains, and entrypoint exposure.
                  </p>
                </div>

                <div className="rounded-xl border border-border p-4 bg-surface space-y-3 text-xs">
                  <div className="font-semibold text-foreground">Traversal Depth Rules</div>
                  <p className="text-muted-foreground">
                    When files or symbols change in a pull request, ChangeRadar traverses reverse dependency edges up to <strong>Depth 3</strong>:
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
                    <div className="p-2.5 rounded-lg bg-muted/40 border border-border/60">
                      <div className="font-semibold text-emerald-600 dark:text-emerald-400">Depth 1: Direct Callers</div>
                      <p className="mt-1 text-[11px] text-muted-foreground">Files that directly import the modified symbol or module.</p>
                    </div>
                    <div className="p-2.5 rounded-lg bg-muted/40 border border-border/60">
                      <div className="font-semibold text-amber-600 dark:text-amber-400">Depth 2: Secondary Consumers</div>
                      <p className="mt-1 text-[11px] text-muted-foreground">Services or controllers consuming the direct callers.</p>
                    </div>
                    <div className="p-2.5 rounded-lg bg-muted/40 border border-border/60">
                      <div className="font-semibold text-indigo-600 dark:text-indigo-400">Depth 3: Entrypoint Routes</div>
                      <p className="mt-1 text-[11px] text-muted-foreground">Public API endpoints, CLI scripts, and webhook listeners.</p>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* 4. RISK ENGINE */}
            {activeSection === "risk-engine" && (
              <div className="space-y-6 animate-in fade-in duration-150">
                <div>
                  <h3 className="text-xl font-bold flex items-center gap-2 text-foreground">
                    <ShieldCheck className="size-5 text-primary" />
                    Deterministic Risk Engine & Scoring Formula
                  </h3>
                  <p className="mt-1 text-sm text-muted-foreground">
                    ChangeRadar uses deterministic weighted calculations instead of non-deterministic LLM hallucination for safety metrics.
                  </p>
                </div>

                {/* Formula Breakdown */}
                <div className="rounded-xl border border-border p-4 bg-muted/20 space-y-3 text-xs">
                  <div className="font-mono font-bold text-primary text-sm">
                    Risk Score = W_struct + W_test_gap + W_sensitive + W_entrypoint
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-[11px]">
                    <div className="p-2 rounded bg-surface border border-border/80">
                      <strong className="text-foreground">1. Structural Weight (40%):</strong> Based on modified file count, line churn, and downstream impacted nodes count.
                    </div>
                    <div className="p-2 rounded bg-surface border border-border/80">
                      <strong className="text-foreground">2. Test Gap Multiplier (25%):</strong> Penalizes changes touching code paths where no associated test/spec files were modified or detected.
                    </div>
                    <div className="p-2 rounded bg-surface border border-border/80">
                      <strong className="text-foreground">3. Sensitive Path Weight (20%):</strong> Elevates risk when changes touch <code className="font-mono text-primary">auth/</code>, <code className="font-mono text-primary">payment/</code>, <code className="font-mono text-primary">security/</code>, or DB migration files.
                    </div>
                    <div className="p-2 rounded bg-surface border border-border/80">
                      <strong className="text-foreground">4. Entrypoint Exposure (15%):</strong> Accounts for exposed public REST/GraphQL endpoints in the blast radius.
                    </div>
                  </div>
                </div>

                {/* Interactive Simulator */}
                <div className="rounded-xl border border-primary/30 bg-primary/5 p-4 space-y-4">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Sliders className="size-4 text-primary" />
                      <h4 className="text-xs font-bold text-foreground">Interactive Risk Score Calculator</h4>
                    </div>
                    <Badge variant={calculatedRisk.level === "CRITICAL" ? "destructive" : calculatedRisk.level === "HIGH" ? "warning" : "success"}>
                      Score: {calculatedRisk.score}/100 ({calculatedRisk.level})
                    </Badge>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
                    <div>
                      <label className="flex justify-between text-[11px] font-medium text-muted-foreground">
                        <span>Changed Files: {simImpactedFiles}</span>
                      </label>
                      <input
                        type="range"
                        min="1"
                        max="20"
                        value={simImpactedFiles}
                        onChange={(e) => setSimImpactedFiles(Number(e.target.value))}
                        className="w-full mt-1 accent-primary"
                      />
                    </div>
                    <div>
                      <label className="flex justify-between text-[11px] font-medium text-muted-foreground">
                        <span>Downstream Impacted Nodes: {simDownstreamNodes}</span>
                      </label>
                      <input
                        type="range"
                        min="0"
                        max="50"
                        value={simDownstreamNodes}
                        onChange={(e) => setSimDownstreamNodes(Number(e.target.value))}
                        className="w-full mt-1 accent-primary"
                      />
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-4 pt-1 text-xs">
                    <label className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={simHasSensitivePaths}
                        onChange={(e) => setSimHasSensitivePaths(e.target.checked)}
                        className="rounded accent-primary"
                      />
                      <span>Touches Sensitive Path (<code className="font-mono text-[10px]">auth</code>, <code className="font-mono text-[10px]">crypto</code>, <code className="font-mono text-[10px]">db</code>)</span>
                    </label>
                    <label className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={simHasTestGaps}
                        onChange={(e) => setSimHasTestGaps(e.target.checked)}
                        className="rounded accent-primary"
                      />
                      <span>Test Gap Detected (No tests modified)</span>
                    </label>
                  </div>
                </div>
              </div>
            )}

            {/* 5. SARIF & CI/CD */}
            {activeSection === "sarif-cicd" && (
              <div className="space-y-6 animate-in fade-in duration-150">
                <div>
                  <h3 className="text-xl font-bold flex items-center gap-2 text-foreground">
                    <Terminal className="size-5 text-primary" />
                    SARIF & CI/CD Pipeline Automation
                  </h3>
                  <p className="mt-1 text-sm text-muted-foreground">
                    Export industry-standard SARIF (Static Analysis Results Interchange Format v2.1.0) reports to natively show security warnings in GitHub Code Scanning and GitLab Security dashboards.
                  </p>
                </div>

                {/* GitHub Actions Snippet */}
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                      <FileCode className="size-4 text-emerald-500" /> GitHub Actions Workflow (<code className="text-primary font-mono text-[11px]">.github/workflows/ChangeRadar.yml</code>)
                    </span>
                    <button
                      onClick={() => copyToClipboard(githubWorkflowExample, "gh-wf")}
                      className="flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground font-medium"
                    >
                      {copiedKey === "gh-wf" ? <Check className="size-3 text-emerald-500" /> : <Copy className="size-3" />}
                      {copiedKey === "gh-wf" ? "Copied" : "Copy YAML"}
                    </button>
                  </div>
                  <pre className="p-3.5 rounded-xl bg-muted/70 text-[11px] font-mono overflow-x-auto text-foreground border border-border">
                    {githubWorkflowExample}
                  </pre>
                </div>

                {/* GitLab CI Snippet */}
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                      <FileCode className="size-4 text-indigo-500" /> GitLab CI Configuration (<code className="text-primary font-mono text-[11px]">.gitlab-ci.yml</code>)
                    </span>
                    <button
                      onClick={() => copyToClipboard(gitlabCiExample, "gl-ci")}
                      className="flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground font-medium"
                    >
                      {copiedKey === "gl-ci" ? <Check className="size-3 text-emerald-500" /> : <Copy className="size-3" />}
                      {copiedKey === "gl-ci" ? "Copied" : "Copy YAML"}
                    </button>
                  </div>
                  <pre className="p-3.5 rounded-xl bg-muted/70 text-[11px] font-mono overflow-x-auto text-foreground border border-border">
                    {gitlabCiExample}
                  </pre>
                </div>
              </div>
            )}

            {/* 6. PROVIDERS & SECURITY */}
            {activeSection === "providers" && (
              <div className="space-y-6 animate-in fade-in duration-150">
                <div>
                  <h3 className="text-xl font-bold flex items-center gap-2 text-foreground">
                    <GitBranch className="size-5 text-primary" />
                    Git Providers, Token Isolation & Privacy
                  </h3>
                  <p className="mt-1 text-sm text-muted-foreground">
                    How ChangeRadar connects with GitHub and GitLab while enforcing strict user session isolation.
                  </p>
                </div>

                <div className="rounded-xl border border-border p-4 bg-surface space-y-3 text-xs">
                  <div className="font-semibold text-foreground">User-Scoped Token Isolation</div>
                  <p className="text-muted-foreground">
                    GitHub Personal Access Tokens (PATs) and GitLab access tokens are encrypted and strictly bound to your active user session. When you log out, tokens are purged from memory to prevent cross-account credential leakage.
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                    <div className="p-3 rounded-lg bg-muted/40 border border-border/60">
                      <div className="font-semibold text-foreground">GitHub Token Permissions</div>
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        Requires <code className="font-mono text-primary">repo</code> (for private repositories) or <code className="font-mono text-primary">public_repo</code> (for open source analysis).
                      </p>
                    </div>
                    <div className="p-3 rounded-lg bg-muted/40 border border-border/60">
                      <div className="font-semibold text-foreground">Local Workspace Scans</div>
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        Requires zero remote credentials! ChangeRadar parses directly from your local filesystem.
                      </p>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* 7. KEYBOARD SHORTCUTS */}
            {activeSection === "shortcuts" && (
              <div className="space-y-6 animate-in fade-in duration-150">
                <div>
                  <h3 className="text-xl font-bold flex items-center gap-2 text-foreground">
                    <Keyboard className="size-5 text-primary" />
                    Keyboard Shortcuts & Hotkeys
                  </h3>
                  <p className="mt-1 text-sm text-muted-foreground">
                    Speed up your navigation across the knowledge graph and blast radius tools.
                  </p>
                </div>

                <div className="rounded-xl border border-border overflow-hidden">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-muted/60 border-b border-border text-muted-foreground font-semibold">
                      <tr>
                        <th className="p-3">Action</th>
                        <th className="p-3">Windows / Linux</th>
                        <th className="p-3">macOS</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/60">
                      <tr>
                        <td className="p-3 font-medium text-foreground">Focus Global Search</td>
                        <td className="p-3 font-mono text-xs"><kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">Ctrl</kbd> + <kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">K</kbd></td>
                        <td className="p-3 font-mono text-xs"><kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">Cmd</kbd> + <kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">K</kbd></td>
                      </tr>
                      <tr>
                        <td className="p-3 font-medium text-foreground">Open Documentation & Help</td>
                        <td className="p-3 font-mono text-xs"><kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">?</kbd> or <kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">F1</kbd></td>
                        <td className="p-3 font-mono text-xs"><kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">?</kbd></td>
                      </tr>
                      <tr>
                        <td className="p-3 font-medium text-foreground">Open Scan Modal</td>
                        <td className="p-3 font-mono text-xs"><kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">Ctrl</kbd> + <kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">N</kbd></td>
                        <td className="p-3 font-mono text-xs"><kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">Cmd</kbd> + <kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">N</kbd></td>
                      </tr>
                      <tr>
                        <td className="p-3 font-medium text-foreground">Close Active Modal / Dropdown</td>
                        <td className="p-3 font-mono text-xs"><kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">Esc</kbd></td>
                        <td className="p-3 font-mono text-xs"><kbd className="px-1.5 py-0.5 rounded bg-muted border border-border">Esc</kbd></td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* 8. TROUBLESHOOTING & FAQ */}
            {activeSection === "faq" && (
              <div className="space-y-6 animate-in fade-in duration-150">
                <div>
                  <h3 className="text-xl font-bold flex items-center gap-2 text-foreground">
                    <HelpCircle className="size-5 text-primary" />
                    Troubleshooting & Frequently Asked Questions
                  </h3>
                  <p className="mt-1 text-sm text-muted-foreground">
                    Solutions to common questions and pipeline edge cases.
                  </p>
                </div>

                <div className="space-y-3 text-xs">
                  <div className="rounded-xl border border-border p-4 bg-surface space-y-1.5">
                    <div className="font-semibold text-foreground">Q: Why is my Graph Quality showing DEGRADED?</div>
                    <p className="text-muted-foreground leading-relaxed">
                      This happens when source files import external npm/pip packages or custom tsconfig/vite path aliases that aren't stored in the scanned folder. ChangeRadar continues to analyze your local files accurately using AST fallback node mapping.
                    </p>
                  </div>

                  <div className="rounded-xl border border-border p-4 bg-surface space-y-1.5">
                    <div className="font-semibold text-foreground">Q: How do I customize the risk threshold for CI/CD gates?</div>
                    <p className="text-muted-foreground leading-relaxed">
                      You can navigate to the <strong className="text-foreground">Risk Policies</strong> tab in the sidebar and configure custom weight sliders for test coverage, sensitive paths, and max allowable blast radius.
                    </p>
                    {onNavigateTab && (
                      <button
                        onClick={() => {
                          onClose();
                          onNavigateTab("Risk Policies");
                        }}
                        className="text-primary font-medium hover:underline text-[11px] mt-1 inline-flex items-center gap-1"
                      >
                        Go to Risk Policies <ExternalLink className="size-3" />
                      </button>
                    )}
                  </div>

                  <div className="rounded-xl border border-border p-4 bg-surface space-y-1.5">
                    <div className="font-semibold text-foreground">Q: Where is my data stored?</div>
                    <p className="text-muted-foreground leading-relaxed">
                      ChangeRadar uses local SQLite and file storage for maximum privacy and zero data leakage. Your source code ASTs remain completely under your control.
                    </p>
                  </div>
                </div>
              </div>
            )}
          </main>
        </div>
      </div>
    </div>
  );
}
