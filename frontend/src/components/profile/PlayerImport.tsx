"use client";

import {useEffect, useState} from "react";
import {LoaderCircle} from "lucide-react";
import api, {getApiErrorMessage} from "@/lib/api";

type Progress = {
  phase: "profile" | "history" | "games" | "done" | "partial" | "error" | "storage" | "missing";
  finished?: number;
  total?: number;
};

export default function PlayerImport({puuid, region}: {puuid: string; region?: string}) {
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);

  useEffect(() => {
    const key = "import:" + puuid;
    const url = "/summoners/" + encodeURIComponent(puuid) + "/import";
    if (!region && !sessionStorage.getItem(key)) return;
    let active = true;
    let timer: number;
    let failures = 0;

    function stop(reason: string) {
      sessionStorage.removeItem(key);
      setError(reason);
    }

    async function poll() {
      try {
        const {data} = await api.get<Progress>(url, {timeout: 10000});
        if (!active) return;
        failures = 0;
        if (data.phase === "storage") return stop("Import paused at the database storage cutoff.");
        if (data.phase === "missing") return stop("Riot couldn’t find this player on this server.");
        if (data.phase === "error") return stop("The import failed. Retry to check the profile.");
        if (data.phase === "partial" && !region) return stop("Some games were unavailable. Reload to see saved games.");
        if (data.phase === "done") sessionStorage.removeItem(key);
        // As soon as the profile is saved, open its canonical page and keep monitoring there.
        if (data.phase === "done" || (region && data.phase !== "profile")) {
          window.location.reload();
          return;
        }
        setMessage(data.phase === "profile" ? "Fetching profile and rank from Riot…"
          : data.phase === "history" ? "Checking recent Solo/Duo games…"
          : `Importing recent games · ${data.finished} of ${data.total} processed`);
      } catch (e) {
        if (!active) return;
        if (++failures >= 3) return stop(getApiErrorMessage(e, "Couldn’t check import progress."));
      }
      timer = window.setTimeout(poll, 3000);
    }

    async function start() {
      if (region) {
        setMessage("Starting player import…");
        try {
          const {data} = await api.post(url, null, {params: {region}, timeout: 20000});
          if (!active) return;
          if (data.status === "ready") return window.location.reload();
          sessionStorage.setItem(key, "pending");
        } catch (e) {
          if (active) stop(getApiErrorMessage(e, "Couldn’t start import."));
          return;
        }
      }
      await poll();
    }
    void start();
    return () => {active = false; window.clearTimeout(timer);};
  }, [puuid, region, attempt]);

  if (!message && !error) return null;
  return <div role="status" className="flex items-center gap-3 px-6 py-4 text-sm text-dim">
    {error ? <>{error}
      <button className="text-primary font-semibold" onClick={() => {
        if (!region) return window.location.reload();
        setError("");
        retry(n => n + 1);
      }}>{region ? "Retry" : "Reload"}</button>
    </> : <><LoaderCircle size={17} className="animate-spin text-primary"/>{message}</>}
  </div>;
}
