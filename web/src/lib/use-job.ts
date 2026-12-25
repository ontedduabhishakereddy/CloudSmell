import { useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { benchApi, type Job } from "./api";
import { safeStorage } from "./utils";

const store = safeStorage("session");

/** Poll a job until it finishes. */
export function useJob<T>(id: string | null) {
  return useQuery({
    queryKey: ["job", id],
    queryFn: () => benchApi.job<T>(id!),
    enabled: !!id,
    refetchInterval: (q) => {
      const s = (q.state.data as Job<T> | undefined)?.status;
      return s === "done" || s === "failed" ? false : 800;
    },
    retry: false,
    staleTime: 0,
  });
}

/** A job id remembered for this browser tab, so results survive navigation. */
export function usePersistentJobId(key: string) {
  const storageKey = `ccg-job-${key}`;
  const [id, setId] = useState<string | null>(() => store.get(storageKey));
  const set = useCallback(
    (next: string | null) => {
      setId(next);
      store.set(storageKey, next);
    },
    [storageKey],
  );
  return [id, set] as const;
}
