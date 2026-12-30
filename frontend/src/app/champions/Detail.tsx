import {useState} from "react";
import Link from "next/link";
import {useMutation, useQuery, useQueryClient} from "@tanstack/react-query";
import {ChevronRight, Crosshair, Search, Swords, WandSparkles} from "lucide-react";
import ChampionIconClient from "@/components/ui/ChampionIconClient";
import api, {getApiErrorMessage} from "@/lib/api";
import {useChampionCatalog} from "@/lib/useChampionCatalog";
import {fmt, groups, interval, link, pairings, percent, roles, sampleSize,
  type Champion, type Entry, type Filters, type Group, type Report} from "./data";
import {Confidence, History} from "./Stats";
import s from "./Meta.module.css";

type Context = {row:Champion;name:(id:number)=>string;filters:Filters;opponent?:number};
type IconMap = Record<string,{name:string;icon:string;cost?:number}>;
async function loadIcons(patch:string) {
  const cdn="https://ddragon.leagueoflegends.com/cdn/";
  const [runes,items]=await Promise.all(["runesReforged","item"].map(async file=>{
    const response=await fetch(cdn+patch+"/data/en_US/"+file+".json");
    if(!response.ok) throw Error("Catalog unavailable");
    return response.json();
  }));
  const result:IconMap={};
  for(const tree of runes) for(const slot of tree.slots) for(const rune of slot.runes){
    result["r"+rune.id]={name:rune.name,icon:cdn+"img/"+rune.icon};
  }
  for(const [id,item] of Object.entries<{name:string;gold:{total:number}}>(items.data)) {
    result["i"+id]={name:item.name,cost:item.gold.total,icon:cdn+patch+"/img/item/"+id+".png"};
  }
  return result;
}

function Paths({rows,kind,icons}:{rows:Entry<number|number[]>[];kind:"builds"|"items"|"orders"|"skills"|"runes";icons?:IconMap}) {
  if(!rows.length) return <p className={s.note}>{{
    skills:"No skill points recorded here yet. New timelines capture the first nine choices.",
    orders:"No purchase timelines for these inventories. Item slots alone can’t tell us the purchase order.",
    runes:"No rune pages recorded for this sample.",
    builds:"No final inventories recorded for this sample.",
    items:"No individual items recorded.",
  }[kind]}</p>;
  const ordered=kind==="orders";
  return <div className={s.paths} data-path={kind}>
    {rows.slice(0,kind==="items"?5:3).map((r,index)=>{
      const ids=Array.isArray(r.id)?r.id:[r.id];
      const labels=ids.map(id=>icons?.[(kind==="runes"?"r":"i")+id]);
      return <div key={index}>
        <div className={s.path}>
          {ids.map((id,i)=><span key={i}>
            {ordered&&i>0&&<ChevronRight size={14}/>}
            {kind==="skills"?<b data-key={id} title={"Point "+(i+1)}>{" QWER"[id]}</b>:labels[i]?
            /* eslint-disable-next-line @next/next/no-img-element */
            <img src={labels[i].icon} alt={labels[i].name} title={labels[i].name} width={34} height={34}/>:<small>#{id}</small>}
          </span>)}
          {kind==="items"&&<strong>{labels[0]?.name}</strong>}
          {kind!=="skills"&&kind!=="items"&&index===0&&icons&&<small>{labels.map((v,i)=>v?.name??"#"+ids[i]).join(ordered?" → ":" · ")}</small>}
        </div>
        <div className={s.record} title={interval(r)+" · "+sampleSize(r.games)+" sample"}>
          <b>{percent(r.winrate)}</b><small>{fmt(r.games)} {r.games===1?"game":"games"}</small>
          {r.games<10&&<em>Low data</em>}
        </div>
      </div>;
    })}
  </div>;
}

function Pairs({row,data,name,opponent,filters,choose}:Context&{data:Report;choose:(id?:number)=>void}) {
  const [group,setGroup]=useState<Group>("All matchups");
  const [search,setSearch]=useState("");
  const [limit,setLimit]=useState(10);
  const allies=group==="Synergies";
  const list=pairings(data,group).filter(r=>name(r.id).toLowerCase().includes(search.trim().toLowerCase()));
  return <article className={s.card}>
    <h2><Swords/>Matchups & synergies</h2>
    <p>{name(row.champion)}’s win rate {allies?"alongside each teammate":"against the opposing laner"}.</p>
    <div className={s.pairTabs}>{groups.map(g=><button key={g} aria-pressed={group===g}
      onClick={()=>{setGroup(g);setSearch("");setLimit(10);}}>{g}</button>)}</div>
    <label className={s.search}><Search size={16}/><input type="search" aria-label="Search pairings" value={search}
      onChange={e=>setSearch(e.target.value)} placeholder={allies?"Find an ally":"Find an opponent"}/></label>
    <div className={s.pairHead}><span>{allies?"Ally":"Opponent"}</span><span>Games</span><span>Win rate</span><span>{allies?"Profile":"Builds"}</span></div>
    {!list.length&&<p className={s.note}>No qualifying pairings. Try all matchups or broaden your filters.</p>}
    {list.slice(0,limit).map(r=>{
      const content=<><span><ChampionIconClient championId={r.id} size={33}/><strong>{name(r.id)}</strong></span>
        <span title={sampleSize(r.games)+" sample"}>{fmt(r.games)}{r.games<10?"*":""}</span>
        <b title={"95% interval "+interval(r)} className={r.winrate>=50?s.up:s.down}>{percent(r.winrate)}</b>
        <ChevronRight size={15}/></>;
      return allies?<Link className={s.pair} key={r.id} href={link(r.id,{...filters,role:""})} prefetch={false}>{content}</Link>:
        <button className={s.pair} key={r.id} aria-pressed={r.id===opponent} onClick={()=>{
          choose(r.id===opponent?undefined:r.id);
          document.getElementById("loadout")?.scrollIntoView({block:"start"});
        }}>{content}</button>;
    })}
    {list.length>limit&&<button className={s.more} onClick={()=>setLimit(n=>n+15)}>Show more · {limit} of {list.length}</button>}
    <p className={s.note}>* Under 10 games. Counters and favorable lanes require three games. {allies?"Synergies include every allied role.":"Select an opponent to filter builds."}</p>
  </article>;
}

function LoadTimeline({game}:{game:number}) {
  const client=useQueryClient();
  const load=useMutation({
    mutationFn:()=>api.post("/matches/"+game+"/events",undefined,{timeout:26000}),
    onSuccess:async()=>{
      await Promise.all(["champion-v2","champion-builds","review"].map(key=>
        client.invalidateQueries({queryKey:[key]})));
    },
  });
  return <div className={s.loadTimeline}>
    <button disabled={load.isPending} onClick={()=>load.mutate()}>
      {load.isPending?"Loading timeline…":"Load one timeline"}
    </button>
    <small>Fetches and saves one eligible match timeline from Riot for all ten champions.</small>
    {load.isError&&<p role="alert">{getApiErrorMessage(load.error,"Timeline unavailable.")}</p>}
  </div>;
}

function Builds({row,name,opponent,filters,data,choose}:Context&{data:Report;choose:(id?:number)=>void}) {
  const {data:catalog}=useChampionCatalog();
  const patch=catalog?.patch;
  const {data:icons}=useQuery({queryKey:["meta-icons",patch],enabled:!!patch,
    queryFn:()=>loadIcons(patch!),staleTime:86400000});
  const matchup=useQuery({queryKey:["champion-builds",row.champion,filters,opponent],enabled:!!opponent,
    queryFn:async({signal})=>(await api.get<Report>(link(row.champion,filters,opponent),{signal})).data,staleTime:300000});
  const sample=opponent?matchup.data:data;
  const cores=sample?.pairs?.filter(r=>r.id.every(id=>(icons?.["i"+id]?.cost??0)>=2000))??[];
  const builds=[
    ["orders","Purchase order","First three purchases still in the final inventory, in timeline order."],
    ["builds","Final builds","Recorded items, excluding trinkets. Longer games can favor expensive items."],
    ["items","Situational items","Individual items found in the selected games. Change the opponent to compare options."],
    ["runes","Rune combinations","Keystone, primary and secondary runes."],
    ["skills","Skill order","First nine recorded skill points in order."],
  ] as const;
  return <article className={s.card} id="loadout">
    <div className={s.title}><h2><WandSparkles/>Builds & runes</h2>
      <select aria-label="Build opponent" value={opponent||""} onChange={e=>choose(Number(e.target.value)||undefined)}>
        <option value="">All opponents</option>
        {[...data.opponents].sort((a,b)=>name(a.id).localeCompare(name(b.id))).map(o=>
          <option value={o.id} key={o.id}>vs. {name(o.id)} ({o.games})</option>)}
      </select>
    </div>
    {opponent&&<div className={s.vs}><ChampionIconClient championId={row.champion} size={28}/>{name(row.champion)} vs.
      <ChampionIconClient championId={opponent} size={28}/>{name(opponent)}
      <button onClick={()=>choose()}>Clear</button></div>}
    {!sample?matchup.isError?<button onClick={()=>matchup.refetch()}>Retry matchup</button>:
      <p role="status">Loading matchup…</p>:!sample.coverage.games?<p>No recorded games for this matchup.</p>:<>
      <p>{fmt(sample.coverage.games)} games · Individual recommendations use adjusted win rate with 3+ games. When none qualify, the most common examples are shown.</p>
      {cores.length>0&&<section className={s.build}>
        <h3>Core item pairs</h3>
        <p>Most frequent pairs in at least three final builds. Each item costs 2,000+ gold in the current catalog.</p>
        <Paths rows={cores} kind="builds" icons={icons}/>
      </section>}
      {builds.map(([kind,title,desc])=><section className={s.build} key={kind}>
        <div className={s.title}><h3>{title}</h3>{kind!=="items"&&<small>{fmt(sample.coverage[kind])} recorded</small>}</div>
        {!!sample[kind].length&&<p>{desc}</p>}
        <Paths rows={sample[kind]} kind={kind} icons={icons}/>
        {kind==="skills"&&sample.loadable!=null&&sample.coverage.skills<10&&
          <LoadTimeline key={sample.loadable} game={sample.loadable}/>}
      </section>)}
    </>}
  </article>;
}

export default function Detail(props:Context&{patches:string[]}) {
  const {row,filters,patches}=props;
  const {data,isError,refetch}=useQuery({
    queryKey:["champion-v2",row.champion,filters],staleTime:300000,
    queryFn:async ({signal})=>(await api.get<Report>(link(row.champion,filters),{signal})).data,
  });
  const choose=(id?:number)=>window.history.replaceState(null,"",link(row.champion,filters,id));
  return <>
    <div className={s.grid}>
      <History row={row} patches={patches}/>
      <article className={s.card}>
        <div className={s.title}><h2><Crosshair/>Performance</h2><Confidence row={row}/></div>
        <p>{fmt(row.games)} games · 95% win rate interval {interval(row)}</p>
        <div className={s.metrics}>
          <div><small>KDA</small><strong>{row.kda.toFixed(2)}</strong></div>
          <div><small>Damage / min</small><strong>{fmt(row.dpm)}</strong></div>
          <div><small>Gold / min</small><strong>{fmt(row.gpm)}</strong></div>
        </div>
        <h3 className={s.roleHead}>Role distribution</h3>
        {data?.roles.map(r=><div key={r.id} className={s.distribution}><span>{roles[r.id]||r.id}</span>
          <div><i style={{width:percent(r.games*100/row.games)}}/></div><span>{fmt(r.games)} G</span>
          <b>{percent(r.winrate)} WR</b>
        </div>)}
        {!data&&!isError&&<p>Loading roles…</p>}
      </article>
    </div>
    {isError?<div role="alert" className={s.empty}>Couldn’t load the champion report.<button onClick={()=>refetch()}>Retry</button></div>:
      !data?<div className={s.skeleton} role="status">Comparing lanes and loadouts…</div>:
      <div className={s.grid}><Pairs {...props} data={data} choose={choose}/><Builds {...props} data={data} choose={choose}/></div>}
  </>;
}
