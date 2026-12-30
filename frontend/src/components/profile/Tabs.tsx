"use client";

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { Crosshair } from "lucide-react";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import api from "@/lib/api";
import { Calendar, PoolCard, TimeReport } from "./Activity";
import { Encounters, Records } from "./Career";
import type { History, Filters } from "./history";
import s from "./History.module.css";
import Insights, {Mastery} from "./Insights";
import {ProfileTimeline} from "@/components/match/Timeline";
import MatchList from "@/components/matches/MatchList";
import ChampionStatsTable from "@/components/stats/ChampionStatsTable";
import KDATrendChart from "@/components/charts/KDATrendChart";
import WinRateChart from "@/components/charts/WinRateChart";
import PlaystyleRadar from "@/components/charts/PlaystyleRadar";

const PerformanceScatter = dynamic(() => import("@/components/charts/PerformanceScatter"));
const DamageGoldChart = dynamic(() => import("@/components/charts/DamageGoldChart"));
const GoldCurveChart = dynamic(() => import("@/components/charts/GoldCurveChart"));
const VisionImpactChart = dynamic(() => import("@/components/charts/VisionImpactChart"));
const MatchupMatrix = dynamic(() => import("@/components/stats/MatchupMatrix"));

const RankedOverview = dynamic(() => import("./RankedOverview"));
const Coach = dynamic(() => import("./coach/Coach"), {
  loading: () => <div className={s.loading} role="status">Loading Farsight Coach…</div>,
});
const TABS = ["Overview", "Coach", "Ranked", "Champions", "Records", "Performance", "Timeline"] as const;
type Tab = (typeof TABS)[number];

export default function Tabs({ puuid, preview = false }: { puuid: string; preview?: boolean }) {
  const tabName = useSearchParams().get("tab");
  const tabs = TABS.filter(tab => !preview || tab !== "Ranked");
  const active = tabs.find(tab=>tab.toLowerCase()===tabName) ?? "Overview";
  function setActive(tab:Tab) {
    const url = new URL(window.location.href);
    if (tab==="Overview") url.searchParams.delete("tab");
    else url.searchParams.set("tab", tab.toLowerCase());
    window.history.replaceState(null, "", url);
  }
  const [filters,setFilters] = useState<Filters>({});
  const {data,isLoading,isError,refetch} = useQuery({
    queryKey:["profile-history",puuid],
    queryFn:async ()=>(await api.get<History>("/summoners/"+encodeURIComponent(puuid)+"/profile-history")).data,
    staleTime:120000,
  });
  const games = data?.games;
  const pending = isError ? <div className={s.card} role="alert">Couldn’t load tracked history. <button className={s.reset} onClick={()=>refetch()}>Retry</button></div>
    : isLoading ? <div role="status" className={s.loading}>Loading ranked activity…</div>
    : !games?.length ? <div className={s.card}>No tracked Solo/Duo games yet.</div> : null;

  return (
    <div className="flex flex-col gap-6">
      {/* Tab bar */}
      <div className="player-tabs">
        {tabs.map((tab) => (
          <button
            key={tab}
            aria-pressed={active === tab}
            onClick={() => setActive(tab)}
            className={`px-4 py-2 text-sm font-mono transition-colors border-b-2 -mb-px ${
              active === tab
                ? "border-primary text-primary"
                : "border-transparent text-dim hover:text-white"
            }`}
          >
            {tab==="Coach" && <Crosshair size={15} aria-hidden="true" className="inline mr-1.5 text-primary"/>}{tab}
          </button>
        ))}
      </div>

      {active === "Coach" && <Coach puuid={puuid}/>}
      {active === "Ranked" && <RankedOverview puuid={puuid} />}
      {active === "Records" && (pending ?? <Records puuid={puuid} games={games!}/>)}
      {active === "Overview" && (
        <>
        {pending ?? <>
          <div className={s.grid}>
            <Calendar games={games!} selected={filters.date} choose={date=>setFilters({...filters,date})}/>
            <PoolCard games={games!} selected={filters.champion} choose={champion=>setFilters({...filters,champion})}/>
          </div>
          <div className={s.grid}>
            <MatchList key={JSON.stringify(filters)} puuid={puuid} games={games!} filters={filters} change={setFilters}/>
            <Encounters peers={data!.peers} puuid={puuid}/>
          </div>
        </>}
        <Insights puuid={puuid}/>
        <div className="overview-grid grid grid-cols-1 lg:grid-cols-5 gap-6">
          <div className="lg:col-span-3 flex flex-col gap-6">
            <div className="flex flex-col gap-3">
              <p className="chart-label">
                KDA Trend
              </p>
              <KDATrendChart puuid={puuid} />
            </div>
          </div>
          <div className="lg:col-span-2 flex flex-col gap-6">
            <div className="flex flex-col gap-3">
              <p className="chart-label">
                Champion Stats
              </p>
              <ChampionStatsTable puuid={puuid} />
            </div>
            <div className="flex flex-col gap-3">
              <p className="chart-label">
                Win Rate by Champion
              </p>
              <WinRateChart puuid={puuid} />
            </div>
            <div className="flex flex-col gap-3">
              <p className="chart-label">
                Playstyle Fingerprint
              </p>
              <PlaystyleRadar puuid={puuid} />
            </div>
          </div>
        </div>
        </>
      )}

      {/* Champions */}
      {active === "Champions" && (
        <div className="flex flex-col gap-6">
          {pending ?? <PoolCard games={games!}/>}
          {!preview && <Mastery puuid={puuid}/>}
          <ChampionStatsTable puuid={puuid} />
          <WinRateChart puuid={puuid} />
          <div className="flex flex-col gap-3">
            <p className="chart-label">
              Matchup History
            </p>
            <MatchupMatrix puuid={puuid} />
          </div>
        </div>
      )}

      {/* Performance */}
      {active === "Performance" && (
        <div className="flex flex-col gap-3">
          {pending ?? <TimeReport games={games!}/>}
          <p className="chart-label">
            Damage vs Gold Efficiency
          </p>
          <DamageGoldChart puuid={puuid} />
          <p className="chart-label mt-5">KDA and damage share</p>
          <PerformanceScatter puuid={puuid} />
        </div>
      )}

      {/* Timeline */}
      {active === "Timeline" && (
        <div className="flex flex-col gap-8">
          <ProfileTimeline puuid={puuid}/>
          <div className="flex flex-col gap-3">
            <p className="chart-label">
              Gold Curve — Average Gold Per Minute
            </p>
            <GoldCurveChart puuid={puuid} />
          </div>

          <div className="flex flex-col gap-3">
            <p className="chart-label">
              Vision Score Impact on Win Rate
            </p>
            <VisionImpactChart puuid={puuid} />
          </div>
        </div>
      )}
    </div>
  );
}
