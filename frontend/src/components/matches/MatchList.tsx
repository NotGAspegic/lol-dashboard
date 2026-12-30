"use client";

import { useState } from "react";
import { SlidersHorizontal, X } from "lucide-react";
import { useChampionCatalog } from "@/lib/useChampionCatalog";
import { championPool, filterGames, pct, roleNames, type Filters, type Game } from "../profile/history";
import s from "../profile/History.module.css";
import MatchRow from "./MatchRow";

const step = 10;

export default function MatchList({puuid,games,filters,change}:{
  puuid:string;games:Game[];filters:Filters;change:(f:Filters)=>void;
}) {
  const {data} = useChampionCatalog();
  const [limit,setLimit] = useState(step);
  const filtered = filterGames(games,filters);
  const wins = filtered.filter(g=>g.win).length;
  const roles = [...new Set(games.map(g=>g.individualPosition).filter(Boolean))];
  const patches = [...new Set(games.map(g=>g.patch))];
  const name = (id:number)=>data?.names[id] || "#"+id;
  const champions = championPool(games).sort((a,b)=>name(a.id).localeCompare(name(b.id)));
  const applied = Object.values(filters).some(Boolean);
  return <section className={s.card} id="profile-matches">
    <div className={s.heading}><h2><SlidersHorizontal/> Match history</h2>
      {applied && <button className={s.reset} onClick={()=>change({})}><X size={14}/> Reset filters</button>}
    </div>
    <div className={s.filters}>
      <select aria-label="Champion" value={filters.champion??""}
        onChange={e=>change({...filters,champion:Number(e.target.value)||undefined})}>
        <option value="">All champions</option>
        {champions.map(c=><option key={c.id} value={c.id}>{name(c.id)} ({c.games})</option>)}
      </select>
      <select aria-label="Role" value={filters.role??""} onChange={e=>change({...filters,role:e.target.value})}>
        <option value="">All roles</option>
        {roles.map(r=><option key={r} value={r}>{roleNames[r]||r}</option>)}
      </select>
      <select aria-label="Patch" value={filters.patch??""} onChange={e=>change({...filters,patch:e.target.value})}>
        <option value="">All patches</option>
        {patches.map(p=><option key={p}>{p}</option>)}
      </select>
      <select aria-label="Result" value={filters.result??""} onChange={e=>change({...filters,result:e.target.value})}>
        <option value="">All results</option><option value="win">Wins</option><option value="loss">Losses</option>
      </select>
    </div>
    <div className={s.results} aria-live="polite">
      <span>{filtered.length} of {games.length} games</span>
      <span className={s.good}>{wins}W</span><span className={s.bad}>{filtered.length-wins}L</span>
      {filtered.length>0 && <strong>{pct(wins,filtered.length)} WR</strong>}
      {filters.date && <button className={s.reset} onClick={()=>change({...filters,date:undefined})}>
        {filters.date} <X size={14}/></button>}
    </div>
    <div className="flex flex-col gap-2">
      {filtered.slice(0,limit).map(g=><MatchRow key={g.gameId} match={g} puuid={puuid}/>)}
      {!filtered.length && <p>No games match these filters. Try removing a filter.</p>}
      {limit<filtered.length && <button className={s.more} onClick={()=>setLimit(limit+step)}>
        Show {Math.min(step,filtered.length-limit)} more games</button>}
    </div>
  </section>;
}
