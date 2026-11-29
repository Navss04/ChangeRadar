import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-medium border font-mono tracking-tight transition-colors select-none",
  {
    variants: {
      variant: {
        default:     "bg-primary/10 text-primary border-primary/25 shadow-sm",
        secondary:   "bg-muted/70 text-muted-foreground border-border/80",
        success:     "bg-success/10 text-success border-success/25",
        warning:     "bg-warning/10 text-warning border-warning/25",
        destructive: "bg-destructive/10 text-destructive border-destructive/25",
        outline:     "border-border bg-surface/50 text-muted-foreground"
      }
    },
    defaultVariants: {
      variant: "default"
    }
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant, className }))} {...props} />;
}
