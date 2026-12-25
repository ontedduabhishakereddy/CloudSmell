import { useQuery } from "@tanstack/react-query";
import { ClipboardPaste, FileCode2, FolderGit2, FolderOpen, GitFork, Package, Play, Trash2, Upload, X } from "lucide-react";
import { useRef, useState, type DragEvent } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Segmented } from "@/components/ui/segmented";
import { ErrorBlock, LoadingBlock, Spinner } from "@/components/states";
import { api, type SourceFile } from "@/lib/api";
import type { ScanInput } from "@/lib/use-run-scan";
import { cn, plural } from "@/lib/utils";

type Mode = "samples" | "upload" | "paste" | "github";

const MAX_FILES = 200;
const MAX_FILE_BYTES = 1_000_000;
const SUPPORTED = /\.(py|ts|tsx|mts|cts|java|cs)$/;
const SKIP_DIRS = /(^|\/)(\.git|\.venv|venv|env|__pycache__|node_modules|site-packages|build|dist|target|obj|\.gradle|\.mvn|[^/]+\.egg-info)\//;

const EXAMPLE = `import json
import boto3

BUCKET = "order-archive"


def lambda_handler(event, context):
    s3 = boto3.client("s3")
    for order in event["orders"]:
        s3.put_object(Bucket=BUCKET, Key=f"orders/{order['id']}.json", Body=json.dumps(order))

    resp = s3.list_objects_v2(Bucket=BUCKET, Prefix="orders/")
    return {"archived": len(resp.get("Contents", []))}
`;

export type ScanRequest = ScanInput;

const GITHUB_URL = /^(https?:\/\/)?(www\.)?github\.com\/[A-Za-z0-9-]+\/[A-Za-z0-9._-]+(\/.*)?$/;

export function SourcePicker({ onScan, pending }: { onScan: (r: ScanRequest) => void; pending: boolean }) {
  const [mode, setMode] = useState<Mode>("samples");
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-3.5">
        <div>
          <h2 className="text-sm font-semibold">Choose code to scan</h2>
          <p className="text-[13px] text-muted-foreground">Python, TypeScript, Java or C# files using the AWS or Azure SDKs. Code is analysed in memory and never stored.</p>
        </div>
        <Segmented<Mode>
          ariaLabel="Source"
          value={mode}
          onChange={setMode}
          options={[
            { value: "samples", label: "Samples", icon: <Package /> },
            { value: "upload", label: "Upload", icon: <Upload /> },
            { value: "paste", label: "Paste", icon: <ClipboardPaste /> },
            { value: "github", label: "GitHub", icon: <FolderGit2 /> },
          ]}
        />
      </div>
      <div className="p-5">
        {mode === "samples" && <Samples onScan={onScan} pending={pending} />}
        {mode === "upload" && <UploadFiles onScan={onScan} pending={pending} />}
        {mode === "paste" && <PasteCode onScan={onScan} pending={pending} />}
        {mode === "github" && <GitHubRepo onScan={onScan} pending={pending} />}
      </div>
    </Card>
  );
}

function Samples({ onScan, pending }: { onScan: (r: ScanRequest) => void; pending: boolean }) {
  const { data, isPending, error, refetch } = useQuery({ queryKey: ["samples"], queryFn: api.samples });
  const [running, setRunning] = useState<string | null>(null);
  if (isPending) return <LoadingBlock label="Loading samples…" />;
  if (error) return <ErrorBlock error={error} action={<Button variant="secondary" size="sm" onClick={() => refetch()}>Retry</Button>} />;

  return (
    <div className="grid gap-3 md:grid-cols-2">
      {data.samples.map((s) => {
        const bad = s.id.endsWith("bad_app");
        return (
          <div key={s.id} className="flex flex-col rounded-lg border border-border p-4">
            <div className="flex items-center gap-2">
              <code className="font-mono text-[13px] font-semibold">examples/{s.id}</code>
              <Badge tone={bad ? "danger" : "success"}>{bad ? "Known bad" : "Known good"}</Badge>
            </div>
            <p className="mt-1.5 text-[13px] text-muted-foreground">{s.description}</p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {s.files.map((f) => (
                <span key={f.path} className="inline-flex items-center gap-1 rounded-md bg-muted px-2 py-0.5 font-mono text-[11.5px] text-muted-foreground">
                  <FileCode2 className="size-3" />
                  {f.path.split("/").slice(1).join("/")}
                </span>
              ))}
            </div>
            <div className="mt-4 flex-1" />
            <Button
              variant={bad ? "primary" : "secondary"}
              className="self-start"
              disabled={pending}
              onClick={() => {
                setRunning(s.id);
                onScan({ files: s.files, label: `examples/${s.id}` });
              }}
            >
              {pending && running === s.id ? <Spinner /> : <Play />}
              Scan {s.id}
            </Button>
          </div>
        );
      })}
    </div>
  );
}

async function readFiles(list: FileList | File[]): Promise<{ files: SourceFile[]; ignored: number; tooLarge: string[] }> {
  const files: SourceFile[] = [];
  const tooLarge: string[] = [];
  let ignored = 0;
  for (const f of Array.from(list)) {
    const path = (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name;
    if (!SUPPORTED.test(path) || SKIP_DIRS.test(path)) {
      ignored++;
      continue;
    }
    if (f.size > MAX_FILE_BYTES) {
      tooLarge.push(path);
      continue;
    }
    files.push({ path, content: await f.text() });
  }
  return { files, ignored, tooLarge };
}

function UploadFiles({ onScan, pending }: { onScan: (r: ScanRequest) => void; pending: boolean }) {
  const [files, setFiles] = useState<SourceFile[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const dirInput = useRef<HTMLInputElement>(null);

  async function add(list: FileList | null) {
    if (!list?.length) return;
    const { files: read, ignored, tooLarge } = await readFiles(list);
    setFiles((prev) => {
      const byPath = new Map(prev.map((f) => [f.path, f]));
      for (const f of read) byPath.set(f.path, f);
      return Array.from(byPath.values()).slice(0, MAX_FILES);
    });
    const parts = [];
    if (ignored) parts.push(`${plural(ignored, "file")} ignored (not Python, TypeScript, Java or C#, or in a dependency/build folder)`);
    if (tooLarge.length) parts.push(`${plural(tooLarge.length, "file")} over 1 MB skipped`);
    setNote(parts.length ? parts.join(" · ") : null);
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    void add(e.dataTransfer.files);
  }

  const label = files.length === 1 ? files[0].path : `${plural(files.length, "uploaded file")}`;

  return (
    <div className="space-y-4">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cn(
          "flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-10 text-center transition-colors",
          dragging ? "border-primary bg-primary-soft" : "border-border bg-muted/40",
        )}
      >
        <div className="grid size-10 place-items-center rounded-full bg-card shadow-xs ring-1 ring-border">
          <Upload className="size-4 text-muted-foreground" />
        </div>
        <p className="mt-3 text-sm font-medium">Drop .py or .ts files here</p>
        <p className="mt-1 text-[13px] text-muted-foreground">or pick files or a whole project folder</p>
        <div className="mt-4 flex flex-wrap justify-center gap-2">
          <Button variant="secondary" size="sm" onClick={() => fileInput.current?.click()}>
            <FileCode2 /> Select files
          </Button>
          <Button variant="secondary" size="sm" onClick={() => dirInput.current?.click()}>
            <FolderOpen /> Select folder
          </Button>
        </div>
        <input ref={fileInput} type="file" accept=".py,.ts,.tsx,.mts,.cts,.java,.cs" multiple hidden onChange={(e) => { void add(e.target.files); e.target.value = ""; }} />
        <input
          ref={dirInput}
          type="file"
          multiple
          hidden
          {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
          onChange={(e) => { void add(e.target.files); e.target.value = ""; }}
        />
      </div>

      {note && <p className="text-xs text-muted-foreground">{note}</p>}

      {files.length > 0 && (
        <div className="rounded-lg border border-border">
          <div className="flex items-center justify-between border-b border-border px-3 py-2">
            <span className="text-xs font-medium text-muted-foreground">{plural(files.length, "file")} ready</span>
            <Button variant="ghost" size="sm" onClick={() => setFiles([])}>
              <Trash2 /> Clear
            </Button>
          </div>
          <ul className="max-h-48 divide-y divide-border overflow-auto">
            {files.map((f) => (
              <li key={f.path} className="flex items-center gap-2 px-3 py-1.5 font-mono text-[12.5px]">
                <FileCode2 className="size-3.5 shrink-0 text-muted-foreground" />
                <span className="truncate">{f.path}</span>
                <button
                  className="ml-auto cursor-pointer rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                  onClick={() => setFiles((prev) => prev.filter((x) => x.path !== f.path))}
                  aria-label={`Remove ${f.path}`}
                >
                  <X className="size-3.5" />
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <Button disabled={!files.length || pending} onClick={() => onScan({ files, label })}>
        {pending ? <Spinner /> : <Play />}
        Scan {files.length ? plural(files.length, "file") : "files"}
      </Button>
    </div>
  );
}

function PasteCode({ onScan, pending }: { onScan: (r: ScanRequest) => void; pending: boolean }) {
  const [name, setName] = useState("handler.py");
  const [code, setCode] = useState("");
  const path = name.trim() ? (SUPPORTED.test(name.trim()) ? name.trim() : `${name.trim()}.py`) : "handler.py";

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">File name</span>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="h-9 w-56 rounded-lg border border-input bg-card px-3 font-mono text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        </label>
        <Button variant="ghost" size="sm" className="ml-auto" onClick={() => setCode(EXAMPLE)}>
          Insert example
        </Button>
      </div>
      <textarea
        value={code}
        onChange={(e) => setCode(e.target.value)}
        spellCheck={false}
        placeholder={"import boto3\n\ndef lambda_handler(event, context):\n    ..."}
        className="h-72 w-full resize-y rounded-lg border border-input bg-code-bg p-3 font-mono text-[12.5px] leading-relaxed outline-none placeholder:text-muted-foreground/60 focus-visible:ring-2 focus-visible:ring-ring"
      />
      <Button disabled={!code.trim() || pending} onClick={() => onScan({ files: [{ path, content: code }], label: path })}>
        {pending ? <Spinner /> : <Play />}
        Scan code
      </Button>
    </div>
  );
}

function GitHubRepo({ onScan, pending }: { onScan: (r: ScanRequest) => void; pending: boolean }) {
  const [url, setUrl] = useState("");
  const trimmed = url.trim();
  const valid = GITHUB_URL.test(trimmed);

  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (valid && !pending) onScan({ github: trimmed, label: trimmed });
      }}
    >
      <label className="flex flex-col gap-1.5">
        <span className="text-xs font-medium text-muted-foreground">Repository URL</span>
        <input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://github.com/owner/repo"
          spellCheck={false}
          className="h-9 w-full rounded-lg border border-input bg-card px-3 font-mono text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
      </label>
      <div className="flex items-start gap-2 rounded-lg border border-primary/30 bg-primary-soft px-3 py-2.5 text-[13px]">
        <GitFork className="mt-0.5 size-4 shrink-0 text-primary" />
        <p>
          <span className="font-semibold">Planning to fix the code and raise a Pull Request?</span> First{" "}
          <span className="font-semibold">fork</span> the repository on GitHub (the Fork button on the repository page),
          then scan <span className="font-semibold">your fork&apos;s URL</span>, for example{" "}
          <span className="font-mono">github.com/your-name/repo</span>. Fixes are pushed to your fork and the Pull
          Request goes from your fork to the original repository.
        </p>
      </div>
      <p className="text-[13px] text-muted-foreground">
        The server downloads the repository archive and scans its Python, TypeScript, Java and C# files in memory. To scan one
        branch or folder, paste a link like <span className="font-mono">github.com/owner/repo/tree/main/services</span>.
        Private repositories need <span className="font-mono">GITHUB_TOKEN</span> in the server&apos;s .env.
      </p>
      {trimmed && !valid && <p className="text-xs text-danger">Enter a github.com repository URL.</p>}
      <Button type="submit" disabled={!valid || pending}>
        {pending ? <Spinner /> : <Play />}
        Scan repository
      </Button>
    </form>
  );
}
