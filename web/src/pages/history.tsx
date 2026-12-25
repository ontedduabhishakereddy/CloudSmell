/** Every scan, its fixes and its pull request, to open again. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, CircleCheck, ExternalLink, FolderOpen, GitPullRequestArrow, History, ScanSearch, Trash2, Wrench } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { AuditTrail } from "@/components/audit-trail";
import { ConfirmDialog } from "@/components/flow";
import { PageHeader } from "@/components/page-header";
import { ErrorBlock, LoadingBlock, Spinner } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { historyApi, type HistoryEntry, type HistoryFix } from "@/lib/api";
import { useScan } from "@/lib/scan-store";
import { usePersistentJobId } from "@/lib/use-job";
import { plural } from "@/lib/utils";

export default function HistoryPage() {
  const list = useQuery({ queryKey: ["history"], queryFn: historyApi.list });
  return (
    <div className="space-y-6">
      <PageHeader title="History" description="Every scan, the fixes made from it and the pull request raised. Open one to look at it again." />
      {list.isPending ? (
        <LoadingBlock label="Loading history…" />
      ) : list.error ? (
        <ErrorBlock error={list.error} />
      ) : list.data.entries.length === 0 ? (
        <Card className="flex flex-col items-center gap-3 px-6 py-14 text-center">
          <History className="size-6 text-muted-foreground" />
          <p className="text-[13px] text-muted-foreground">No scans yet. Every scan you run is kept here.</p>
          <Link to="/scan" className={buttonVariants({ size: "sm" })}><ScanSearch /> Go to Scan</Link>
        </Card>
      ) : (
        <div className="space-y-3">
          {list.data.entries.map((e) => <Entry key={e.id} entry={e} />)}
        </div>
      )}
    </div>
  );
}

function Entry({ entry }: { entry: HistoryEntry }) {
  const { save, session } = useScan();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [, setFixJob] = usePersistentJobId("autofix");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const open = useMutation({
    mutationFn: (_job: string | undefined) => historyApi.get(entry.id),
    onSuccess: (e, job) => {
      const code = e.fixes.filter((f) => f.kind === "code").at(-1);
      if (session?.historyId !== e.id) save({ label: e.label, files: e.files, result: e.result, historyId: e.id, fixJobId: code?.job_id });
      if (job) setFixJob(job);
      navigate(job ? `/fix?job=${job}` : "/scan");
    },
  });
  const remove = useMutation({
    mutationFn: () => historyApi.remove(entry.id),
    onSuccess: () => {
      setConfirmDelete(false);
      qc.invalidateQueries({ queryKey: ["history"] });
    },
  });
  const openFix = (f: HistoryFix) => {
    open.mutate(f.job_id);
  };
  const s = entry.summary;
  return (
    <Card className="space-y-3 px-5 py-4">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate font-mono text-[13px] font-semibold">{entry.label}</p>
          <p className="text-xs text-muted-foreground">{new Date(entry.at).toLocaleString()}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" onClick={() => open.mutate(undefined)} disabled={open.isPending}>
            {open.isPending ? <Spinner /> : <FolderOpen />} Open scan
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(true)} aria-label="Delete">
            <Trash2 />
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap gap-1.5 text-xs">
        {s && (
          <>
            <Badge tone={s.errors ? "danger" : "outline"}>{plural(s.errors, "error")}</Badge>
            <Badge tone={s.warnings ? "warning" : "outline"}>{plural(s.warnings, "warning")}</Badge>
            <Badge tone="outline">{plural(s.files_scanned, "file")} scanned</Badge>
          </>
        )}
        {entry.guardrails?.issues != null && <Badge tone={entry.guardrails.issues ? "warning" : "success"}>{plural(entry.guardrails.issues, "workflow issue")}</Badge>}
      </div>

      {entry.fixes.length > 0 && (
        <ul className="space-y-1.5 border-t border-border pt-3">
          {entry.fixes.map((f) => (
            <li key={f.job_id} className="flex flex-wrap items-center gap-2 text-[13px]">
              {f.kind === "code" ? <Bot className="size-4 text-primary" /> : <Wrench className="size-4 text-primary" />}
              <span className="font-medium">{f.kind === "code" ? "AI fix" : "Workflow fix"}</span>
              <span className="text-xs text-muted-foreground">{new Date(f.at).toLocaleString()}</span>
              {f.summary ? (
                <span className="text-xs text-muted-foreground">
                  · {f.summary.fixed} ÷ {f.summary.total} fixed in {plural(f.summary.files_changed, "file")}
                </span>
              ) : (
                <span className="text-xs text-muted-foreground">· {f.done === false ? "not finished or no longer available" : ""}</span>
              )}
              <Button size="sm" variant="ghost" className="h-7 sm:ml-auto" onClick={() => openFix(f)}>
                Open results
              </Button>
              <div className="basis-full pl-6">
                <AuditTrail fixJob={f.job_id} bare />
              </div>
            </li>
          ))}
        </ul>
      )}

      {entry.pr && (
        <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3 text-[13px]">
          <CircleCheck className="size-4 text-success" />
          <GitPullRequestArrow className="size-4 text-muted-foreground" />
          <span className="font-medium">{entry.pr.title ?? "Pull request"}</span>
          {entry.pr.branch && <span className="font-mono text-xs text-muted-foreground">{entry.pr.branch}</span>}
          {entry.pr.url && (
            <a href={entry.pr.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline sm:ml-auto">
              Open on GitHub <ExternalLink className="size-3" />
            </a>
          )}
        </div>
      )}

      {open.error && <p className="text-xs text-danger">{open.error.message}</p>}
      <ConfirmDialog
        open={confirmDelete}
        title="Delete this scan from History?"
        confirm="Delete"
        pending={remove.isPending}
        error={remove.error?.message}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={() => remove.mutate()}
      >
        <p>{entry.label} and its links to fixes are removed from History. Pull requests on GitHub are not affected.</p>
      </ConfirmDialog>
    </Card>
  );
}
