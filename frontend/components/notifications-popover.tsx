"use client";

import { useState, useEffect, useRef, useMemo } from "react";
import {
  Bell,
  CheckCircle2,
  AlertTriangle,
  ShieldAlert,
  FolderCode,
  Download,
  Sparkles,
  RefreshCcw,
  Check,
  Trash2,
  ExternalLink,
  Layers,
  X,
  ShieldCheck,
  Activity,
  Info
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export interface NotificationItem {
  id: string;
  type: "alert" | "scan" | "system" | "success";
  title: string;
  message: string;
  timestamp: string;
  read: boolean;
  actionLabel?: string;
  actionTab?: string;
  actionUrl?: string;
  severity?: "low" | "medium" | "high" | "critical" | "info";
}

interface NotificationsPopoverProps {
  activeRepoId?: string | null;
  latestAnalysis?: any;
  healthMetrics?: any;
  activeJobId?: string | null;
  onNavigateTab?: (tab: string) => void;
  onOpenScanModal?: () => void;
}

export function NotificationsPopover({
  activeRepoId,
  latestAnalysis,
  healthMetrics,
  activeJobId,
  onNavigateTab,
  onOpenScanModal,
}: NotificationsPopoverProps) {
  const [open, setOpen] = useState(false);
  const [activeFilter, setActiveFilter] = useState<"all" | "alert" | "scan" | "system">("all");
  const popoverRef = useRef<HTMLDivElement>(null);

  // Initial seed notifications built dynamically from system state
  const [notifications, setNotifications] = useState<NotificationItem[]>(() => {
    return [
      {
        id: "notif-welcome",
        type: "system",
        title: "ChangePilot Engine Online",
        message: "AST multi-language parser and deterministic risk engine are ready for code analysis.",
        timestamp: "Just now",
        read: false,
        severity: "info",
        actionLabel: "View Dashboard",
        actionTab: "Dashboard",
      },
      {
        id: "notif-sarif",
        type: "system",
        title: "SARIF v2.1.0 Exporter Active",
        message: "Static Analysis Results are ready for GitHub Code Scanning and GitLab CI pipelines.",
        timestamp: "10m ago",
        read: false,
        severity: "info",
        actionLabel: "Explore SARIF Guide",
        actionTab: "Dependencies",
      }
    ];
  });

  // Dynamically inject notifications when active analysis or jobs change
  useEffect(() => {
    if (latestAnalysis) {
      const riskScore = latestAnalysis.risk_score?.overall_score ?? latestAnalysis.risk_score ?? 0;
      const riskLevel = latestAnalysis.risk_score?.risk_level || (riskScore > 60 ? "high" : riskScore > 30 ? "medium" : "low");
      const blastRadius = latestAnalysis.blast_radius?.impacted_nodes_count || latestAnalysis.impacted_files_count || 0;
      const analysisId = latestAnalysis.id || "latest";

      setNotifications((prev) => {
        const existingIds = new Set(prev.map((n) => n.id));
        const newItems: NotificationItem[] = [];

        // Analysis completed notification
        const anlId = `anl-${analysisId}`;
        if (!existingIds.has(anlId)) {
          newItems.push({
            id: anlId,
            type: "scan",
            title: `Analysis Completed for ${activeRepoId || "Repository"}`,
            message: `Evaluated ${blastRadius} impacted files. Calculated overall risk score of ${Math.round(riskScore * (riskScore <= 1 ? 100 : 1))}/100 (${riskLevel.toUpperCase()}).`,
            timestamp: "Just now",
            read: false,
            severity: riskLevel === "critical" || riskLevel === "high" ? "high" : "low",
            actionLabel: "View Risk Analysis",
            actionTab: "Analyses",
          });
        }

        // High risk alert notification
        const alertId = `alert-${analysisId}`;
        if ((riskLevel === "high" || riskLevel === "critical" || riskScore > 0.6) && !existingIds.has(alertId)) {
          newItems.push({
            id: alertId,
            type: "alert",
            title: `High Blast Radius Detected`,
            message: `Changes propagate to ${blastRadius} downstream modules with test coverage gaps. Review blast radius before deployment.`,
            timestamp: "Just now",
            read: false,
            severity: "critical",
            actionLabel: "Inspect Blast Radius",
            actionTab: "Dependencies",
          });
        }

        // Graph health notification
        const graphQuality = latestAnalysis?.dependency_graph?.graph_health?.graph_quality_status;
        const healthId = `health-${analysisId}`;
        if (graphQuality && graphQuality !== "VERIFIED" && !existingIds.has(healthId)) {
          newItems.push({
            id: healthId,
            type: "alert",
            title: `Graph Resolution: ${graphQuality}`,
            message: `Some external module specifiers could not be resolved locally. Graph health is operating in ${graphQuality} mode.`,
            timestamp: "5m ago",
            read: false,
            severity: "medium",
            actionLabel: "Review Dependencies",
            actionTab: "Dependencies",
          });
        }

        return [...newItems, ...prev];
      });
    }
  }, [latestAnalysis, activeRepoId]);

  // Active Job notification
  useEffect(() => {
    if (activeJobId) {
      setNotifications((prev) => {
        const jobId = `job-${activeJobId}`;
        if (prev.some((n) => n.id === jobId)) return prev;
        return [
          {
            id: jobId,
            type: "scan",
            title: "Repository Scan Running",
            message: `Background job ${activeJobId.slice(0, 8)} is executing AST parsing and dependency mapping...`,
            timestamp: "In progress",
            read: false,
            severity: "info",
            actionLabel: "View Dashboard",
            actionTab: "Dashboard",
          },
          ...prev,
        ];
      });
    }
  }, [activeJobId]);

  // Close on outside click
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (popoverRef.current && !popoverRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    if (open) {
      document.addEventListener("mousedown", handleClickOutside);
    }
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [open]);

  const unreadCount = useMemo(() => {
    return notifications.filter((n) => !n.read).length;
  }, [notifications]);

  const filteredNotifications = useMemo(() => {
    if (activeFilter === "all") return notifications;
    return notifications.filter((n) => n.type === activeFilter);
  }, [notifications, activeFilter]);

  const markAllAsRead = () => {
    setNotifications((prev) => prev.map((n) => ({ ...n, read: true })));
  };

  const markAsRead = (id: string) => {
    setNotifications((prev) =>
      prev.map((n) => (n.id === id ? { ...n, read: true } : n))
    );
  };

  const deleteNotification = (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setNotifications((prev) => prev.filter((n) => n.id !== id));
  };

  const clearAll = () => {
    setNotifications([]);
  };

  const handleActionClick = (notif: NotificationItem) => {
    markAsRead(notif.id);
    setOpen(false);
    if (notif.actionTab && onNavigateTab) {
      onNavigateTab(notif.actionTab);
    }
  };

  return (
    <div className="relative" ref={popoverRef}>
      {/* Bell Button with Unread Badge */}
      <Button
        aria-label={`Notifications (${unreadCount} unread)`}
        size="icon"
        variant="ghost"
        onClick={() => setOpen((prev) => !prev)}
        className="relative hover:bg-muted/80 transition-colors"
      >
        <Bell className="size-4" />
        {unreadCount > 0 && (
          <span className="absolute -top-0.5 -right-0.5 flex size-4 items-center justify-center rounded-full bg-emerald-500 text-[10px] font-bold text-white shadow-xs animate-in zoom-in">
            {unreadCount > 9 ? "9+" : unreadCount}
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
          </span>
        )}
      </Button>

      {/* Notifications Popover Dropdown */}
      {open && (
        <div className="absolute right-0 mt-2 w-80 sm:w-96 rounded-xl border border-border bg-card/95 p-0 text-card-foreground shadow-2xl backdrop-blur-xl z-50 animate-in fade-in slide-in-from-top-2 duration-200">
          {/* Header */}
          <div className="flex items-center justify-between border-b border-border/80 p-3.5 px-4">
            <div className="flex items-center gap-2">
              <div className="flex size-7 items-center justify-center rounded-lg bg-primary/10 text-primary">
                <Bell className="size-4" />
              </div>
              <div>
                <div className="text-sm font-semibold flex items-center gap-1.5">
                  Notifications
                  {unreadCount > 0 && (
                    <Badge variant="success" className="text-[10px] px-1.5 py-0">
                      {unreadCount} new
                    </Badge>
                  )}
                </div>
                <div className="text-[11px] text-muted-foreground">ChangePilot Live Alerts</div>
              </div>
            </div>
            <div className="flex items-center gap-1">
              {unreadCount > 0 && (
                <button
                  onClick={markAllAsRead}
                  title="Mark all as read"
                  className="rounded-md p-1.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground transition-colors flex items-center gap-1"
                >
                  <Check className="size-3.5" />
                  <span className="hidden sm:inline text-[11px]">Read all</span>
                </button>
              )}
              {notifications.length > 0 && (
                <button
                  onClick={clearAll}
                  title="Clear all notifications"
                  className="rounded-md p-1.5 text-xs text-muted-foreground hover:bg-muted hover:text-red-500 transition-colors"
                >
                  <Trash2 className="size-3.5" />
                </button>
              )}
            </div>
          </div>

          {/* Filter Pills */}
          <div className="flex items-center gap-1 border-b border-border/60 bg-muted/30 px-3 py-1.5 text-xs">
            <button
              onClick={() => setActiveFilter("all")}
              className={`rounded-md px-2.5 py-1 font-medium transition-all ${
                activeFilter === "all"
                  ? "bg-background text-foreground shadow-xs"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              All ({notifications.length})
            </button>
            <button
              onClick={() => setActiveFilter("alert")}
              className={`rounded-md px-2.5 py-1 font-medium transition-all ${
                activeFilter === "alert"
                  ? "bg-background text-destructive font-semibold shadow-xs"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Alerts
            </button>
            <button
              onClick={() => setActiveFilter("scan")}
              className={`rounded-md px-2.5 py-1 font-medium transition-all ${
                activeFilter === "scan"
                  ? "bg-background text-primary font-semibold shadow-xs"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Scans
            </button>
            <button
              onClick={() => setActiveFilter("system")}
              className={`rounded-md px-2.5 py-1 font-medium transition-all ${
                activeFilter === "system"
                  ? "bg-background text-foreground shadow-xs"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              System
            </button>
          </div>

          {/* Notifications Scroll List */}
          <div className="max-h-[380px] overflow-y-auto divide-y divide-border/40 p-1">
            {filteredNotifications.length === 0 ? (
              <div className="flex flex-col items-center justify-center p-8 text-center text-muted-foreground">
                <div className="flex size-12 items-center justify-center rounded-full bg-muted/60 mb-2">
                  <CheckCircle2 className="size-6 text-emerald-500" />
                </div>
                <div className="text-xs font-medium text-foreground">All caught up!</div>
                <p className="text-[11px] text-muted-foreground mt-1 max-w-[200px]">
                  No unread alerts or background scan updates at this moment.
                </p>
                {onOpenScanModal && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      setOpen(false);
                      onOpenScanModal();
                    }}
                    className="mt-3 text-xs h-7"
                  >
                    <FolderCode className="size-3 mr-1.5" /> Start New Scan
                  </Button>
                )}
              </div>
            ) : (
              filteredNotifications.map((notif) => {
                const isAlert = notif.type === "alert" || notif.severity === "critical" || notif.severity === "high";
                const isSuccess = notif.type === "success" || notif.severity === "low";
                return (
                  <div
                    key={notif.id}
                    onClick={() => markAsRead(notif.id)}
                    className={`group relative flex items-start gap-3 p-3 rounded-lg text-left transition-colors cursor-pointer ${
                      notif.read ? "opacity-75 hover:opacity-100 hover:bg-muted/40" : "bg-primary/5 hover:bg-primary/10"
                    }`}
                  >
                    {/* Icon */}
                    <div className="mt-0.5 shrink-0">
                      {isAlert ? (
                        <div className="flex size-7 items-center justify-center rounded-full bg-red-500/10 text-red-500">
                          <ShieldAlert className="size-4" />
                        </div>
                      ) : notif.type === "scan" ? (
                        <div className="flex size-7 items-center justify-center rounded-full bg-emerald-500/10 text-emerald-500">
                          <Activity className="size-4" />
                        </div>
                      ) : (
                        <div className="flex size-7 items-center justify-center rounded-full bg-indigo-500/10 text-indigo-500">
                          <Sparkles className="size-4" />
                        </div>
                      )}
                    </div>

                    {/* Content */}
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between gap-1">
                        <div className={`text-xs font-semibold truncate ${!notif.read ? "text-foreground font-bold" : "text-foreground/90"}`}>
                          {notif.title}
                        </div>
                        <span className="text-[10px] text-muted-foreground shrink-0">{notif.timestamp}</span>
                      </div>
                      <p className="mt-0.5 text-[11px] text-muted-foreground line-clamp-2 leading-relaxed">
                        {notif.message}
                      </p>

                      {/* Action link */}
                      {notif.actionLabel && (
                        <div className="mt-2 flex items-center justify-between">
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              handleActionClick(notif);
                            }}
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-primary hover:underline"
                          >
                            <span>{notif.actionLabel}</span>
                            <ExternalLink className="size-3" />
                          </button>
                        </div>
                      )}
                    </div>

                    {/* Dismiss Button */}
                    <button
                      onClick={(e) => deleteNotification(notif.id, e)}
                      title="Dismiss"
                      className="opacity-0 group-hover:opacity-100 rounded p-1 text-muted-foreground hover:text-foreground transition-opacity"
                    >
                      <X className="size-3" />
                    </button>
                  </div>
                );
              })
            )}
          </div>

          {/* Footer */}
          <div className="flex items-center justify-between border-t border-border/80 bg-muted/40 p-2.5 px-4 text-[11px] text-muted-foreground rounded-b-xl">
            <div className="flex items-center gap-1.5">
              <span className="size-2 rounded-full bg-emerald-500 animate-pulse" />
              <span>Realtime Engine Active</span>
            </div>
            {onOpenScanModal && (
              <button
                onClick={() => {
                  setOpen(false);
                  onOpenScanModal();
                }}
                className="font-medium text-primary hover:underline"
              >
                Scan Directory
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
