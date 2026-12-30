"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowDownRight, ArrowUpRight, Medal } from "lucide-react";
import api from "@/lib/api";
import { useChampionCatalog } from "@/lib/useChampionCatalog";
import ChampionIconClient from "@/components/ui/ChampionIconClient";

const metrics = [
  ["kda","KDA",2], ["gold","Gold / min",0], ["cs","CS / min",2],
  ["vision","Vision / min",2], ["participation","Kill participation",1], ["wins","Win rate",1],
] as const;
type Metric = typeof metrics[number][0];
type Cohort = Record<Metric, number | null> & {games:number; players:number; role:string; tier:string|null};
type Data = {self:Cohort|null; peers:Cohort|null; phases:{minute:number; games:number; lead_per_min:number}[]};
type MasteryData = {available:boolean; champions:{champion:number; level:number; points:number}[]};

export function Mastery({puuid}:{puuid:string}) {
  const {data:catalog} = useChampionCatalog();
  const {data,isLoading,refetch} = useQuery({
    queryKey:["mastery",puuid], staleTime: 600_000,
    queryFn:async () => (await api.get<MasteryData>(`/summoners/${puuid}/mastery`)).data,
  });
  return <section className="lab-card">
    <h2><Medal size={18}/> Champion mastery</h2>
    <p>Riot mastery points across all modes</p>
    {isLoading ? <p role="status">Loading mastery from Riot…</p> :
      !data?.available ? <p>Mastery is temporarily unavailable. <button className="text-primary" onClick={()=>refetch()}>Retry</button></p> :
      !data.champions.length ? <p>No mastery records yet.</p> :
      <div className="masteries">{data.champions.map(m=><div key={m.champion}>
        <ChampionIconClient championId={m.champion} size={44}/>
        <div><b>{catalog?.names[m.champion] ?? "#"+m.champion}</b><small>Level {m.level} · {m.points.toLocaleString("en-US")} pts</small></div>
      </div>)}</div>}
  </section>;
}

export default function Insights({puuid}:{puuid:string}) {
  const {data,isLoading,isError} = useQuery({
    queryKey:["insights",puuid], staleTime:120_000,
    queryFn:async () => (await api.get<Data>(`/summoners/${puuid}/insights`)).data,
  });
  if(isLoading) return <div className="lab-card animate-pulse h-56" aria-label="Loading insights"/>;
  if(isError) return <p>Couldn’t load player insights.</p>;
  const me=data?.self, peer=data?.peers;
  if(!me) return <div className="lab-card">Insights need a tracked Solo/Duo game lasting at least five minutes.</div>;
  const comparable=peer && peer.players>=2 && me.games>=3;
  const differences=metrics.flatMap(([key,name,digits])=>{
    const value=me[key], other=peer?.[key];
    if(value==null || !other) return [];
    return [{name,value,other,digits,delta:(value/other-1)*100,unit:key==="wins"||key==="participation"?"%":""}];
  });
  const ordered=differences.filter(d=>d.name!=="Win rate").sort((a,b)=>b.delta-a.delta);
  const high=ordered[0], low=ordered.at(-1);
  return <div className="insight-grid">
    <section className="lab-card">
      <h2>Rank comparison</h2>
      <p className="capitalize">{me.tier?.toLowerCase() || "Unranked"} · {me.role.toLowerCase()} · {me.games} games</p>
      {comparable ? <>
        <div className="metric-list">
          <div><small>Solo / Duo</small><small>You</small><small>{peer.players} peers</small></div>
          {differences.map(d=><div key={d.name}>
            <span>{d.name}</span><b className={d.delta>=0?"positive":"negative"}>{d.value.toFixed(d.digits)}{d.unit}</b>
            <span>{d.other.toFixed(d.digits)}{d.unit}</span>
          </div>)}
        </div>
        <p>Peer averages across {peer.games} tracked games in your main role and latest tier. Excludes you.</p>
      </> : <p>Comparison needs a Solo/Duo tier, three games and two tracked peers in the same role.</p>}
    </section>
    <section className="lab-card">
      <h2>Gold by phase</h2>
      <p>Change in gold lead per minute vs. your lane opponent, up to 20 recent Solo/Duo games.</p>
      <div className="phase-grid">{["Early","Mid","Late"].map((label,i)=>{
        const phase=data.phases.find(p=>p.minute===[0,14,25][i]);
        const n=phase?.lead_per_min;
        return <div key={label}>
          <small>{label} · {["0–14","14–25","25+"][i]}m</small>
          <strong className={n==null?"":n>=0?"positive":"negative"}>{n==null?"—":(n>0?"+":"")+n.toFixed(1)}</strong>
          <small>{phase?.games ?? 0} games</small>
        </div>;
      })}</div>
      {comparable && <div className="notes">
        {high && high.delta>0 && <div><ArrowUpRight size={18} className="positive"/><span><b>Strength</b> {high.name} is {high.delta.toFixed(1)}% above peers.</span></div>}
        {low && low.delta<0 && <div><ArrowDownRight size={18} className="negative"/><span><b>Room to improve</b> {low.name} is {Math.abs(low.delta).toFixed(1)}% below peers.</span></div>}
      </div>}
      {me.games<10 && <p>Small sample. These estimates can shift quickly.</p>}
    </section>
  </div>;
}
