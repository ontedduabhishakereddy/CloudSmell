import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { historyApi, type FixSelection } from "@/lib/api";
import { codeFixInput, fixFindings } from "@/lib/review";
import { useScan, type ScanSession } from "@/lib/scan-store";
import { usePersistentJobId } from "@/lib/use-job";
import { FixSelectionDialog } from "./flow";
import { workflowSelection } from "./workflow-audit";

export function StartFixDialog({ session, initial, operation }: {
  session: ScanSession; initial: FixSelection; operation: string;
}) {
  const [selection, setSelection] = useState(initial);
  const { update, ensureHistory } = useScan();
  const [, setJob] = usePersistentJobId("autofix");
  const navigate = useNavigate();
  const cache = useQueryClient();
  const guard = session.result.guardrails;
  const { minutes, owners } = session.workflowSettings ?? { minutes: "30", owners: "" };
  const workflows = workflowSelection(guard?.workflows ?? [], guard?.repository ?? [], session.skipped ?? [], minutes, owners);
  const available = { code: fixFindings(session).length > 0, guardrails: !!guard && workflows.timeoutOk && workflows.fixable > 0 };
  const start = useMutation({
    mutationFn: async () => {
      const historyId = await ensureHistory(session);
      if (!(selection === "both" ? available.code && available.guardrails : available[selection]))
        throw new Error("Choose an available fix.");
      return historyApi.start(historyId, operation, {
        selection,
        code: selection !== "guardrails" ? codeFixInput(session) : undefined,
        guardrails: selection !== "code" && guard ? {
          files: guard.files, repository: session.result.repository, label: session.label,
          timeout_minutes: Number(minutes), codeowners: owners.trim() || undefined, skip: workflows.skip,
        } : undefined,
      });
    },
    onSuccess: (result) => {
      cache.invalidateQueries({ queryKey: ["history"] });
      const id = result.jobs.code ?? result.jobs.guardrails;
      if (!id) return;
      setJob(id);
      if (result.jobs.code) update((s) => ({ ...s, fixJobId: result.jobs.code }));
      const findings = result.jobs.code ? fixFindings(session) : workflows.keyed
        .filter(({ ref }) => !workflows.removed.has(`${ref.file}:${ref.line}:${ref.rule_id}`))
        .map(({ ref, i }) => ({ ...ref, message: i.message, severity: i.severity }));
      navigate(`/fix?job=${id}`, { replace: true, state: { jobId: id, findings } });
    },
  });
  return <FixSelectionDialog purpose="fix" value={selection} onChange={setSelection} available={available}
    pending={start.isPending} error={start.error?.message ?? Object.values(start.data?.errors ?? {}).join(" · ")}
    onCancel={() => navigate("/scan#next-fix", { replace: true })} onConfirm={() => start.mutate()} />;
}
