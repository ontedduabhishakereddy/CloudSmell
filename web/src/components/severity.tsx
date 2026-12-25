import { CircleAlert, CircleCheck, TriangleAlert } from "lucide-react";
import type { Severity } from "@/lib/api";
import { Badge } from "./ui/badge";

export function SeverityBadge({ severity }: { severity: Severity | null }) {
  if (severity === "error")
    return (
      <Badge tone="danger">
        <CircleAlert /> Error
      </Badge>
    );
  if (severity === "warning")
    return (
      <Badge tone="warning">
        <TriangleAlert /> Warning
      </Badge>
    );
  return <Badge tone="outline">—</Badge>;
}

export function SeverityIcon({ severity, className }: { severity: Severity | "ok"; className?: string }) {
  if (severity === "error") return <CircleAlert className={className ?? "size-4 text-danger"} />;
  if (severity === "warning") return <TriangleAlert className={className ?? "size-4 text-warning"} />;
  return <CircleCheck className={className ?? "size-4 text-success"} />;
}
