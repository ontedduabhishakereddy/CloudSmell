/**
 * Public landing page (no login). Always light, whatever the app theme is:
 * colours are explicit here instead of the app's theme tokens.
 * Every number on this page is a measured one (see oracle/agent/accuracy.py,
 * reports/guardrails, reports/llm-accuracy); no dollar promises.
 */
import {
  ArrowRight,
  Bot,
  Check,
  CircleAlert,
  FolderGit2,
  GitCommitHorizontal,
  GitPullRequest,
  KeyRound,
  Layers,
  MessageSquare,
  Plug,
  RefreshCw,
  ScanSearch,
  ShieldCheck,
  Wrench,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import { cn } from "@/lib/utils";

const GITHUB_URL = /^(https?:\/\/)?(www\.)?github\.com\/[A-Za-z0-9-]+\/[A-Za-z0-9._-]+(\/.*)?$/;

// ---------------------------------------------------------------- helpers

/** Adds `is-visible` once the element scrolls into view (CSS does the animation). */
function useReveal<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(
      (entries) => entries.forEach((e) => e.isIntersecting && (e.target.classList.add("is-visible"), io.unobserve(e.target))),
      { threshold: 0.15 },
    );
    el.querySelectorAll(".lp-reveal").forEach((n) => io.observe(n));
    if (el.classList.contains("lp-reveal")) io.observe(el);
    return () => io.disconnect();
  }, []);
  return ref;
}

function Reveal({ children, className, delay = 0, onLoad }: { children: ReactNode; className?: string; delay?: number; onLoad?: boolean }) {
  // onLoad: animate when the page opens (above the fold), not when scrolled into view.
  if (onLoad)
    return (
      <div className={cn("lp-in", className)} style={{ animationDelay: `${delay}ms` }}>
        {children}
      </div>
    );
  return (
    <div className={cn("lp-reveal", className)} style={{ transitionDelay: `${delay}ms` }}>
      {children}
    </div>
  );
}

/** Counts up to `to` when it scrolls into view. */
function CountUp({ to, decimals = 0, suffix = "" }: { to: number; decimals?: number; suffix?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [value, setValue] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const io = new IntersectionObserver(([e]) => {
      if (!e.isIntersecting) return;
      io.disconnect();
      if (reduce) return setValue(to);
      const start = performance.now();
      const tick = (t: number) => {
        const p = Math.min(1, (t - start) / 1400);
        setValue(to * (1 - Math.pow(1 - p, 3)));
        if (p < 1) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
    io.observe(el);
    return () => io.disconnect();
  }, [to]);
  return (
    <span ref={ref} className="tabular-nums">
      {value.toFixed(decimals)}
      {suffix}
    </span>
  );
}

function RepoForm({ size = "lg" }: { size?: "lg" | "md" }) {
  const navigate = useNavigate();
  const [url, setUrl] = useState("");
  const valid = GITHUB_URL.test(url.trim());
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (valid) navigate(`/scan?github=${encodeURIComponent(url.trim())}`);
  };
  return (
    <form onSubmit={submit} className="w-full max-w-xl">
      <div
        className={cn(
          "flex items-center gap-2 rounded-2xl border border-slate-200 bg-white p-1.5 shadow-[0_8px_30px_-12px_rgba(37,99,235,0.35)] transition focus-within:border-blue-400 focus-within:ring-4 focus-within:ring-blue-100",
        )}
      >
        <FolderGit2 className="ml-3 size-5 shrink-0 text-slate-400" />
        <input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://github.com/owner/repo"
          aria-label="GitHub repository URL"
          className={cn("min-w-0 flex-1 bg-transparent text-slate-900 outline-none placeholder:text-slate-400", size === "lg" ? "h-11 text-[15px]" : "h-10 text-sm")}
        />
        <button
          type="submit"
          disabled={!valid}
          className="inline-flex h-11 shrink-0 cursor-pointer items-center gap-1.5 rounded-xl bg-blue-600 px-5 text-sm font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-blue-300"
        >
          Scan <ArrowRight className="size-4" />
        </button>
      </div>
      <p className="mt-2 pl-2 text-left text-xs text-slate-500">
        Public repositories, no account needed. {url.trim() && !valid && <span className="text-red-600">Enter a github.com repository URL.</span>}
      </p>
    </form>
  );
}

// ---------------------------------------------------------------- hero animation

const BAD = [
  { t: "def archive(orders):", k: "" },
  { t: '    s3 = boto3.client("s3")', k: "warn" },
  { t: "    for order in orders:", k: "" },
  { t: "        s3.put_object(Key=order.id, Body=order.json)", k: "bad" },
] as const;

const GOOD = [
  { t: 's3 = boto3.client("s3")  # reused', k: "good" },
  { t: "def archive(orders):", k: "" },
  { t: '    body = "\\n".join(o.json for o in orders)', k: "good" },
  { t: "    s3.put_object(Key=batch_id, Body=body)", k: "good" },
] as const;

/** Bad code → finding → AI Agent fixing → fixed code, on a loop. */
function HeroDemo() {
  const [step, setStep] = useState(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return setStep(3);
    const id = setInterval(() => setStep((s) => (s + 1) % 4), 2300);
    return () => clearInterval(id);
  }, []);
  const fixed = step === 3;
  const lines = fixed ? GOOD : BAD;
  return (
    <div className="relative">
      <div className="pointer-events-none absolute -inset-6 -z-10 rounded-[28px] bg-linear-to-br from-blue-500/15 via-indigo-400/10 to-transparent blur-2xl" />
      <div className="rounded-2xl border border-slate-200/80 bg-white/70 p-1.5 shadow-[0_1px_2px_rgba(15,23,42,0.04),0_32px_64px_-32px_rgba(15,23,42,0.35)] ring-1 ring-slate-900/3 backdrop-blur">
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="flex items-center gap-2 border-b border-slate-200 bg-slate-50 px-4 py-2.5">
          <span className="size-2.5 rounded-full bg-[#ff5f57]" />
          <span className="size-2.5 rounded-full bg-[#febc2e]" />
          <span className="size-2.5 rounded-full bg-[#28c840]" />
          <span className="ml-3 rounded-md border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-600">app/handler.py</span>
          <span
            className={cn(
              "ml-auto rounded-full px-2.5 py-0.5 text-[11px] font-semibold transition-colors duration-500",
              fixed ? "bg-emerald-50 text-emerald-700" : step === 0 ? "bg-slate-100 text-slate-500" : "bg-red-50 text-red-600",
            )}
          >
            {fixed ? "Ready for review" : step === 0 ? "Scanning…" : "2 findings"}
          </span>
        </div>
        <pre className="min-h-[148px] overflow-x-auto px-4 py-4 font-mono text-[12.5px] leading-7">
          {lines.map((l, i) => (
            <div
              key={`${fixed}-${i}`}
              className={cn(
                "lp-line -mx-2 rounded px-2 transition-colors duration-500",
                step >= 1 && !fixed && l.k === "bad" && "bg-red-50 text-red-700",
                step >= 1 && !fixed && l.k === "warn" && "bg-amber-50 text-amber-800",
                fixed && l.k === "good" && "bg-emerald-50 text-emerald-800",
                !(step >= 1 && l.k) && "text-slate-700",
              )}
              style={{ animationDelay: `${i * 70}ms` }}
            >
              <span className="mr-4 inline-block w-4 text-right text-slate-300 select-none">{i + 1}</span>
              {l.t}
            </div>
          ))}
        </pre>
        <div className="border-t border-slate-100 px-4 py-3">
          <div className="flex min-h-9 items-center gap-2.5 text-[13px]">
            {step === 0 && (
              <span className="flex items-center gap-2 text-slate-500"><ScanSearch className="size-4 text-blue-600" /> Static rules scanning the code…</span>
            )}
            {step === 1 && (
              <span className="lp-pop flex items-center gap-2 text-slate-700">
                <CircleAlert className="size-4 text-red-500" />
                <b className="font-mono text-xs">CS-001</b> S3 put_object called inside a loop: one API call per order
              </span>
            )}
            {step === 2 && (
              <span className="lp-pop flex items-center gap-2 text-slate-700">
                <Bot className="size-4 text-blue-600" /> AI Agent is writing the fix
                <span className="lp-dots inline-flex gap-0.5"><i /><i /><i /></span>
              </span>
            )}
            {step === 3 && (
              <span className="lp-pop flex items-center gap-2 text-emerald-700">
                <Check className="size-4" /> One batched call, client reused. Re-scanned: no findings left.
              </span>
            )}
          </div>
          <div className="mt-3 grid grid-cols-4 gap-2">
            {["Scan", "Explain", "Fix", "Review"].map((s, i) => (
              <div key={s}>
                <span className="block h-1 overflow-hidden rounded-full bg-slate-100">
                  <span className={cn("block h-full rounded-full bg-blue-600 transition-all duration-700", i <= step ? "w-full" : "w-0")} />
                </span>
                <span className={cn("mt-1.5 block text-[11px] font-medium transition-colors", i <= step ? "text-slate-700" : "text-slate-400")}>{s}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- how it works: Scan → Fix → Pull request

const RUN = [
  { at: "handler.py:15", what: "put_object in a loop", sev: "Error" },
  { at: "export.ts:22", what: "listObjects, first page only", sev: "Warning" },
  { at: "Audit.java:9", what: "new client per call", sev: "Error" },
  { at: "ci.yml:11", what: "checkout not pinned to a SHA", sev: "Error" },
] as const;

// One tick = 600 ms. Scan rows appear at 1..4, each fix takes 2 ticks from 5, approval at 14..16, then hold and loop.
const TICK = 600;
const FIX_START = 5;
const APPROVE = FIX_START + RUN.length * 2 + 1; // 14
const LOOP = APPROVE + 9;

function fixState(t: number, i: number): "Waiting" | "Fixing" | "Fixed" {
  const start = FIX_START + i * 2;
  return t < start ? "Waiting" : t === start ? "Fixing" : "Fixed";
}

/** Three panels playing one sample run, started when the section scrolls into view. */
function WorkflowDemo() {
  const ref = useRef<HTMLDivElement>(null);
  const [t, setT] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return setT(APPROVE + 3);
    let id: ReturnType<typeof setInterval> | undefined;
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting && !id) id = setInterval(() => setT((x) => (x + 1) % LOOP), TICK);
      else if (!e.isIntersecting && id) {
        clearInterval(id);
        id = undefined;
      }
    }, { threshold: 0.3 });
    io.observe(el);
    return () => {
      io.disconnect();
      if (id) clearInterval(id);
    };
  }, []);

  const ticked = t >= APPROVE;
  const pressed = t === APPROVE + 1;
  const opened = t >= APPROVE + 2;
  const fixedCount = RUN.filter((_, i) => fixState(t, i) === "Fixed").length;

  const phases = [
    {
      n: 1, name: "Scan", title: "Find the problems",
      text: "Every issue is listed with its file, line and severity.",
      panel: (
        <Panel title="Scan results" badge={t >= 1 ? `${Math.min(t, RUN.length)} found` : "Scanning…"} active={t >= 1 && t <= RUN.length}>
          {RUN.map((r, i) => (
            <Row key={r.at} show={t > i}>
              <span className="min-w-0 truncate font-mono text-[12.5px] text-slate-700">
                {r.at} <span className="text-slate-400">{r.what}</span>
              </span>
              <Pill tone={r.sev === "Error" ? "red" : "amber"}>{r.sev}</Pill>
            </Row>
          ))}
          {t === 0 && <ScanBar />}
        </Panel>
      ),
    },
    {
      n: 2, name: "Fix", title: "Fix them automatically",
      text: "The AI Agent fixes each issue, then re-scans to confirm it is gone.",
      panel: (
        <Panel title="Fix errors & warnings" badge={`${fixedCount}/${RUN.length} fixed`} active={t >= FIX_START && t < APPROVE}>
          {RUN.map((r, i) => {
            const st = fixState(t, i);
            return (
              <Row key={r.at} show>
                <span className="min-w-0 truncate font-mono text-[12.5px] text-slate-700">{r.at}</span>
                <Pill tone={st === "Fixed" ? "green" : st === "Fixing" ? "blue" : "slate"}>
                  {st === "Fixing" && <span className="lp-spin mr-1 inline-block size-2.5 rounded-full border-[1.5px] border-blue-600 border-t-transparent" />}
                  {st}
                </Pill>
              </Row>
            );
          })}
          <div className="mx-4 mt-3 mb-1 h-1.5 overflow-hidden rounded-full bg-slate-100">
            <div className="h-full rounded-full bg-gradient-to-r from-blue-500 to-emerald-500 transition-all duration-500" style={{ width: `${(fixedCount / RUN.length) * 100}%` }} />
          </div>
        </Panel>
      ),
    },
    {
      n: 3, name: "Pull request", title: "Approve and open a PR",
      text: "Review the changes, then open a pull request in one click.",
      panel: (
        <Panel title="Commit & pull request" badge={opened ? "Opened" : "Waiting for you"} active={t >= APPROVE}>
          <div className="space-y-3 px-4 pt-1 pb-2 text-[13px]">
            <div className="flex justify-between gap-3">
              <span className="text-slate-500">Branch</span>
              <span className="truncate font-mono text-[12px] text-slate-700">cloudcostguard/fix-cloud-smells</span>
            </div>
            <div className="flex justify-between gap-3">
              <span className="text-slate-500">Ready</span>
              <span className="font-mono text-[12px] text-slate-700">{fixedCount} fixes in {fixedCount} files</span>
            </div>
            <label className="flex items-center gap-2.5 text-slate-700">
              <span
                className={cn(
                  "grid size-5 place-items-center rounded-md border-2 transition-all duration-300",
                  ticked ? "border-blue-600 bg-blue-600 text-white" : "border-slate-300 bg-white text-transparent",
                )}
              >
                <Check className={cn("size-3.5 transition-transform duration-300", ticked ? "scale-100" : "scale-0")} strokeWidth={3} />
              </span>
              I've reviewed these changes
            </label>
            <div
              className={cn(
                "flex h-11 items-center justify-center gap-2 rounded-xl text-sm font-semibold transition-all duration-300",
                ticked ? "bg-blue-600 text-white shadow-[0_10px_25px_-10px_rgba(37,99,235,0.9)]" : "bg-slate-100 text-slate-400",
                pressed && "scale-[0.97] ring-4 ring-blue-200",
              )}
            >
              <GitPullRequest className="size-4" /> Open pull request
            </div>
            <p className={cn("flex h-5 items-center gap-1.5 font-medium text-emerald-600 transition-all duration-500", opened ? "opacity-100" : "translate-y-1 opacity-0")}>
              <Check className="size-4" /> Pull request opened on a new branch
            </p>
          </div>
        </Panel>
      ),
    },
  ];

  return (
    <div ref={ref} className="mt-12">
      <div className="grid grid-cols-1 gap-8 md:grid-cols-3">
        {phases.map((ph, i) => (
          <Reveal key={ph.n} delay={i * 140}>
            <div className="flex h-full flex-col">
              {ph.panel}
              <p className="mt-6 text-sm font-semibold text-blue-600">Phase {ph.n} · {ph.name}</p>
              <h3 className="mt-1.5 text-xl font-semibold tracking-tight">{ph.title}</h3>
              <p className="mt-2 leading-relaxed text-slate-600">{ph.text}</p>
            </div>
          </Reveal>
        ))}
      </div>
      <div className="mt-8 flex items-center gap-4">
        <span className="text-sm text-slate-400">Panels show a sample run.</span>
        <div className="h-px flex-1 overflow-hidden bg-slate-200">
          <div className="h-full bg-gradient-to-r from-blue-500 to-emerald-400 transition-all duration-500" style={{ width: `${(Math.min(t, APPROVE + 2) / (APPROVE + 2)) * 100}%` }} />
        </div>
      </div>
    </div>
  );
}

function Panel({ title, badge, active, children }: { title: string; badge: string; active: boolean; children: ReactNode }) {
  return (
    <div
      className={cn(
        "min-h-[260px] overflow-hidden rounded-xl border bg-white transition-all duration-500",
        active ? "border-blue-300 shadow-[0_0_0_3px_rgba(37,99,235,0.08),0_16px_40px_-24px_rgba(15,23,42,0.3)]" : "border-slate-200 shadow-[0_1px_2px_rgba(15,23,42,0.04)]",
      )}
    >
      <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-2.5">
        <span className="flex items-center gap-2 text-[13px] font-medium text-slate-700">
          <span className={cn("size-1.5 rounded-full transition-colors", active ? "bg-blue-600" : "bg-slate-300")} />
          {title}
        </span>
        <span className="text-[11px] font-medium text-slate-500 tabular-nums">{badge}</span>
      </div>
      <div className="py-2">{children}</div>
    </div>
  );
}

function Row({ show, children }: { show: boolean; children: ReactNode }) {
  return (
    <div
      className={cn(
        "mx-2 flex items-center justify-between gap-3 rounded-lg px-2 py-2.5 transition-all duration-500",
        show ? "translate-x-0 opacity-100" : "-translate-x-2 opacity-0",
      )}
    >
      {children}
    </div>
  );
}

const PILL = {
  red: "bg-red-50 text-red-600",
  amber: "bg-amber-50 text-amber-700",
  green: "bg-emerald-50 text-emerald-700",
  blue: "bg-blue-50 text-blue-700",
  slate: "bg-slate-100 text-slate-500",
} as const;

function Pill({ tone, children }: { tone: keyof typeof PILL; children: ReactNode }) {
  return <span className={cn("inline-flex shrink-0 items-center rounded-md px-2 py-0.5 text-xs font-semibold transition-colors duration-300", PILL[tone])}>{children}</span>;
}

function ScanBar() {
  return (
    <div className="mx-4 mt-2 h-1 overflow-hidden rounded-full bg-slate-100">
      <div className="lp-indeterminate h-full w-1/3 rounded-full bg-blue-500" />
    </div>
  );
}

// ---------------------------------------------------------------- page

const NAV = [
  { href: "#problems", label: "What it finds" },
  { href: "#how", label: "How it works" },
  { href: "#features", label: "Features" },
];

const STACK = ["Python", "TypeScript", "Java", "C#", "AWS SDK", "Azure SDK", "GitHub Actions", "Pre-commit", "MCP"];

export default function LandingPage() {
  const root = useReveal<HTMLDivElement>();
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const on = () => setScrolled(window.scrollY > 8);
    on();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);

  return (
    <div ref={root} className="min-h-screen bg-white font-sans text-slate-900 antialiased">
      {/* ---------------- top bar */}
      <header
        className={cn(
          "fixed inset-x-0 top-0 z-40 transition-all duration-300",
          scrolled ? "border-b border-slate-200/80 bg-white/80 backdrop-blur-lg" : "bg-transparent",
        )}
      >
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-8 px-6">
          <Link to="/" className="flex items-center gap-2.5">
            <span className="grid size-8 place-items-center rounded-lg bg-blue-600 text-white shadow-sm">
              <ShieldCheck className="size-[18px]" />
            </span>
            <span className="text-[15px] font-semibold tracking-tight">CloudCostGuard</span>
          </Link>
          <nav className="hidden items-center gap-7 text-sm text-slate-600 md:flex">
            {NAV.map((n) => (
              <a key={n.href} href={n.href} className="transition hover:text-slate-900">{n.label}</a>
            ))}
            <Link to="/rules" className="transition hover:text-slate-900">Rules</Link>
          </nav>
          <Link
            to="/scan"
            className="ml-auto inline-flex h-9 items-center gap-1.5 rounded-lg bg-slate-900 px-4 text-sm font-medium text-white transition hover:bg-slate-700"
          >
            Scan the repo<ArrowRight className="size-4" />
          </Link>
        </div>
      </header>

      {/* ---------------- hero */}
      <section className="relative overflow-hidden pt-32 pb-24 sm:pt-40">
        <div className="lp-grid pointer-events-none absolute inset-0 -z-10" />
        <div className="pointer-events-none absolute -top-40 left-1/2 -z-10 h-[560px] w-[1100px] -translate-x-1/2 rounded-full bg-[radial-gradient(closest-side,rgba(37,99,235,0.12),transparent)]" />
        <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-16 px-6 lg:grid-cols-[1.05fr_1fr]">
          <div>
            <Reveal onLoad>
              <a
                href="#how"
                className="group inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white/80 py-1 pr-3 pl-1 text-xs font-medium text-slate-600 shadow-sm backdrop-blur transition hover:border-slate-300"
              >
                <span className="rounded-full bg-blue-600 px-2 py-0.5 text-[11px] font-semibold text-white">New</span>
                AI Agent fixes, re-checked before you review
                <ArrowRight className="size-3.5 text-slate-400 transition group-hover:translate-x-0.5" />
              </a>
            </Reveal>
            <Reveal onLoad delay={80}>
              <h1 className="mt-6 text-[2.6rem] leading-[1.05] font-semibold tracking-[-0.03em] text-balance text-slate-900 sm:text-[3.6rem]">
                Ship cloud code that is{" "}
                <span className="bg-linear-to-r from-blue-600 to-indigo-500 bg-clip-text text-transparent">efficient and secure</span>
                <span className="text-slate-900">.</span>
              </h1>
            </Reveal>
            <Reveal onLoad delay={160}>
              <p className="mt-6 max-w-xl text-lg leading-relaxed text-pretty text-slate-600">
                CloudCostGuard reviews every change for wasteful cloud SDK usage and insecure GitHub Actions workflows. It explains
                each issue, prepares a verified fix, and opens a pull request only after you approve it.
              </p>
            </Reveal>
            <Reveal onLoad delay={240} className="mt-9">
              <RepoForm />
            </Reveal>
            <Reveal onLoad delay={320}>
              <div className="mt-6 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm text-slate-500">
                <span className="flex items-center gap-1.5"><Check className="size-4 text-blue-600" /> No account required</span>
                <span className="flex items-center gap-1.5"><Check className="size-4 text-blue-600" /> Secrets redacted before AI</span>
                <span className="flex items-center gap-1.5"><Check className="size-4 text-blue-600" /> You approve every change</span>
              </div>
            </Reveal>
          </div>
          <Reveal onLoad delay={200}>
            <HeroDemo />
          </Reveal>
        </div>
      </section>

      {/* ---------------- works with */}
      <section className="border-y border-slate-200 bg-slate-50/60">
        <div className="mx-auto flex max-w-6xl flex-col items-center gap-4 px-6 py-7 md:flex-row md:gap-10">
          <span className="shrink-0 text-xs font-semibold tracking-wider text-slate-400 uppercase">Built for your stack</span>
          <div className="flex flex-wrap items-center justify-center gap-x-8 gap-y-2 text-sm font-medium text-slate-500 md:justify-start">
            {STACK.map((x) => <span key={x}>{x}</span>)}
          </div>
        </div>
      </section>

      {/* ---------------- problems */}
      <section id="problems" className="scroll-mt-20 pt-24 pb-20">
        <div className="mx-auto max-w-6xl px-6">
          <SectionTitle eyebrow="What it finds" title="The issues code review misses.">
            Three kinds of problems that quietly raise your cloud bill or put your repository at risk.
          </SectionTitle>
          <div className="mt-12 grid grid-cols-1 gap-6 md:grid-cols-3">
            <ProblemCard
              delay={0}
              icon={<RefreshCw />}
              tone="red"
              tag="CS-001"
              title="N+1 cloud calls"
              text="One cloud API call per item inside a loop, instead of one batched call."
              visual={<LoopVisual />}
            />
            <ProblemCard
              delay={100}
              icon={<Layers />}
              tone="amber"
              tag="CS-003"
              title="Unpaginated reads"
              text="Only the first page of results is read, so data goes missing as it grows."
              visual={<PagesVisual />}
            />
            <ProblemCard
              delay={200}
              icon={<KeyRound />}
              tone="blue"
              tag="GHA-001 … 018"
              title="Insecure CI workflows"
              text="GitHub Actions with unpinned actions, broad tokens or unsafe inputs."
              visual={<ShieldVisual />}
            />
          </div>
        </div>
      </section>

      {/* ---------------- how it works */}
      <section id="how" className="scroll-mt-20 bg-slate-50/70 py-20">
        <div className="mx-auto max-w-6xl px-6">
          <SectionTitle eyebrow="How it works" title="From scan to pull request in three steps.">
            Paste a GitHub link or upload files. Nothing is committed until you approve.
          </SectionTitle>
          <WorkflowDemo />
        </div>
      </section>

      {/* ---------------- features */}
      <section id="features" className="scroll-mt-20 py-28">
        <div className="mx-auto max-w-6xl px-6">
          <SectionTitle eyebrow="Features" title="One tool, wherever your code is written.">
            Run it on the web, from the terminal, as a CI gate, or inside your coding agent. The same rules and the same results
            everywhere.
          </SectionTitle>
          <div className="mt-16 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {[
              { icon: <Bot />, title: "AI Agent explanations", text: "Each finding is explained with its source, the recommended fix and the measured accuracy behind it." },
              { icon: <Wrench />, title: "Verified auto-fix", text: "AI fixes for application code and exact edits for workflows, each re-scanned and presented as a diff." },
              { icon: <ShieldCheck />, title: "GitHub Actions guardrails", text: "18 rules based on GitHub's security hardening guide, each with a risky and a safe example." },
              { icon: <GitCommitHorizontal />, title: "Pre-commit and CI gates", text: "Block error-level issues before they merge, with documented waivers for justified exceptions." },
              { icon: <Plug />, title: "MCP for coding agents", text: "Cursor, Claude Code and other agents can scan code and verify fixes as they write it." },
              { icon: <MessageSquare />, title: "Built-in assistant", text: "Ask questions about any finding. Answers come from the same analysis shown on the page." },
            ].map((f, i) => (
              <Reveal key={f.title} delay={(i % 3) * 90}>
                <div className="group relative h-full overflow-hidden rounded-xl border border-slate-200 bg-white p-6 transition duration-300 hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-[0_20px_44px_-24px_rgba(15,23,42,0.28)]">
                  <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-linear-to-r from-transparent via-blue-500/0 to-transparent transition duration-500 group-hover:via-blue-500/60" />
                  <div className="grid size-10 place-items-center rounded-lg border border-slate-200 bg-slate-50 text-blue-600 transition duration-300 group-hover:border-blue-200 group-hover:bg-blue-50 [&_svg]:size-5">
                    {f.icon}
                  </div>
                  <h3 className="mt-5 font-semibold tracking-tight">{f.title}</h3>
                  <p className="mt-1.5 text-[15px] leading-relaxed text-slate-600">{f.text}</p>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* ---------------- numbers */}
      <section className="py-8">
        <div className="mx-auto max-w-6xl px-6">
          <Reveal>
            <div className="relative overflow-hidden rounded-2xl bg-slate-950 px-8 py-14 text-white sm:px-14">
              <div className="lp-grid-light pointer-events-none absolute inset-0 opacity-20" />
              <div className="pointer-events-none absolute -top-24 -right-24 size-80 rounded-full bg-blue-600/25 blur-3xl" />
              <div className="relative flex flex-wrap items-end justify-between gap-4">
                <div>
                  <p className="text-xs font-semibold tracking-wider text-blue-400 uppercase">Results</p>
                  <h2 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">Measured on real code. Not promised.</h2>
                </div>
                <p className="max-w-sm text-sm text-slate-400">Every figure comes from recorded runs on public repositories and benchmark tasks.</p>
              </div>
              <div className="relative mt-12 grid grid-cols-1 gap-10 border-t border-white/10 pt-10 sm:grid-cols-2 lg:grid-cols-4">
                <Stat value={<CountUp to={18} />} label="GitHub Actions guardrail rules" />
                <Stat value={<CountUp to={4} />} label="languages: Python, TypeScript, Java, C#" />
                <Stat value={<CountUp to={89.7} decimals={1} suffix="%" />} label="of 457 workflow findings on real repositories fixed automatically" />
                <Stat value={<CountUp to={92} suffix="%" />} label="of benchmark tasks still pass their tests after the AI fix" />
              </div>
            </div>
          </Reveal>
        </div>
      </section>

      {/* ---------------- final CTA */}
      <section className="relative overflow-hidden py-32">
        <div className="lp-grid pointer-events-none absolute inset-0 -z-10" />
        <div className="pointer-events-none absolute top-1/2 left-1/2 -z-10 h-[420px] w-[900px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-[radial-gradient(closest-side,rgba(37,99,235,0.10),transparent)]" />
        <div className="mx-auto flex max-w-3xl flex-col items-center px-6 text-center">
          <Reveal>
            <h2 className="text-4xl font-semibold tracking-[-0.02em] text-balance sm:text-5xl">Find out what your code is costing you.</h2>
          </Reveal>
          <Reveal delay={100}>
            <p className="mt-5 text-lg text-slate-600">Paste a public GitHub repository and get your first findings in seconds. No account, no setup.</p>
          </Reveal>
          <Reveal delay={200} className="mt-10 flex w-full justify-center">
            <RepoForm size="md" />
          </Reveal>
          <Reveal delay={260}>
            <Link to="/scan" className="mt-4 inline-flex items-center gap-1 text-sm font-medium text-blue-600 hover:text-blue-700">
              Or try it with sample code <ArrowRight className="size-3.5" />
            </Link>
          </Reveal>
        </div>
      </section>

      {/* ---------------- footer */}
      <footer className="border-t border-slate-200 bg-slate-50/60">
        <div className="mx-auto grid max-w-6xl grid-cols-1 gap-10 px-6 py-14 sm:grid-cols-2 lg:grid-cols-[2fr_1fr_1fr]">
          <div>
            <span className="flex items-center gap-2.5 font-semibold tracking-tight">
              <span className="grid size-7 place-items-center rounded-md bg-blue-600 text-white"><ShieldCheck className="size-4" /></span>
              CloudCostGuard
            </span>
            <p className="mt-3 max-w-xs text-sm leading-relaxed text-slate-500">
              Cost-aware, security-first code review for cloud applications and CI pipelines. Every change approved by you.
            </p>
          </div>
          <FooterCol title="Product" links={[["Scan", "/scan"], ["Rules", "/rules"], ["Guardrails", "/rules?tab=guardrails"], ["History", "/history"]]} />
          <FooterCol title="Learn" links={[["What it finds", "#problems"], ["How it works", "#how"], ["Features", "#features"]]} />
        </div>
        <div className="border-t border-slate-200">
          <div className="mx-auto flex max-w-6xl flex-col justify-between gap-2 px-6 py-5 text-xs text-slate-400 sm:flex-row">
            <span>© {new Date().getFullYear()} CloudCostGuard</span>
            <span>No dollar savings are promised: effects depend on your workload.</span>
          </div>
        </div>
      </footer>
    </div>
  );
}

// ---------------------------------------------------------------- pieces

function FooterCol({ title, links }: { title: string; links: [string, string][] }) {
  return (
    <div>
      <p className="text-xs font-semibold tracking-wider text-slate-900 uppercase">{title}</p>
      <ul className="mt-4 space-y-2.5 text-sm">
        {links.map(([label, to]) => (
          <li key={label}>
            {to.startsWith("#") ? (
              <a href={to} className="text-slate-500 transition hover:text-slate-900">{label}</a>
            ) : (
              <Link to={to} className="text-slate-500 transition hover:text-slate-900">{label}</Link>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function SectionTitle({ eyebrow, title, children }: { eyebrow: string; title: string; children: ReactNode }) {
  return (
    <div className="mx-auto max-w-2xl text-center">
      <Reveal>
        <p className="text-xs font-semibold tracking-wider text-blue-600 uppercase">{eyebrow}</p>
      </Reveal>
      <Reveal delay={80}>
        <h2 className="mt-3 text-3xl font-semibold tracking-[-0.02em] text-balance text-slate-900 sm:text-[2.6rem] sm:leading-tight">{title}</h2>
      </Reveal>
      <Reveal delay={160}>
        <p className="mt-4 text-lg leading-relaxed text-slate-600">{children}</p>
      </Reveal>
    </div>
  );
}

const TONES = {
  red: "bg-red-50 text-red-600",
  amber: "bg-amber-50 text-amber-600",
  blue: "bg-blue-50 text-blue-600",
} as const;

function ProblemCard({ icon, tone, tag, title, text, visual, delay }: {
  icon: ReactNode; tone: keyof typeof TONES; tag: string; title: string; text: string; visual: ReactNode; delay: number;
}) {
  return (
    <Reveal delay={delay}>
      <div className="group flex h-full flex-col overflow-hidden rounded-xl border border-slate-200 bg-white transition duration-300 hover:border-slate-300 hover:shadow-[0_16px_40px_-24px_rgba(15,23,42,0.25)]">
        <div className="relative h-40 overflow-hidden border-b border-slate-100 bg-slate-50/70">{visual}</div>
        <div className="flex flex-1 flex-col p-6">
          <div className="flex items-center gap-3">
            <span className={cn("grid size-9 place-items-center rounded-lg [&_svg]:size-[18px]", TONES[tone])}>{icon}</span>
            <span className="font-mono text-xs font-semibold text-slate-400">{tag}</span>
          </div>
          <h3 className="mt-4 text-lg font-semibold tracking-tight">{title}</h3>
          <p className="mt-1.5 leading-relaxed text-slate-600">{text}</p>
        </div>
      </div>
    </Reveal>
  );
}

/** Many small calls racing to the cloud vs one batch. */
function LoopVisual() {
  return (
    <div className="absolute inset-0 flex items-center justify-between px-8">
      <div className="space-y-1.5">
        {[0, 1, 2, 3, 4].map((i) => (
          <div key={i} className="h-2 w-14 rounded-full bg-slate-200" />
        ))}
      </div>
      <div className="relative h-24 flex-1">
        {[0, 1, 2, 3, 4].map((i) => (
          <span key={i} className="lp-packet absolute left-0 size-2 rounded-full bg-red-400" style={{ top: `${12 + i * 18}%`, animationDelay: `${i * 0.28}s` }} />
        ))}
      </div>
      <div className="grid size-14 place-items-center rounded-2xl border border-slate-200 bg-white text-[10px] font-semibold text-slate-500 shadow-sm">
        API
      </div>
    </div>
  );
}

/** Page 1 is read, the rest fade away. */
function PagesVisual() {
  return (
    <div className="absolute inset-0 flex items-center justify-center gap-3">
      {[0, 1, 2, 3].map((i) => (
        <div
          key={i}
          className={cn("flex h-24 w-16 flex-col gap-1.5 rounded-lg border bg-white p-2 shadow-sm", i === 0 ? "border-amber-300" : "lp-fade-page border-slate-200")}
          style={{ animationDelay: `${i * 0.35}s` }}
        >
          <span className="text-[9px] font-semibold text-slate-400">p{i + 1}</span>
          {[0, 1, 2, 3].map((j) => (
            <span key={j} className={cn("h-1.5 rounded-full", i === 0 ? "bg-amber-200" : "bg-slate-200")} />
          ))}
        </div>
      ))}
    </div>
  );
}

/** A shield scanning workflow lines. */
function ShieldVisual() {
  return (
    <div className="absolute inset-0 flex items-center justify-center">
      <div className="relative w-56 space-y-2 rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
        {["uses: actions/checkout@v4", "permissions: write-all", "run: echo ${{ title }}"].map((t, i) => (
          <div key={t} className="flex items-center gap-2 font-mono text-[10px] text-slate-500">
            <span className="lp-tick grid size-3.5 shrink-0 place-items-center rounded-full bg-red-100 text-red-500" style={{ animationDelay: `${i * 0.5}s` }}>!</span>
            <span className="truncate">{t}</span>
          </div>
        ))}
        <span className="lp-scan absolute inset-x-0 top-0 h-6 bg-gradient-to-b from-blue-400/0 via-blue-400/20 to-blue-400/0" />
      </div>
    </div>
  );
}

function Stat({ value, label }: { value: ReactNode; label: string }) {
  return (
    <div>
      <p className="text-5xl font-semibold tracking-tight">{value}</p>
      <p className="mt-2 text-sm leading-snug text-slate-400">{label}</p>
    </div>
  );
}
