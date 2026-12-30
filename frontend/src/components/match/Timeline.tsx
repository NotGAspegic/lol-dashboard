"use client";

import {useState} from "react";
import Link from "next/link";
import {useQuery} from "@tanstack/react-query";
import {ChevronLeft, ChevronRight, ExternalLink} from "lucide-react";
import api, {getMatches} from "@/lib/api";
import {useChampionCatalog} from "@/lib/useChampionCatalog";
import ChampionIconClient from "@/components/ui/ChampionIconClient";

const labels={total_gold:"Gold",xp:"Experience",cs:"CS",level:"Level"};
type Metric=keyof typeof labels;
type TimelineData={
  players:{slot:number;champion:number;role:string;team:number;puuid:string}[];
  frames:{minute:number;stats:Record<string, Record<Metric,number>>}[];
};

export function ProfileTimeline({puuid}:{puuid:string}) {
  const [selected,setSelected]=useState(0);
  const {data:catalog}=useChampionCatalog();
  const {data,isLoading,isError}=useQuery({queryKey:["matches",puuid],queryFn:()=>getMatches(puuid,20,0)});
  if(isLoading) return <p>Loading matches…</p>;
  if(isError || !data?.length) return <p>{isError?"Couldn’t load matches.":"No tracked matches yet."}</p>;
  const game=data.find(m=>m.gameId===selected) ?? data[0];
  return <section className="lab-card">
    <div className="lab-heading"><h2>Match timeline</h2>
      <select aria-label="Choose match" value={game.gameId} onChange={e=>setSelected(Number(e.target.value))}>
        {data.map(m=><option key={m.gameId} value={m.gameId}>
          {m.win?"Win":"Loss"} · {catalog?.names[m.championId] || "#"+m.championId} · {m.kills}/{m.deaths}/{m.assists} · {new Date(m.gameStartTimestamp).toLocaleDateString()}
        </option>)}
      </select>
      <Link href={`/match/${game.gameId}?puuid=${puuid}`} className="text-sm text-primary flex items-center gap-2">Scoreboard <ExternalLink size={14}/></Link>
    </div>
    <Timeline key={game.gameId} gameId={game.gameId} puuid={puuid}/>
  </section>;
}

export default function Timeline({gameId,puuid,minute,onMinute}:{
  gameId:number;puuid?:string;minute?:number;onMinute?:(minute:number)=>void
}) {
  const [metric,setMetric]=useState<Metric>("total_gold");
  const [index,selectIndex]=useState<number|null>(null);
  const {data:catalog}=useChampionCatalog();
  const {data,isLoading,isError}=useQuery({
    queryKey:["timeline",gameId],staleTime:3600000,
    queryFn:async ()=>(await api.get<TimelineData>(`/matches/${gameId}/timeline`)).data,
  });
  if(isLoading) return <div className="animate-pulse h-52" role="status">Loading minute snapshots…</div>;
  if(isError || !data?.frames.length) return <p>{isError?"Couldn’t load this timeline.":"No snapshots stored for this game."}</p>;
  const last=data.frames.length-1;
  const requested=minute===undefined ? -1 : data.frames.findIndex(frame=>frame.minute>=minute);
  const i=minute===undefined ? Math.min(index??last,last) : requested<0 ? last : requested;
  const frame=data.frames[i];
  function setIndex(next:number) {
    selectIndex(next);
    if(data?.frames[next]) onMinute?.(data.frames[next].minute);
  }
  const max=Math.max(1,...Object.values(frame.stats).map(stats=>stats[metric]));
  return <div className="game-scrub">
    <div className="lab-heading">
      <div className="lab-switch">{(Object.keys(labels) as Metric[]).map(k=><button key={k} aria-pressed={metric===k} onClick={()=>setMetric(k)}>{labels[k]}</button>)}</div>
      <div className="stepper">
        <button aria-label="Previous minute" disabled={!i} onClick={()=>setIndex(i-1)}><ChevronLeft size={18}/></button>
        <b>Minute {frame.minute}</b>
        <button aria-label="Next minute" disabled={i===last} onClick={()=>setIndex(i+1)}><ChevronRight size={18}/></button>
      </div>
    </div>
    <input type="range" min={0} max={last} value={i} aria-label="Match minute" aria-valuetext={"Minute "+frame.minute} onChange={e=>setIndex(Number(e.target.value))}/>
    <div className="team-columns">{[100,200].map(team=>{
      const players=data.players.filter(p=>p.team===team);
      const full=players.every(p=>frame.stats[p.slot]);
      const total=players.reduce((n,p)=>n+(frame.stats[p.slot]?.[metric]??0),0);
      return <div key={team} className={team===100?"blue-side":"red-side"}>
        <h3>{team===100?"Blue":"Red"} side <b>{full?total.toLocaleString("en-US"):"—"}</b></h3>
        {players.map(p=>{
          const value=frame.stats[p.slot]?.[metric];
          return <div key={p.slot} className="timeline-row">
            <ChampionIconClient championId={p.champion} size={29}/>
            <div><span>{catalog?.names[p.champion] || "#"+p.champion}{puuid===p.puuid && <em> You</em>}</span>
              <i style={{width:((value??0)/max*100)+"%"}}/></div>
            <b>{value?.toLocaleString("en-US")??"—"}</b>
          </div>;
        })}
      </div>;
    })}</div>
  </div>;
}
