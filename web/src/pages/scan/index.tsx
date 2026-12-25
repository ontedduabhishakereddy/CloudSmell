import { CircleAlert } from "lucide-react";
import { useEffect, useRef } from "react";
import { useLocation, useSearchParams } from "react-router";
import { useScan } from "@/lib/scan-store";
import { useRunScan } from "@/lib/use-run-scan";
import { PageHeader } from "@/components/page-header";
import { ScanResults } from "./scan-results";
import { SourcePicker } from "./source-picker";

export default function ScanPage() {
  const { session, clear } = useScan();
  const run = useRunScan(() => window.scrollTo({ top: 0, behavior: "smooth" }));
  // A repository link from the landing page (/scan?github=...): scan it once, then drop the parameter.
  const [params, setParams] = useSearchParams();
  const { hash } = useLocation();
  useEffect(() => {
    if (hash === "#next-fix" && session) document.getElementById("next-fix")?.scrollIntoView();
  }, [hash, session?.at]);
  const started = useRef(false);
  useEffect(() => {
    const github = params.get("github");
    if (!github || started.current) return;
    started.current = true;
    setParams({}, { replace: true });
    clear();
    run.mutate({ github, label: github });
  }, [params, setParams, clear, run]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Scan"
        description="Find cloud smells in Python, TypeScript, Java and C# code: N+1 calls, clients created per call, and missing pagination."
      />
      {run.error && (
        <div className="flex items-start gap-2 rounded-lg border border-danger-border bg-danger-soft px-4 py-3 text-[13px]">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" />
          <span>
            <span className="font-semibold">Scan failed.</span> {run.error.message}
          </span>
        </div>
      )}
      {session ? (
        <ScanResults key={session.at} session={session} onReset={() => { clear(); run.reset(); }} />
      ) : (
        <SourcePicker onScan={(r) => run.mutate(r)} pending={run.isPending} />
      )}
    </div>
  );
}
