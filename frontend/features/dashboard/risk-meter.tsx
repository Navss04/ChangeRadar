"use client";

import { HelpCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { RiskResult, RiskBreakdownItem } from "@/types/api";

export function levelVariant(level: string): "destructive" | "warning" | "success" | "secondary" {
  if (level === "critical") return "destructive";
  if (level === "high" || level === "medium") return "warning";
  if (level === "low") return "success";
  return "secondary";
}

export function getLevelMeta(score: number, explicitLevel?: string) {
  const pct = Math.min(100, Math.max(0, score > 1 ? score : score * 100));
  const level = explicitLevel || (pct < 25 ? "low" : pct < 50 ? "medium" : pct < 75 ? "high" : "critical");
  const color =
    level === "critical"
      ? "hsl(354 80% 56%)"
      : level === "high"
      ? "#f97316"
      : level === "medium"
      ? "hsl(38 95% 54%)"
      : "hsl(142 72% 45%)";
  return { pct, displayVal: Math.round(pct), level, color };
}

interface RiskMeterProps {
  risk?: RiskResult | null;
  compact?: boolean;
  onSelectRule?: (item: RiskBreakdownItem) => void;
}

/**
 * Horizontal risk meter with severity classification, calibration/completeness indicators,
 * and a visual breakdown of risk contributors. Replaces the circular donut visualization.
 */
export function RiskMeter({ risk, compact = false, onSelectRule }: RiskMeterProps) {
  if (!risk) {
    return (
      <div className="space-y-2.5">
        <div className="flex items-center justify-between">
          <span className="text-2xl font-bold tabular-nums text-muted-foreground">--<span className="text-sm font-normal">/100</span></span>
          <Badge variant="outline">UNSCANNED</Badge>
        </div>
        <div className="h-2 w-full rounded-full bg-muted" />
        <div className="flex justify-between text-[10px] font-mono text-muted-foreground">
          <span>LOW</span><span>MED</span><span>HIGH</span><span>CRIT</span>
        </div>
      </div>
    );
  }

  const { pct, displayVal, level, color } = getLevelMeta(risk.score, risk.level);
  const completeness = risk.evidence_completeness ?? risk.confidence;
  const breakdown = risk.risk_breakdown || [];
  const maxPoints = Math.max(1, ...breakdown.map((b) => b.points || 0));

  return (
    <div className="space-y-3">
      {/* Score + Severity */}
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-baseline gap-1.5">
          <span className="text-3xl font-bold tabular-nums tracking-tight" style={{ color }}>
            {displayVal}
          </span>
          <span className="text-xs font-mono text-muted-foreground">/ 100</span>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant={levelVariant(level)} className="uppercase font-mono tracking-wider">
            {level} RISK
          </Badge>
        </div>
      </div>

      {/* Horizontal Meter Track */}
      <div className="space-y-1.5">
        <div className="risk-meter-track">
          <div
            className="risk-meter-thumb"
            style={{ left: `${pct}%`, color }}
          />
        </div>
        <div className="flex justify-between text-[10px] font-mono text-muted-foreground">
          <span>0 · LOW</span>
          <span>25 · MED</span>
          <span>50 · HIGH</span>
          <span>75 · CRIT</span>
        </div>
      </div>

      {/* Explanation & Calibration */}
      {!compact && (
        <div className="space-y-2 pt-1">
          {risk.score_description && (
            <p className="text-xs text-muted-foreground leading-relaxed">
              {risk.score_description}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] font-mono text-muted-foreground">
            <span
              className="inline-flex items-center gap-1 cursor-help"
              data-tooltip="Fraction of AST/diff signals successfully collected"
            >
              Evidence: <strong className="text-foreground">{completeness !== undefined ? `${Math.round(completeness * 100)}%` : "--"}</strong>
              <HelpCircle className="size-3 opacity-60" />
            </span>
            <span
              className="inline-flex items-center gap-1 cursor-help"
              data-tooltip="Deterministic rule engine vs calibrated historical baseline"
            >
              Mode: <strong className={risk.is_calibrated ? "text-success" : "text-warning"}>
                {risk.is_calibrated ? "Calibrated" : "Deterministic"}
              </strong>
            </span>
          </div>
        </div>
      )}

      {/* Risk Contributors Breakdown */}
      {!compact && breakdown.length > 0 && (
        <div className="space-y-2 pt-2 border-t border-border/70">
          <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
            <span>Risk Contributors ({breakdown.length})</span>
            <span className="font-mono font-normal">Pts</span>
          </div>
          <div className="space-y-2">
            {breakdown.slice(0, 6).map((item, idx) => {
              const widthPct = Math.min(100, Math.round(((item.points || 0) / maxPoints) * 100));
              return (
                <button
                  key={`${item.rule}-${idx}`}
                  type="button"
                  onClick={() => onSelectRule?.(item)}
                  className="w-full text-left group rounded-md p-1.5 -mx-1.5 hover:bg-muted/50 transition-colors"
                >
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="font-medium text-foreground group-hover:text-primary truncate">
                      {item.name || item.rule}
                    </span>
                    <span className="font-mono text-[11px] font-semibold text-warning shrink-0">
                      +{item.points}
                    </span>
                  </div>
                  <div className="mt-1 flex items-center gap-2">
                    <div className="h-1.5 flex-1 rounded-full bg-muted overflow-hidden">
                      <div
                        className="h-full rounded-full bg-primary/80 transition-all duration-300"
                        style={{ width: `${widthPct}%` }}
                      />
                    </div>
                    <span className="text-[10px] font-mono uppercase text-muted-foreground shrink-0">
                      {item.category}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
