import type { HighlighterCore, ThemedToken } from "shiki/core";

export type CodeLang = "python" | "typescript" | "tsx" | "java" | "csharp" | "yaml" | "shellscript" | "json" | "diff";

/** Highlighting language for a scanned source file. */
export function langForPath(path: string): CodeLang {
  if (path.endsWith(".tsx")) return "tsx";
  if (/\.(ts|mts|cts)$/.test(path)) return "typescript";
  if (path.endsWith(".java")) return "java";
  if (path.endsWith(".cs")) return "csharp";
  return "python";
}

let highlighter: Promise<HighlighterCore> | null = null;

function getHighlighter() {
  highlighter ??= (async () => {
    const [{ createHighlighterCore }, { createJavaScriptRegexEngine }] = await Promise.all([
      import("shiki/core"),
      import("shiki/engine/javascript"),
    ]);
    return createHighlighterCore({
      themes: [import("@shikijs/themes/github-light"), import("@shikijs/themes/github-dark")],
      langs: [
        import("@shikijs/langs/python"),
        import("@shikijs/langs/typescript"),
        import("@shikijs/langs/tsx"),
        import("@shikijs/langs/java"),
        import("@shikijs/langs/csharp"),
        import("@shikijs/langs/yaml"),
        import("@shikijs/langs/shellscript"),
        import("@shikijs/langs/json"),
        import("@shikijs/langs/diff"),
      ],
      engine: createJavaScriptRegexEngine(),
    });
  })();
  return highlighter;
}

/** Source → lines of tokens with light/dark colours as CSS variables. */
export async function tokenize(code: string, lang: CodeLang = "python"): Promise<ThemedToken[][]> {
  const h = await getHighlighter();
  return h.codeToTokens(code, {
    lang,
    themes: { light: "github-light", dark: "github-dark" },
    defaultColor: false,
  }).tokens;
}
