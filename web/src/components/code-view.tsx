import { useEffect, useMemo, useRef, useState } from "react";
import type { ThemedToken } from "shiki/core";
import { Link } from "react-router";
import type { Finding } from "@/lib/api";
import { tokenize, type CodeLang } from "@/lib/highlight";
import { cn } from "@/lib/utils";
import { SeverityIcon } from "./severity";

interface CodeViewProps {
  code: string;
  findings?: Finding[];
  activeLine?: number | null;
  className?: string;
  /** Show the finding message under each flagged line. */
  annotate?: boolean;
  wrap?: boolean;
  lang?: CodeLang;
  /** Extra classes per line (1-based), e.g. for diff colouring. */
  lineClassName?: (line: string, n: number) => string | undefined;
  showLineNumbers?: boolean;
}

export function CodeView({
  code,
  findings = [],
  activeLine,
  className,
  annotate = true,
  wrap = false,
  lang = "python",
  lineClassName,
  showLineNumbers = true,
}: CodeViewProps) {
  const [tokens, setTokens] = useState<ThemedToken[][] | null>(null);
  const lineRefs = useRef<Map<number, HTMLDivElement>>(new Map());
  const scroller = useRef<HTMLDivElement>(null);
  const source = code.replace(/\n$/, "");

  useEffect(() => {
    let cancelled = false;
    setTokens(null);
    tokenize(source, lang)
      .then((t) => !cancelled && setTokens(t))
      .catch(() => !cancelled && setTokens(null));
    return () => {
      cancelled = true;
    };
  }, [source, lang]);

  const byLine = useMemo(() => {
    const m = new Map<number, Finding[]>();
    for (const f of findings) m.set(f.line, [...(m.get(f.line) ?? []), f]);
    return m;
  }, [findings]);

  useEffect(() => {
    if (activeLine == null) return;
    // Scroll only the code panel (scrollIntoView would also scroll the page).
    const el = lineRefs.current.get(activeLine);
    const box = scroller.current;
    if (el && box) box.scrollTo({ top: Math.max(0, el.offsetTop - box.clientHeight / 3), behavior: "smooth" });
  }, [activeLine]);

  const plainLines = source.split("\n");
  const gutterWidth = `${String(plainLines.length).length + 1}ch`;

  return (
    <div ref={scroller} className={cn("relative overflow-auto bg-code-bg font-mono text-[12.5px] leading-[1.7]", className)}>
      <div className="min-w-fit py-3">
        {plainLines.map((plain, i) => {
          const n = i + 1;
          const lineFindings = byLine.get(n);
          const worst = lineFindings?.some((f) => f.severity === "error") ? "error" : lineFindings ? "warning" : null;
          return (
            <div key={n}>
              <div
                ref={(el) => {
                  if (el) lineRefs.current.set(n, el);
                  else lineRefs.current.delete(n);
                }}
                data-line={n}
                className={cn(
                  "group flex border-l-2 border-transparent pr-4",
                  worst === "error" && "border-danger bg-[var(--code-line-error)]",
                  worst === "warning" && "border-warning bg-[var(--code-line-warning)]",
                  activeLine === n && "ring-1 ring-inset ring-primary/60",
                  !showLineNumbers && "pl-4",
                  lineClassName?.(plain, n),
                )}
              >
                {showLineNumbers && (
                  <span
                    className={cn(
                      "sticky left-0 shrink-0 select-none pr-4 pl-3 text-right text-muted-foreground/60",
                      worst === "error" ? "bg-[var(--code-line-error)] text-danger" : worst === "warning" ? "bg-[var(--code-line-warning)] text-warning" : "bg-code-bg",
                    )}
                    style={{ width: `calc(${gutterWidth} + 1.75rem)` }}
                    aria-hidden
                  >
                    {n}
                  </span>
                )}
                <code className={cn(wrap ? "whitespace-pre-wrap break-all" : "whitespace-pre")}>
                  {tokens?.[i]
                    ? tokens[i].map((t, j) => (
                        <span key={j} className="tok" style={t.htmlStyle as React.CSSProperties}>
                          {t.content}
                        </span>
                      ))
                    : plain || " "}
                  {tokens?.[i]?.length === 0 && " "}
                </code>
              </div>
              {annotate &&
                lineFindings?.map((f, k) => (
                  <div
                    key={k}
                    className={cn(
                      "flex items-start gap-2 border-l-2 py-1 pr-4 font-sans text-xs",
                      f.severity === "error" ? "border-danger bg-danger-soft" : "border-warning bg-warning-soft",
                    )}
                    style={{ paddingLeft: `calc(${gutterWidth} + 1.75rem)` }}
                  >
                    <SeverityIcon severity={f.severity} className={cn("mt-px size-3.5 shrink-0", f.severity === "error" ? "text-danger" : "text-warning")} />
                    <span>
                      <Link to={`/rules/${f.rule_id}`} className="font-semibold hover:underline">
                        {f.rule_id}
                      </Link>{" "}
                      <span className="text-foreground/80">{f.message}</span>
                    </span>
                  </div>
                ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}
