import { useEffect, useRef, useState } from "react";
import { api, type Job } from "./api";

const POLL_MS = 1000;

/**
 * Poll a background job until it leaves the running state.
 *
 * Returns the latest Job snapshot (or null before the first response). Polling
 * stops automatically once status is "completed" or "failed". A stale-response
 * guard (idRef) prevents an in-flight poll from clobbering a newer one.
 */
export function useJobPolling(jobId: string | null) {
  const [job, setJob] = useState<Job | null>(null);
  const idRef = useRef(0);

  useEffect(() => {
    if (!jobId) {
      setJob(null);
      return;
    }
    const id_ = jobId; // capture non-null for the closure below
    let timer: ReturnType<typeof setTimeout> | undefined;
    const id = ++idRef.current;

    async function tick() {
      try {
        const j = await api.job(id_);
        if (id !== idRef.current) return; // superseded by a newer job
        setJob(j);
        if (j.status === "completed" || j.status === "failed") return; // stop
        timer = setTimeout(tick, POLL_MS);
      } catch {
        if (id !== idRef.current) return;
        // Transient network error: keep polling rather than dropping the job.
        timer = setTimeout(tick, POLL_MS);
      }
    }

    tick();
    return () => {
      if (timer) clearTimeout(timer);
    };
  }, [jobId]);

  return job;
}
