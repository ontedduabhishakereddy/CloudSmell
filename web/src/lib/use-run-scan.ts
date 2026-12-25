import { useMutation } from "@tanstack/react-query";
import { api, type ScanResult, type SourceFile } from "./api";
import { githubLabel } from "./review";
import { useScan } from "./scan-store";

/** Files to scan, or a GitHub repository URL to fetch and scan on the server. */
export type ScanInput = { files: SourceFile[]; label: string } | { github: string; label: string };

export function useRunScan(onDone?: () => void) {
  const { save } = useScan();
  return useMutation({
    mutationFn: async (input: ScanInput): Promise<{ result: ScanResult; files: SourceFile[]; label: string }> => {
      if ("github" in input) {
        const { files, ...result } = await api.scanGithub(input.github);
        return { result, files, label: githubLabel({ ...result, files }, input.label) };
      }
      return { result: await api.scan(input.files), files: input.files, label: input.label };
    },
    onSuccess: ({ result, files, label }) => {
      save({ label, files, result });
      onDone?.();
    },
  });
}
