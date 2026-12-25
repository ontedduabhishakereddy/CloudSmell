/** The website's one workflow (Scan → Fix → Pull request) and its confirmation dialog. */
import { Check, TriangleAlert } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { Spinner } from "@/components/states";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const STAGES = ["Scan", "Fix", "Pull request"] as const;

/** Where the user is in Scan → Fix → Pull request. */
export function WorkflowSteps({ current, done = [] }: { current: 0 | 1 | 2; done?: number[] }) {
  return (
    <ol className="flex flex-wrap items-center gap-2 text-[13px]" aria-label="Workflow">
      {STAGES.map((s, i) => {
        const isDone = done.includes(i) || i < current;
        const isCurrent = i === current;
        return (
          <li key={s} className="flex items-center gap-2">
            <span
              className={cn(
                "flex items-center gap-1.5 rounded-full border px-3 py-1 font-medium",
                isCurrent ? "border-primary bg-primary text-primary-foreground" : isDone ? "border-success-border bg-success-soft text-success" : "border-border text-muted-foreground",
              )}
            >
              {isDone && !isCurrent ? <Check className="size-3.5" /> : <span className="font-mono text-xs">{i + 1}</span>}
              {s}
            </span>
            {i < STAGES.length - 1 && <span className="h-px w-6 bg-border" />}
          </li>
        );
      })}
    </ol>
  );
}

/** A modal asking the user to confirm an action. */
export function ConfirmDialog({
  open,
  title,
  children,
  confirm,
  onConfirm,
  onCancel,
  pending,
  error,
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  confirm: string;
  onConfirm: () => void;
  onCancel: () => void;
  pending?: boolean;
  error?: string | null;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !pending && onCancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, pending, onCancel]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-labelledby="confirm-title">
      <div className="w-full max-w-md space-y-4 rounded-xl border border-border bg-card p-5 shadow-xl">
        <h2 id="confirm-title" className="flex items-center gap-2 text-[15px] font-semibold">
          <TriangleAlert className="size-5 text-warning" /> {title}
        </h2>
        <div className="space-y-2 text-[13px] text-muted-foreground">{children}</div>
        {error && <p className="text-xs text-danger">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" size="sm" onClick={onCancel} disabled={pending}>
            Cancel
          </Button>
          <Button size="sm" onClick={onConfirm} disabled={pending} autoFocus>
            {pending && <Spinner />} {confirm}
          </Button>
        </div>
      </div>
    </div>
  );
}

export function FixSelectionDialog({ purpose, value, onChange, available, ...dialog }: {
  purpose: "fix" | "pr";
  value: import("@/lib/api").FixSelection;
  onChange: (value: import("@/lib/api").FixSelection) => void;
  available: { code: boolean; guardrails: boolean };
} & Pick<Parameters<typeof ConfirmDialog>[0], "pending" | "error" | "onCancel" | "onConfirm">) {
  const options = purpose === "fix" ? (["guardrails", "code", "both"] as const) : (["code", "guardrails", "both"] as const);
  const labels = {
    code: purpose === "fix" ? "Cloud Smell only" : "Cloud Smell",
    guardrails: purpose === "fix" ? "GitHub Actions only" : "GitHub Actions",
    both: "Both",
  };
  return (
    <ConfirmDialog open title={purpose === "fix" ? "What would you like to fix?" : "What would you like to include in your PR?"}
      confirm={purpose === "fix" ? "Start fixing" : "Continue"} {...dialog}>
      {options.map((kind) => (
        <label key={kind} className="flex items-center gap-2">
          <input type="radio" name="fix-selection" checked={value === kind} onChange={() => onChange(kind)}
            disabled={dialog.pending || !(kind === "both" ? available.code && available.guardrails : available[kind])} />
          {labels[kind]}
        </label>
      ))}
      {purpose === "fix" && value !== "guardrails" && <p>The AI model will receive the selected Cloud Smell files for fixing.</p>}
    </ConfirmDialog>
  );
}
