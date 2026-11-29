"use client";

import { useState, useEffect } from "react";
import {
  GitCommit,
  GitBranch,
  Play,
  Github,
  ShieldAlert,
  Loader2,
  CheckCircle2,
  FolderGit2,
  X,
  RefreshCcw,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  BackendRepository,
  EnrichedAnalysisResult,
  fetchRepositories,
  registerRepository,
  runDirectAnalysis,
  triggerRepositoryIndex,
} from "@/lib/changeradar-api";
import { Repository } from "@/types/api";

interface RepoAnalyzerModalProps {
  isOpen: boolean;
  onClose: () => void;
  onJobStarted: (jobId: string, repoId: string) => void;
  repositories?: Array<Repository & Partial<BackendRepository>>;
  activeRepoId?: string | null;
  onAnalysisComplete?: (result: EnrichedAnalysisResult, repoId: string) => void;
  onRepoRegistered?: (repoId: string) => void;
}

export function RepoAnalyzerModal({
  isOpen,
  onClose,
  repositories: propRepos = [],
  activeRepoId,
  onAnalysisComplete,
  onRepoRegistered,
}: RepoAnalyzerModalProps) {
  const [mode, setMode] = useState<"indexed" | "connect">("indexed");

  // Indexed repo analysis state
  const [repos, setRepos] = useState<Array<Repository & Partial<BackendRepository>>>(propRepos);
  const [selectedRepoId, setSelectedRepoId] = useState<string>(activeRepoId || "");
  const [baseCommit, setBaseCommit] = useState<string>("HEAD~1");
  const [headCommit, setHeadCommit] = useState<string>("HEAD");

  // Connect & index new GitHub repo state
  const [repoUrl, setRepoUrl] = useState<string>("");
  const [repoBranch, setRepoBranch] = useState<string>("main");
  const [repoName, setRepoName] = useState<string>("");

  const [submitting, setSubmitting] = useState(false);
  const [indexingRepoId, setIndexingRepoId] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setRepos(propRepos);
    if (propRepos.length === 0) {
      setMode("connect");
    }
  }, [propRepos]);

  useEffect(() => {
    if (activeRepoId) {
      setSelectedRepoId(activeRepoId);
    } else if (repos.length > 0 && !selectedRepoId) {
      setSelectedRepoId(repos[0].id);
    }
  }, [activeRepoId, repos, selectedRepoId]);

  useEffect(() => {
    if (!isOpen) {
      setError(null);
      setStatusMsg(null);
      return;
    }
    // Refresh repository list when modal opens
    fetchRepositories()
      .then((list) => {
        setRepos(list);
        if (list.length > 0 && !selectedRepoId) {
          setSelectedRepoId(list[0].id);
        }
      })
      .catch(() => {
        // Keep existing list if refresh fails
      });
  }, [isOpen]);

  if (!isOpen) return null;

  const selectedRepo = repos.find((r) => r.id === selectedRepoId);

  const handleRunAnalysis = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedRepoId) {
      setError("Please select an indexed repository.");
      return;
    }
    if (!baseCommit.trim() || !headCommit.trim()) {
      setError("Both base commit and target commit references are required.");
      return;
    }

    setSubmitting(true);
    setError(null);
    setStatusMsg("Executing AST diff & impact graph analysis...");

    try {
      const result = await runDirectAnalysis({
        repoId: selectedRepoId,
        baseCommit: baseCommit.trim(),
        headCommit: headCommit.trim(),
      });
      onAnalysisComplete?.(result, selectedRepoId);
      onClose();
    } catch (err: any) {
      setError(err?.message || "Analysis failed. Verify the repository is indexed and commit refs exist.");
      setStatusMsg(null);
    } finally {
      setSubmitting(false);
    }
  };

  const handleConnectAndIndex = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!repoUrl.trim()) {
      setError("Please enter a valid GitHub HTTPS repository URL.");
      return;
    }

    setSubmitting(true);
    setError(null);
    setStatusMsg("Registering repository...");

    try {
      const created = await registerRepository({
        url: repoUrl.trim(),
        branch: repoBranch.trim() || "main",
        name: repoName.trim() || undefined,
      });

      setStatusMsg("Triggering AST repository indexing...");
      await triggerRepositoryIndex(created.id);
      setIndexingRepoId(created.id);
      setSelectedRepoId(created.id);

      const updated = await fetchRepositories();
      setRepos(updated);
      onRepoRegistered?.(created.id);

      setStatusMsg(`Repository "${created.name}" registered and indexing started. Switch to "Analyze Indexed Repo" once indexed, or run analysis now.`);
      setMode("indexed");
    } catch (err: any) {
      setError(err?.message || "Failed to register or index repository.");
      setStatusMsg(null);
    } finally {
      setSubmitting(false);
    }
  };

  const handleReindexSelected = async () => {
    if (!selectedRepoId) return;
    setIndexingRepoId(selectedRepoId);
    setError(null);
    setStatusMsg("Re-indexing repository AST...");
    try {
      await triggerRepositoryIndex(selectedRepoId);
      setStatusMsg("Background indexing triggered. Refresh in a few seconds for updated counts.");
    } catch (err: any) {
      setError(err?.message || "Failed to trigger indexing.");
    } finally {
      setIndexingRepoId(null);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl rounded-xl border border-border bg-surface shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-border px-5 py-4 bg-surface-elevated/60">
          <div className="flex items-center gap-2.5">
            <div className="grid size-8 place-items-center rounded-lg bg-primary/15 text-primary border border-primary/30">
              <FolderGit2 className="size-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-foreground">ChangeRadar Impact Analysis</h2>
              <p className="text-[11px] text-muted-foreground">
                Select an indexed repository or connect a new GitHub repository.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
            aria-label="Close modal"
          >
            <X className="size-4" />
          </button>
        </div>

        {/* Mode Tabs */}
        <div className="grid grid-cols-2 border-b border-border bg-background/40 text-xs font-medium">
          <button
            type="button"
            onClick={() => { setMode("indexed"); setError(null); }}
            className={`py-2.5 px-4 flex items-center justify-center gap-2 border-b-2 transition-colors ${
              mode === "indexed"
                ? "border-primary text-primary bg-primary/5"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            <GitCommit className="size-3.5" />
            Analyze Indexed Repo ({repos.length})
          </button>
          <button
            type="button"
            onClick={() => { setMode("connect"); setError(null); }}
            className={`py-2.5 px-4 flex items-center justify-center gap-2 border-b-2 transition-colors ${
              mode === "connect"
                ? "border-primary text-primary bg-primary/5"
                : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            <Github className="size-3.5" />
            Connect GitHub Repo
          </button>
        </div>

        <div className="p-5 space-y-4">
          {error && (
            <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive flex items-start gap-2">
              <ShieldAlert className="size-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {statusMsg && !error && (
            <div className="rounded-lg border border-primary/30 bg-primary/10 p-3 text-xs text-primary flex items-start gap-2">
              <CheckCircle2 className="size-4 shrink-0 mt-0.5" />
              <span>{statusMsg}</span>
            </div>
          )}

          {mode === "indexed" ? (
            <form onSubmit={handleRunAnalysis} className="space-y-4">
              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-xs font-medium text-muted-foreground">Repository</label>
                  {selectedRepoId && (
                    <button
                      type="button"
                      onClick={handleReindexSelected}
                      disabled={indexingRepoId === selectedRepoId}
                      className="text-[11px] text-primary hover:underline flex items-center gap-1"
                    >
                      <RefreshCcw className={`size-3 ${indexingRepoId === selectedRepoId ? "animate-spin" : ""}`} />
                      Re-index AST
                    </button>
                  )}
                </div>
                <select
                  value={selectedRepoId}
                  onChange={(e) => setSelectedRepoId(e.target.value)}
                  className="flex h-9 w-full rounded-md border border-border bg-background px-3 text-xs outline-none focus:border-primary"
                >
                  {repos.length === 0 ? (
                    <option value="">No indexed repositories — connect one first</option>
                  ) : (
                    repos.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.owner ? `${r.owner}/${r.name}` : r.name} ({r.branch || r.default_branch}) — {r.status || "ready"}
                      </option>
                    ))
                  )}
                </select>
                {selectedRepo && (
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] font-mono text-muted-foreground">
                    <Badge variant={selectedRepo.status === "indexed" ? "success" : "warning"} className="text-[10px]">
                      {selectedRepo.status || "pending"}
                    </Badge>
                    <span>Files: <strong className="text-foreground">{selectedRepo.files_count ?? 0}</strong></span>
                    <span>Functions: <strong className="text-foreground">{selectedRepo.functions_count ?? 0}</strong></span>
                    <span>Deps: <strong className="text-foreground">{selectedRepo.dependencies_count ?? 0}</strong></span>
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-medium text-muted-foreground flex items-center gap-1.5">
                    <GitCommit className="size-3.5 text-primary" />
                    Base Commit / Ref
                  </label>
                  <input
                    type="text"
                    value={baseCommit}
                    onChange={(e) => setBaseCommit(e.target.value)}
                    placeholder="HEAD~1 or commit SHA"
                    className="mt-1 flex h-9 w-full rounded-md border border-border bg-background px-3 text-xs font-mono outline-none focus:border-primary"
                    required
                  />
                </div>

                <div>
                  <label className="text-xs font-medium text-muted-foreground flex items-center gap-1.5">
                    <GitBranch className="size-3.5 text-primary" />
                    Target Commit / Ref
                  </label>
                  <input
                    type="text"
                    value={headCommit}
                    onChange={(e) => setHeadCommit(e.target.value)}
                    placeholder="HEAD or branch/SHA"
                    className="mt-1 flex h-9 w-full rounded-md border border-border bg-background px-3 text-xs font-mono outline-none focus:border-primary"
                    required
                  />
                </div>
              </div>

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-border">
                <Button type="button" variant="outline" size="sm" onClick={onClose}>
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={submitting || !selectedRepoId}>
                  {submitting ? (
                    <>
                      <Loader2 className="size-3.5 mr-1.5 animate-spin" />
                      Analyzing...
                    </>
                  ) : (
                    <>
                      <Play className="size-3.5 mr-1.5" />
                      Run Impact Analysis
                    </>
                  )}
                </Button>
              </div>
            </form>
          ) : (
            <form onSubmit={handleConnectAndIndex} className="space-y-4">
              <div>
                <label className="text-xs font-medium text-muted-foreground">GitHub Repository HTTPS URL</label>
                <input
                  type="url"
                  value={repoUrl}
                  onChange={(e) => setRepoUrl(e.target.value)}
                  placeholder="https://github.com/owner/repository"
                  className="mt-1 flex h-9 w-full rounded-md border border-border bg-background px-3 text-xs font-mono outline-none focus:border-primary"
                  required
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-medium text-muted-foreground">Branch</label>
                  <input
                    type="text"
                    value={repoBranch}
                    onChange={(e) => setRepoBranch(e.target.value)}
                    placeholder="main"
                    className="mt-1 flex h-9 w-full rounded-md border border-border bg-background px-3 text-xs font-mono outline-none focus:border-primary"
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-muted-foreground">Custom Name (optional)</label>
                  <input
                    type="text"
                    value={repoName}
                    onChange={(e) => setRepoName(e.target.value)}
                    placeholder="Derived from URL"
                    className="mt-1 flex h-9 w-full rounded-md border border-border bg-background px-3 text-xs outline-none focus:border-primary"
                  />
                </div>
              </div>

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-border">
                <Button type="button" variant="outline" size="sm" onClick={onClose}>
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={submitting}>
                  {submitting ? (
                    <>
                      <Loader2 className="size-3.5 mr-1.5 animate-spin" />
                      Connecting...
                    </>
                  ) : (
                    <>
                      <Github className="size-3.5 mr-1.5" />
                      Register & Index
                    </>
                  )}
                </Button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
