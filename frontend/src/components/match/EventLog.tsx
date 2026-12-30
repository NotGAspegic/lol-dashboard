import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Flag, History, ShoppingBag, Skull, Swords } from "lucide-react";
import api, { getApiErrorMessage } from "@/lib/api";
import { useChampionCatalog } from "@/lib/useChampionCatalog";
import { clock, type GameEvent, type Review } from "./review";
import s from "./Review.module.css";

const filters = {all:"All", fight:"Fights", objective:"Objectives", death:"Deaths", item:"Items"};
const icons = {fight:Swords,objective:Flag,death:Skull,item:ShoppingBag};
const words = (value:string) => value.toLowerCase().replaceAll("_"," ").replace(/^./, c=>c.toUpperCase());
const involves = (e: GameEvent, slot: number) => e.kind === "fight" ? e.actors.includes(slot)
  : e.actor === slot || (e.kind === "death" && (e.victim === slot || e.assists.includes(slot)));

export default function EventLog({id, review, minute, select, puuid}: {
  id:number; review:Review; minute:number; select:(m:number)=>void; puuid?:string;
}) {
  const {data:catalog} = useChampionCatalog();
  const client = useQueryClient();
  const [filter, setFilter] = useState<keyof typeof filters>("all");
  const [near, setNear] = useState(false);
  const [player, setPlayer] = useState(0);
  const {mutate, isPending, error} = useMutation({
    mutationFn:async ()=>(await api.post<GameEvent[]>("/matches/"+id+"/events")).data,
    onSuccess:events=>client.setQueryData<Review>(["review",id],old=>old && {...old,events}),
  });
  const events = review.events;
  const {data:items} = useQuery({
    queryKey:["review-items",catalog?.patch], enabled:!!catalog && !!events?.some(e=>e.kind==="item"),
    queryFn:async ()=>(await api.get<{data:Record<string,{name:string}>}>(
      "https://ddragon.leagueoflegends.com/cdn/"+catalog!.patch+"/data/en_US/item.json")).data.data,
    staleTime:86400000,
  });
  const find = (slot:number) => review.players.find(p=>p.slot===slot);
  const name = (slot:number) => {
    const p = find(slot);
    return p ? catalog?.names[p.champion] ?? "#"+p.champion : "Environment";
  };
  function describe(e:GameEvent) {
    switch(e.kind) {
      case "death": return name(e.victim)+" died to "+name(e.actor)+(e.assists.length ? " · Assists: "+e.assists.map(name).join(", ") : "");
      case "objective": return (e.team === 100 ? "Blue · " : e.team === 200 ? "Red · " : "")+
        words(e.target)+(e.lane ? " · "+words(e.lane) : "")+(e.actor ? " · "+name(e.actor) : "");
      case "item": return name(e.actor)+" · "+e.action+" · "+(items?.[e.item]?.name ?? "Item #"+e.item);
      case "fight": return "Likely teamfight · Blue "+e.blue+" – "+e.red+" Red · "+e.actors.length+" players · "+(e.end-e.at)+"s";
    }
  }
  const visible = events?.filter(e => (filter === "all" || e.kind === filter)
    && (!player || involves(e,player)) && (!near || Math.abs(e.at-minute*60)<=60));
  return <section className={s.panel}>
    <div className={s.heading}><h2><History size={18}/> Match events</h2>
      {events && <span>{visible?.length} of {events.length}</span>}</div>
    {!events ? <>
      <p className={s.note}>{review.can_load ? "This game was saved before event tracking. Load its Riot timeline once to save the event log." :
        "The original server or roster is unknown. Event tracking is available on new imports."}</p>
      {review.can_load && <button className={s.fetch} disabled={isPending} onClick={()=>mutate()}>
        {isPending ? "Checking Riot…" : "Load events from Riot"}</button>}
      {error && <p role="alert" className={s.loss}>{getApiErrorMessage(error)}</p>}
    </> : <>
      <div className={s.controls}>
        <div className={s.tabs}>{(Object.keys(filters) as (keyof typeof filters)[]).map(k=>
          <button key={k} aria-pressed={filter===k} onClick={()=>setFilter(k)}>{filters[k]}</button>)}</div>
        <select value={player} aria-label="Filter by champion" onChange={e=>setPlayer(Number(e.target.value))}>
          <option value={0}>All champions</option>
          {review.players.map(p=><option key={p.slot} value={p.slot}>{name(p.slot)}{p.puuid===puuid?" · You":""}</option>)}
        </select>
        <button className={s.swap} aria-pressed={near} onClick={()=>setNear(!near)}>± 1 min of {minute}m</button>
      </div>
      <div className={s.list} key={filter+"-"+player+"-"+near+(near?minute:"")}>
        {visible?.map((e,i)=>{
          const Icon = icons[e.kind];
          const team = e.kind==="fight" ? null : e.kind==="objective" ? e.team : find(e.actor)?.team;
          return <button key={i} onClick={()=>select(Math.floor(e.at/60))}
            aria-pressed={Math.floor(e.at/60)===minute}>
            <time>{clock(e.at)}</time>
            <Icon size={16} className={team===100?s.blue:team===200?s.red:""}/>
            <span>{describe(e)}</span>
          </button>;
        })}
        {!visible?.length && <p className={s.note}>No events for this selection.</p>}
      </div>
      <p className={s.note}>Select an event to inspect its minute. Fights are estimated from nearby deaths involving at least two players on each side.</p>
    </>}
  </section>;
}
