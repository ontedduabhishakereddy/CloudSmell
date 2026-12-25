import { CodeView } from "@/components/code-view";

export function DiffView({ diff }: { diff: string }) {
  return (
    <CodeView
      code={diff}
      lang="diff"
      annotate={false}
      showLineNumbers={false}
      className="max-h-[600px]"
      lineClassName={(line) =>
        line.startsWith("+") && !line.startsWith("+++")
          ? "bg-success-soft border-success"
          : line.startsWith("-") && !line.startsWith("---")
            ? "bg-danger-soft border-danger"
            : line.startsWith("@@")
              ? "bg-primary-soft/50 text-muted-foreground"
              : undefined
      }
    />
  );
}
