"use client";

import { useMemo } from "react";
import { FlaskConical, FileCode, AlertTriangle, HelpCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { ChangeAnalysisResult, RepoHealthMetrics } from "@/types/api";
import { EnrichedAnalysisResult } from "@/lib/changeradar-api";

export interface RecommendedTestItem {
  id: string;
  testFile: string;
  testName: string;
  relatedComponent: string;
  reason: string;
  priority: "critical" | "high" | "medium" | "low";
  executionStatus: "NOT_EXECUTED" | "MODIFIED_IN_DIFF";
}

interface TestRecommendationsProps {
  analysis?: ChangeAnalysisResult | null;
  healthMetrics?: RepoHealthMetrics | null;
}

function priorityBadgeVariant(priority: RecommendedTestItem["priority"]) {
  if (priority === "critical") return "destructive";
  if (priority === "high" || priority === "medium") return "warning";
  return "secondary";
}

export function TestRecommendations({ analysis, healthMetrics }: TestRecommendationsProps) {
  const recommendations = useMemo<RecommendedTestItem[]>(() => {
    if (!analysis) return [];

    const enriched = analysis as EnrichedAnalysisResult;
    const rawTests = enriched.raw_report?.recommended_tests;
    if (rawTests && rawTests.length > 0) {
      return rawTests.map((t, idx) => ({
        id: `backend-test-${idx}`,
        testFile: t.file_path || "Unknown test file",
        testName: t.test_name,
        relatedComponent: t.associated_source_symbol || t.call_chain?.[0] || t.file_path || "Changed component",
        reason: t.explanation || `${t.relationship || "Dependency"} (${t.confidence || "confirmed"})`,
        priority: (t.risk_level as RecommendedTestItem["priority"]) || "medium",
        executionStatus: t.executed ? "MODIFIED_IN_DIFF" : "NOT_EXECUTED",
      }));
    }

    const items: RecommendedTestItem[] = [];
    const seen = new Set<string>();
    const changedSet = new Set(analysis.changed_files || []);
    const nodes = analysis.dependency_graph?.nodes || [];
    const edges = analysis.dependency_graph?.edges || [];

    // 1. Test nodes in the dependency graph connected via TEST_REFERENCE or referencing changed files
    const nodeById = new Map(nodes.map((n) => [n.id, n]));
    edges.forEach((edge, idx) => {
      const isTestRef = edge.edge_type === "TEST_REFERENCE" || edge.relationship === "TEST_REFERENCE";
      const src = nodeById.get(edge.source);
      const tgt = nodeById.get(edge.target);
      const srcPath = src?.path || src?.label || edge.source;
      const tgtPath = tgt?.path || tgt?.label || edge.target;

      const srcIsTest = srcPath.toLowerCase().includes("test") || srcPath.toLowerCase().includes("spec");
      const tgtChanged = changedSet.has(tgtPath) || analysis.changed_files.some((f) => tgtPath.endsWith(f) || f.endsWith(tgtPath));

      if ((isTestRef || srcIsTest) && tgtChanged) {
        const key = `${srcPath}->${tgtPath}`;
        if (!seen.has(key)) {
          seen.add(key);
          items.push({
            id: `edge-${idx}`,
            testFile: srcPath,
            testName: src?.label || srcPath.split("/").pop() || srcPath,
            relatedComponent: tgtPath,
            reason: `AST dependency (${edge.edge_type || edge.relationship || "TEST_REFERENCE"}) to modified component`,
            priority: analysis.risk.level === "critical" || analysis.risk.level === "high" ? "high" : "medium",
            executionStatus: changedSet.has(srcPath) ? "MODIFIED_IN_DIFF" : "NOT_EXECUTED",
          });
        }
      }
    });

    // 2. Test files directly modified in this change set
    (analysis.changed_files || []).forEach((file, idx) => {
      const lower = file.toLowerCase();
      if (lower.includes("test") || lower.includes("spec")) {
        if (!seen.has(file)) {
          seen.add(file);
          items.push({
            id: `changed-test-${idx}`,
            testFile: file,
            testName: file.split("/").pop() || file,
            relatedComponent: file,
            reason: "Test specification was modified in the analyzed diff",
            priority: "high",
            executionStatus: "MODIFIED_IN_DIFF",
          });
        }
      }
    });

    // 3. Risk breakdown rules that specify verification recommendations for affected files
    (analysis.risk.risk_breakdown || []).forEach((rule, idx) => {
      if (!rule.recommendation) return;
      const target = rule.affected_files?.[0] || analysis.impacted_modules?.[0] || "Changed component";
      const key = `rule-${rule.rule}-${target}`;
      if (!seen.has(key)) {
        seen.add(key);
        const priority: RecommendedTestItem["priority"] =
          rule.points >= 20 ? "critical" : rule.points >= 12 ? "high" : rule.points >= 6 ? "medium" : "low";
        items.push({
          id: `rule-${idx}`,
          testFile: target.toLowerCase().includes("test") ? target : `Spec for ${target.split("/").pop() || target}`,
          testName: `${rule.name || rule.rule} Verification`,
          relatedComponent: target,
          reason: rule.recommendation,
          priority,
          executionStatus: "NOT_EXECUTED",
        });
      }
    });

    // 4. Test coverage gaps affecting changed files
    const gaps = healthMetrics?.potential_test_gaps || healthMetrics?.test_coverage_gaps || [];
    gaps.forEach((gap, idx) => {
      const matchesChanged = analysis.changed_files.some((f) => f === gap || f.endsWith(gap) || gap.endsWith(f));
      if (matchesChanged && !seen.has(`gap-${gap}`)) {
        seen.add(`gap-${gap}`);
        items.push({
          id: `gap-${idx}`,
          testFile: `Missing spec for ${gap.split("/").pop() || gap}`,
          testName: "Add regression test coverage",
          relatedComponent: gap,
          reason: "Changed file has no detected unit test specification in AST graph",
          priority: "high",
          executionStatus: "NOT_EXECUTED",
        });
      }
    });

    const rank: Record<RecommendedTestItem["priority"], number> = { critical: 0, high: 1, medium: 2, low: 3 };
    return items.sort((a, b) => rank[a.priority] - rank[b.priority]);
  }, [analysis, healthMetrics]);

  if (!analysis) {
    return (
      <div className="rounded-md border border-dashed border-border p-4 text-center text-xs text-muted-foreground">
        Select or run an analysis to view prioritized test recommendations.
      </div>
    );
  }

  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
          <FlaskConical className="size-3.5 text-primary" />
          <span>Test Recommendations ({recommendations.length})</span>
        </div>
        <span
          className="text-[10px] font-mono text-muted-foreground inline-flex items-center gap-1 cursor-help"
          data-tooltip="Static impact analysis only — tests are never marked passed without execution"
        >
          Static Analysis <HelpCircle className="size-3 opacity-60" />
        </span>
      </div>

      {recommendations.length === 0 ? (
        <div className="rounded-md border border-border/70 bg-background/60 p-3 text-xs text-muted-foreground flex items-start gap-2">
          <AlertTriangle className="size-3.5 text-warning shrink-0 mt-0.5" />
          <span>
            No specific test targets were linked to this diff in the AST graph. Verify impacted modules manually before merge.
          </span>
        </div>
      ) : (
        <div className="space-y-2">
          {recommendations.map((item) => (
            <div
              key={item.id}
              className="rounded-md border border-border/80 bg-background/70 p-2.5 space-y-1.5 hover:border-primary/40 transition-colors"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-foreground truncate" title={item.testName}>
                    {item.testName}
                  </div>
                  <div className="flex items-center gap-1.5 text-[11px] font-mono text-muted-foreground truncate" title={item.testFile}>
                    <FileCode className="size-3 text-primary shrink-0" />
                    <span className="truncate">{item.testFile}</span>
                  </div>
                </div>
                <Badge variant={priorityBadgeVariant(item.priority)} className="uppercase text-[10px] shrink-0">
                  {item.priority}
                </Badge>
              </div>

              <p className="text-[11px] text-muted-foreground leading-snug">
                {item.reason}
              </p>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-border/40 text-[10px] font-mono">
                <span className="text-muted-foreground truncate max-w-[180px]" title={item.relatedComponent}>
                  Target: <span className="text-foreground">{item.relatedComponent.split("/").pop()}</span>
                </span>
                <Badge variant="outline" className="text-[9px] font-mono">
                  {item.executionStatus === "MODIFIED_IN_DIFF" ? "MODIFIED IN DIFF" : "NOT EXECUTED"}
                </Badge>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
