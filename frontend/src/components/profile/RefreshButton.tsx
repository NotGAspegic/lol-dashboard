"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, RefreshCw, Sparkles, X, Clock3 } from "lucide-react";

import styles from "./RefreshButton.module.css";
import { getTaskStatus, refreshSummoner } from "@/lib/api";

interface RefreshButtonProps {
  puuid: string;
}

type RefreshPhase =
  | "idle"
  | "queued"
  | "checking"
  | "history"
  | "background"
  | "ingesting"
  | "done"
  | "up_to_date"
  | "error";

function sleep(ms: number) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function terminalStatus(status: string) {
  return status === "SUCCESS" || status === "FAILURE";
}

interface RefreshSummary {
  inserted: number;
  refreshed: number;
  skipped: number;
  notFound: number;
  failed: number;
  remaining: number;
}

interface RefreshTaskResult {
  fanout_task_id?: string;
  not_found?: boolean;
}

interface FanoutTaskResult {
  dispatched_count?: number;
  dispatched_tasks?: Array<{ task_id?: string }>;
}

interface IngestTaskResult {
  inserted?: boolean;
  refreshed?: boolean;
  skipped?: boolean;
  not_found?: boolean;
}

const labels: Record<RefreshPhase, string> = {
  idle: "",
  queued: "Waiting for a refresh slot",
  checking: "Checking your rank with Riot",
  history: "Looking for new ranked matches",
  ingesting: "Updating match history",
  up_to_date: "Up to date",
  done: "Profile updated",
  background: "Still updating in the background",
  error: "Refresh incomplete",
};

function Elapsed({ started }: { started: number }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => {
      setSeconds(Math.floor((Date.now() - started) / 1000));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [started]);
  return <span aria-hidden="true" className={styles.elapsed}>{seconds}s</span>;
}

export default function RefreshButton({ puuid }: RefreshButtonProps) {
  const [phase, setPhase] = useState<RefreshPhase>("idle");
  const [detail, setDetail] = useState("");
  const [started, setStarted] = useState(0);
  const [progress, setProgress] = useState({ finished: 0, total: 0 });
  const loading = ["queued", "checking", "history", "ingesting"].includes(phase);
  const success = phase === "done" || phase === "up_to_date";
  const mountedRef = useRef(true);
  const router = useRouter();
  const queryClient = useQueryClient();

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  useEffect(() => {
    if (!success) return;
    const timer = window.setTimeout(() => setPhase("idle"), 6000);
    return () => window.clearTimeout(timer);
  }, [success]);

  const invalidateProfileQueries = () => {
    router.refresh();
    for (const key of [
      "insights", "ingestion-status", "kda-trend", "perf-scatter", "matches", "profile-history", "coach",
      "champion-stats", "stats-overview", "tilt-prediction", "ranked-summary",
      "playstyle", "matchups", "damage-efficiency", "vision-impact", "gold-curves",
    ]) {
      queryClient.invalidateQueries({ queryKey: [key, puuid] });
    }
  };

  const pollTask = async (taskId: string, stage: "checking" | "history") => {
    while (mountedRef.current) {
      const task = await getTaskStatus(taskId);
      if (task.status === "FAILURE") throw new Error("Task failed");
      if (task.status === "SUCCESS") return task.result;
      setPhase(stage === "checking" && task.status === "PENDING" ? "queued" : stage);
      await sleep(1500);
    }
    return null;
  };

  const handleRefresh = async () => {
    setStarted(Date.now());
    setPhase("queued");
    setDetail("");
    setProgress({ finished: 0, total: 0 });

    try {
      const accepted = await refreshSummoner(puuid);
      const profile = await pollTask(accepted.task_id, "checking") as RefreshTaskResult | null;
      if (!mountedRef.current) return;
      if (profile?.not_found) {
        setPhase("error");
        setDetail("Riot couldn’t find this player.");
        return;
      }
      if (!profile?.fanout_task_id) {
        invalidateProfileQueries();
        setPhase("done");
        return;
      }

      setPhase("history");
      const batch = await pollTask(profile.fanout_task_id, "history") as FanoutTaskResult | null;
      if (!mountedRef.current) return;
      const taskIds = (batch?.dispatched_tasks ?? [])
        .map(task => task.task_id)
        .filter((id): id is string => Boolean(id));
      const total = batch?.dispatched_count ?? taskIds.length;
      if (total === 0) {
        invalidateProfileQueries();
        setPhase("up_to_date");
        setDetail("No new ranked matches.");
        return;
      }

      setPhase("ingesting");
      setProgress({ finished: 0, total });
      const deadline = Date.now() + 45000;
      const summary: RefreshSummary = {
        inserted: 0, refreshed: 0, skipped: 0, notFound: 0, failed: 0, remaining: total,
      };
      // Count only completed tasks. Stop polling each match as soon as it finishes.
      const pending = new Set(taskIds);
      while (pending.size && mountedRef.current) {
        const results = await Promise.all([...pending].map(async id =>
          ({ id, task: await getTaskStatus(id) })
        ));
        if (!mountedRef.current) return;
        const previous = summary.remaining;
        for (const { id, task } of results) {
          if (!terminalStatus(task.status)) continue;
          pending.delete(id);
          summary.remaining--;
          const result = (task.result ?? {}) as IngestTaskResult;
          if (task.status === "FAILURE") summary.failed++;
          else if (result.not_found) summary.notFound++;
          else if (result.inserted) summary.inserted++;
          else if (result.refreshed) summary.refreshed++;
          else if (result.skipped) summary.skipped++;
        }
        setProgress({ finished: total - summary.remaining, total });
        if (!pending.size || Date.now() >= deadline) break;
        if (previous !== summary.remaining) invalidateProfileQueries();
        await sleep(2000);
      }

      if (!mountedRef.current) return;
      invalidateProfileQueries();
      setDetail([
        summary.inserted && `${summary.inserted} added`,
        summary.refreshed && `${summary.refreshed} updated`,
        summary.skipped && `${summary.skipped} already tracked`,
        summary.notFound && `${summary.notFound} unavailable`,
        summary.failed && `${summary.failed} failed`,
        summary.remaining && `${summary.remaining} pending`,
      ].filter(Boolean).join(" · "));
      setPhase(summary.failed ? "error" : summary.remaining ? "background" : "done");
    } catch (error) {
      if (!mountedRef.current) return;
      const status = (error as { response?: { status?: number } } | null)?.response?.status;
      setPhase("error");
      setDetail(status === 429
        ? "You can refresh once every five minutes."
        : "Couldn’t confirm the update. Please try again later.");
    }
  };

  return (
    <>
      <button
        type="button"
        aria-label="Refresh summoner data"
        aria-busy={loading}
        onClick={handleRefresh}
        disabled={loading}
        className={styles.trigger}
      >
        {loading ? <RefreshCw size={16} className={styles.spin}/> : success
          ? <CheckCircle2 size={17} className={styles.check}/> : <Sparkles size={16}/>}
        {loading ? "Syncing" : success ? "Synced" : "Refresh"}
      </button>
      {phase !== "idle" && (
        <div className={styles.panel} data-phase={phase}>
          {loading ? (
            <span className={styles.signal} aria-hidden="true"><i/><i/><i/><i/></span>
          ) : success ? <CheckCircle2 className={styles.check} size={19}/> :
            phase === "background" ? <Clock3 size={19}/> : <AlertCircle size={19}/>}
          <div className={styles.copy} role="status" aria-atomic="true">
            <strong key={phase}>{labels[phase]}</strong>
            {phase === "ingesting" && <span>{progress.finished} of {progress.total} checked</span>}
            {detail && <span>{detail}</span>}
          </div>
          {loading ? <Elapsed started={started}/> : (
            <button type="button" className={styles.dismiss} aria-label="Dismiss refresh status"
              onClick={() => setPhase("idle")}><X size={16}/></button>
          )}
          {loading && <div className={styles.track} aria-hidden="true">
            {phase === "ingesting" && progress.finished > 0
              ? <div className={styles.fill} style={{width: `${100*progress.finished/progress.total}%`}}/>
              : <div className={styles.sweep}/>}
          </div>}
        </div>
      )}
    </>
  );
}
