/**
 * The CloudCostGuard agent in the website's chat (client spec "AI Agent", Dec 2026).
 * It explains findings (Finding -> Rationale -> What to fix -> Production impact,
 * with measured reliability), scans a GitHub link, proposes fixes and reports their
 * diff and verification, rates findings ("your review") and excludes / includes lines.
 * Ratings apply at once; fixes, exclusions and inclusions are proposals that run only
 * after the user presses Confirm. Answers use the same server data as the website.
 */
import { useMutation } from "@tanstack/react-query";
import { Bot, Check, EyeOff, FolderGit2, Hammer, MessageSquareText, Send, ThumbsDown, ThumbsUp, Trash2, Undo2, X } from "lucide-react";
import { Link } from "react-router";
import { useEffect, useRef, useState } from "react";
import { MarkdownDoc } from "@/components/markdown";
import { Spinner } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, type ChatAction, type FindingRef, type WaiverEntry } from "@/lib/api";
import { accuracy, githubLabel, useStartFix, useWaiverChange, withRatings } from "@/lib/review";
import { useScan, type ChatMessage, type ScanSession } from "@/lib/scan-store";
import { cn, plural } from "@/lib/utils";

const SUGGESTIONS = [
  "Explain F1: why does it matter and how do I fix it?",
  "How reliable are these findings?",
  "Which findings could be false positives?",
  "Fix all findings",
];
const START_SUGGESTIONS = ["What can you do?", "What is sent to the AI?", "How accurate is the detection?"];

type ActionStatus = NonNullable<NonNullable<ChatMessage["actions"]>[number]["status"]>;

export function ReviewChat() {
  const { session, update, save } = useScan();
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  // Before any scan the conversation lives here; a scan from the chat moves it into the scan session.
  const [loose, setLoose] = useState<ChatMessage[]>([]);
  const endRef = useRef<HTMLDivElement>(null);
  const chat = session?.chat ?? loose;
  const setChat = (fn: (c: ChatMessage[]) => ChatMessage[]) =>
    session ? update((s) => ({ ...s, chat: fn(s.chat ?? []) })) : setLoose(fn);

  const send = useMutation({
    mutationFn: async ({ s, messages }: { s: ScanSession | null; messages: ChatMessage[] }) =>
      api.chat({
        messages: messages.map(({ role, content }) => ({ role, content })),
        files: s?.files ?? [],
        ratings: s?.ratings ?? {},
        fix_job_id: s?.fixJobId ?? null,
      }),
    onSuccess: (reply, { s, messages }) => {
      const loaded = reply.actions.find((a) => a.type === "scan_loaded");
      // Ratings apply at once; a scanned repository is loaded; fix / exclude / include wait for Confirm.
      const actions = reply.actions.map((a) =>
        a.type === "rate" || a.type === "scan_loaded"
          ? { ...a, result: undefined, label: a.type === "scan_loaded" && a.result ? githubLabel(a.result, a.url) : undefined, status: "applied" as const }
          : { ...a, status: "pending" as const },
      );
      const answer: ChatMessage = { role: "assistant", content: reply.reply || "…", actions };
      if (loaded && loaded.type === "scan_loaded" && loaded.result) {
        const { files, ...result } = loaded.result;
        save({ label: githubLabel(loaded.result, loaded.url), files, result, chat: [...messages, answer] });
        setLoose([]);
        return;
      }
      if (!s) {
        setLoose([...messages, answer]);
        return;
      }
      update((cur) => {
        let next = cur;
        for (const a of reply.actions) if (a.type === "rate") next = withRatings(next, a.findings, a.verdict);
        return { ...next, chat: [...(next.chat ?? []), answer] };
      });
    },
    onError: (_e, { messages }) => {
      // Take the unanswered message back into the input box.
      const last = messages[messages.length - 1];
      setChat((c) => c.slice(0, -1));
      setInput(last.content);
    },
  });

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [chat.length, send.isPending, open]);

  const acc = session ? accuracy(session) : null;

  const ask = (text: string) => {
    const content = text.trim();
    if (!content || send.isPending) return;
    const messages: ChatMessage[] = [...chat, { role: "user", content }];
    setChat(() => messages);
    setInput("");
    send.mutate({ s: session, messages });
  };

  const setStatus = (mi: number, ai: number, status: ActionStatus, error?: string) =>
    setChat((c) => c.map((m, i) => (i === mi ? { ...m, actions: m.actions?.map((a, j) => (j === ai ? { ...a, status, error } : a)) } : m)));

  if (!open) {
    return (
      <button
        onClick={() => setOpen(true)}
        className="fixed right-5 bottom-5 z-40 flex cursor-pointer items-center gap-2 rounded-full bg-primary px-4 py-3 text-sm font-medium text-primary-foreground shadow-lg transition-transform hover:scale-[1.03]"
      >
        <MessageSquareText className="size-4" /> {session ? "Ask the AI agent about this scan" : "Ask the AI agent"}
      </button>
    );
  }

  return (
    <div
      role="dialog"
      aria-label="CloudCostGuard AI agent"
      className="fixed right-5 bottom-5 z-40 flex h-[min(640px,calc(100vh-2.5rem))] w-[min(420px,calc(100vw-2.5rem))] flex-col overflow-hidden rounded-xl border border-border bg-card shadow-2xl"
    >
      <div className="flex items-center gap-2 border-b border-border px-4 py-3">
        <Bot className="size-4 text-primary" />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold">CloudCostGuard agent</p>
          <p className="truncate text-xs text-muted-foreground" title={session?.label}>{session?.label ?? "No scan loaded"}</p>
        </div>
        {acc && (
          <Badge
            tone="neutral"
            title={`Your own review of this scan's findings (thumbs up / down): ${acc.correct} correct, ${acc.false_positive} false positive, ${acc.unrated} not rated. The measured accuracy is in each finding's Verification step.`}
          >
            Your review {acc.percent == null ? "—" : `${acc.percent}% correct`}
          </Badge>
        )}
        {chat.length > 0 && (
          <Button variant="ghost" size="icon" className="size-7" title="Clear conversation" disabled={send.isPending} onClick={() => setChat(() => [])}>
            <Trash2 />
          </Button>
        )}
        <Button variant="ghost" size="icon" className="size-7" title="Close" onClick={() => setOpen(false)}>
          <X />
        </Button>
      </div>

      <div className="flex-1 space-y-3 overflow-y-auto px-4 py-3">
        {chat.length === 0 && (
          <div className="space-y-3 py-2 text-[13px] text-muted-foreground">
            {session ? (
              <p>
                Ask about the {plural(session.result.findings.length, "finding")} of this scan. For each one I give the
                Finding, the SOT (why it matters and its source), What to Fix (and what to expect in production) and the
                Results (accuracy, with the calculation). I can propose a fix and report its diff and verification, record your review, and exclude or
                include lines. Fixes and exclusions run only after you press Confirm; nothing is committed without a
                second approval before the pull request is raised.
              </p>
            ) : (
              <p>
                No scan is loaded. Paste a GitHub link (for example <code className="font-mono text-xs">scan https://github.com/owner/repo</code>)
                and I will scan it, or use the <Link to="/scan" className="text-primary underline">Scan</Link> page for your own files.
              </p>
            )}
            <div className="flex flex-wrap gap-1.5">
              {(session ? SUGGESTIONS : START_SUGGESTIONS).map((q) => (
                <button key={q} onClick={() => ask(q)} className="cursor-pointer rounded-full border border-border px-2.5 py-1 text-xs text-foreground hover:bg-muted">
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}
        {chat.map((m, mi) =>
          m.role === "user" ? (
            <div key={mi} className="flex justify-end">
              <p className="max-w-[85%] rounded-xl rounded-br-sm bg-primary px-3 py-2 text-[13px] whitespace-pre-wrap text-primary-foreground">{m.content}</p>
            </div>
          ) : (
            <div key={mi} className="space-y-2">
              <div className="max-w-[95%] rounded-xl rounded-bl-sm bg-muted px-3 py-2 text-[13px]">
                <MarkdownDoc className="text-[13px] [&_p]:my-1">{m.content}</MarkdownDoc>
              </div>
              {m.actions?.map((a, ai) => (
                <ActionCard
                  key={ai}
                  action={a}
                  onDone={(status, error) => setStatus(mi, ai, status, error)}
                />
              ))}
            </div>
          ),
        )}
        {send.isPending && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <Spinner /> Thinking…
          </div>
        )}
        {send.error && <p className="text-xs text-danger">{send.error.message}</p>}
        <div ref={endRef} />
      </div>

      <form
        className="flex items-end gap-2 border-t border-border p-3"
        onSubmit={(e) => {
          e.preventDefault();
          ask(input);
        }}
      >
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              ask(input);
            }
          }}
          rows={2}
          maxLength={4000}
          placeholder={session ? "e.g. Why is F3 a problem? / F3 is a false positive, exclude it" : "e.g. scan https://github.com/owner/repo"}
          className="min-h-9 flex-1 resize-none rounded-lg border border-input bg-card px-3 py-2 text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring"
        />
        <Button type="submit" size="icon" disabled={!input.trim() || send.isPending} title="Send">
          <Send />
        </Button>
      </form>
    </div>
  );
}

function where(x: { file: string; line: number | null }) {
  return x.line == null ? `${x.file} (whole file)` : `${x.file}:${x.line}`;
}

function RefList({ items }: { items: (FindingRef | WaiverEntry)[] }) {
  return (
    <ul className="mt-1 space-y-0.5 font-mono text-[11px] text-muted-foreground">
      {items.map((x, i) => (
        <li key={i}>
          {"rule_id" in x ? x.rule_id : x.rule} · {where(x)}
        </li>
      ))}
    </ul>
  );
}

function ActionCard({
  action,
  onDone,
}: {
  action: NonNullable<ChatMessage["actions"]>[number];
  onDone: (status: ActionStatus, error?: string) => void;
}) {
  const change = useWaiverChange();
  const startFix = useStartFix("chat");
  const status = action.status ?? "pending";

  if (action.type === "scan_loaded") {
    return (
      <div className="rounded-lg border border-border px-3 py-2 text-xs">
        <p className="flex items-center gap-1.5 font-medium"><FolderGit2 className="size-3.5" /> Scan loaded</p>
        <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">{action.label ?? action.url}</p>
        <Link to="/scan" className="mt-1 inline-block text-primary underline">Open the results</Link>
      </div>
    );
  }

  if (action.type === "fix") {
    const confirmFix = () =>
      startFix.mutate(undefined, { onSuccess: () => onDone("applied"), onError: (e) => onDone("failed", e.message) });
    return (
      <div className={cn("rounded-lg border px-3 py-2 text-xs", status === "pending" ? "border-primary/40 bg-primary-soft/40" : "border-border")}>
        <p className="flex items-center gap-1.5 font-medium"><Hammer className="size-3.5" /> Generate fixes for {plural(action.findings, "finding")}</p>
        <p className="mt-0.5 text-muted-foreground">
          {Object.entries(action.by_rule).map(([r, n]) => `${r} × ${n}`).join(", ")} in {plural(action.files, "file")}. The files
          (secrets replaced) and the findings are sent to the configured LLM. Each fix is re-scanned; tests are not run on the
          server. You review the diff before anything is committed.
        </p>
        <div className="mt-2 flex items-center gap-2">
          {status === "pending" ? (
            <>
              <Button size="sm" className="h-7" disabled={startFix.isPending} onClick={confirmFix}>
                {startFix.isPending ? <Spinner /> : <Check />} Confirm
              </Button>
              <Button variant="ghost" size="sm" className="h-7" disabled={startFix.isPending} onClick={() => onDone("cancelled")}>
                Cancel
              </Button>
            </>
          ) : status === "applied" ? (
            <Badge tone="success"><Check /> Fix started · <Link to="/fix" className="underline">follow it on the Fix page</Link></Badge>
          ) : status === "cancelled" ? (
            <Badge tone="outline">Cancelled</Badge>
          ) : (
            <>
              <Badge tone="danger">Failed</Badge>
              <span className="text-danger">{action.error}</span>
              <Button variant="ghost" size="sm" className="h-7" onClick={confirmFix}>Retry</Button>
            </>
          )}
        </div>
      </div>
    );
  }

  if (action.type === "rate") {
    const icon = action.verdict === "correct" ? <ThumbsUp className="size-3.5 text-success" /> : action.verdict === "false_positive" ? <ThumbsDown className="size-3.5 text-danger" /> : <Undo2 className="size-3.5" />;
    const label = action.verdict === "clear" ? "Rating cleared" : action.verdict === "correct" ? "Marked correct" : "Marked false positive";
    return (
      <div className="rounded-lg border border-border px-3 py-2 text-xs">
        <p className="flex items-center gap-1.5 font-medium">{icon} {label} ({action.findings.length})</p>
        <RefList items={action.findings} />
      </div>
    );
  }

  const exclude = action.type === "exclude";
  const confirm = () =>
    change.mutate(exclude ? { add: action.waivers } : { remove: action.waivers }, {
      onSuccess: () => onDone("applied"),
      onError: (e) => onDone("failed", e.message),
    });

  return (
    <div className={cn("rounded-lg border px-3 py-2 text-xs", status === "pending" ? "border-primary/40 bg-primary-soft/40" : "border-border")}>
      <p className="flex items-center gap-1.5 font-medium">
        {exclude ? <EyeOff className="size-3.5" /> : <Undo2 className="size-3.5" />}
        {exclude ? `Exclude ${plural(action.waivers.length, "waiver")}` : `Include again (remove ${plural(action.waivers.length, "waiver")})`}
      </p>
      {exclude && <p className="mt-0.5 text-muted-foreground">Reason: {(action as Extract<ChatAction, { type: "exclude" }>).reason}</p>}
      <RefList items={action.waivers} />
      <div className="mt-2 flex items-center gap-2">
        {status === "pending" ? (
          <>
            <Button size="sm" className="h-7" disabled={change.isPending} onClick={confirm}>
              {change.isPending ? <Spinner /> : <Check />} Confirm
            </Button>
            <Button variant="ghost" size="sm" className="h-7" disabled={change.isPending} onClick={() => onDone("cancelled")}>
              Cancel
            </Button>
          </>
        ) : status === "applied" ? (
          <Badge tone="success"><Check /> Applied · cloudcostguard-waivers.yml updated</Badge>
        ) : status === "cancelled" ? (
          <Badge tone="outline">Cancelled</Badge>
        ) : (
          <>
            <Badge tone="danger">Failed</Badge>
            <span className="text-danger">{action.error}</span>
            <Button variant="ghost" size="sm" className="h-7" onClick={confirm}>Retry</Button>
          </>
        )}
      </div>
    </div>
  );
}
