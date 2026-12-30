"use client";

import {useState} from "react";
import Link from "next/link";
import {useSearchParams} from "next/navigation";
import {keepPreviousData, useQuery} from "@tanstack/react-query";
import {ArrowDown, ArrowLeft, ArrowUp, ArrowUpRight, ChartNoAxesCombined, ChevronRight,
  CircleHelp, Layers3, LayoutGrid, ListOrdered, RotateCcw, Search, Swords, TrendingDown, TrendingUp} from "lucide-react";
import ChampionIconClient from "@/components/ui/ChampionIconClient";
import api from "@/lib/api";
import {useChampionCatalog} from "@/lib/useChampionCatalog";
import {formatSummonerRegion} from "@/lib/summonerRoute";
import {columns, delta, fmt, grades, link, percent, ranks, roles, sortRows,
  type Champion, type Filters, type Meta, type Sort} from "./data";
import {Confidence, Grade, Sparkline} from "./Stats";
import Detail from "./Detail";
import s from "./Meta.module.css";

const modes = [
  ["Rankings",ListOrdered],["Tier board",LayoutGrid],["Rising",TrendingUp],["Falling",TrendingDown],
] as const;
type Mode=typeof modes[number][0];

function Rankings({data,filters,name}:{data:Meta;filters:Filters;name:(id:number)=>string}) {
  const [sort,setSort]=useState<Sort>("score"), [asc,setAsc]=useState(false);
  const [mode,setMode]=useState<Mode>("Rankings"), [term,setTerm]=useState(""), [grade,setGrade]=useState("");
  const [limit,setLimit]=useState(25);
  const movers=mode==="Rising"||mode==="Falling";
  const list=sortRows(data.rows.filter(r=>
    (!grade || (r.grade??"Unrated")===grade) && name(r.champion).toLowerCase().includes(term.toLowerCase().trim()) &&
    (!movers || (r.change!==null && (mode==="Rising"?r.change>0:r.change<0)))),sort,asc);
  const patches=data.trend_patches;
  const period=patches.slice(-2).join(" → ");
  const clear=()=>{setGrade("");setTerm("");setMode("Rankings");setSort("score");setAsc(false);setLimit(25);};
  function renderRow(r:Champion,i:number) {
    return <Link key={r.champion} prefetch={false} className={s.tableRow} href={link(r.champion,filters)}>
      <div className={s.identity}><span>{i+1}</span><ChampionIconClient championId={r.champion} size={38}/>
        <strong>{name(r.champion)}</strong></div>
      <span><Grade grade={r.grade}/></span>
      <b className={r.winrate>=50?s.up:s.down}>{percent(r.winrate)}</b>
      <span>{r.pickrate.toFixed(2)}%</span>
      <span>{r.kda.toFixed(2)}</span>
      <span>{fmt(r.games)}</span>
      <div className={s.movement} title={period+" · Win rate change in percentage points"}>
        <Sparkline points={r.history}/>
        <b className={r.change ? r.change>0?s.up:s.down:undefined}>{r.change===null?"—":delta(r.change)}</b>
      </div>
      <Confidence row={r}/><ChevronRight size={15}/>
    </Link>;
  }
  return <section className={s.panel}>
    <div className={s.toolbar}>
      <div className={s.views}>{modes.map(([tab,Icon])=>
        <button key={tab} aria-pressed={mode===tab} onClick={()=>{
          setMode(tab);setSort(tab==="Rising"||tab==="Falling"?"change":"score");setAsc(tab==="Falling");setLimit(25);
        }}><Icon size={16}/>{tab}</button>)}</div>
      <div className={s.searchRow}>
        <select value={grade} onChange={e=>setGrade(e.target.value)} aria-label="Tier grade">
          <option value="">All tiers</option>{grades.map(g=><option key={g}>{g}</option>)}
        </select>
        <label className={s.search}><Search size={16}/><input aria-label="Find champion" placeholder="Find champion"
          value={term} type="search" onChange={e=>setTerm(e.target.value)}/></label>
      </div>
    </div>
    {mode!=="Tier board" && <div className={s.period}>
      <span><ChartNoAxesCombined size={15}/> {patches.length<2?"No previous patch":
        "Win rate change · "+period+" · 10+ games on each patch"}</span>
      <span>{list.length} champions</span>
    </div>}
    {!list.length?<div className={s.empty}>
      {movers?"No qualifying changes. Try a broader sample.":"No champions match this search."}
      <button onClick={clear}>Show rankings</button></div>:mode==="Tier board"?
      <div className={s.board}>{grades.map(g=>{
        const group=list.filter(r=>(r.grade??"Unrated")===g);
        return group.length ? <div key={g}><Grade grade={g==="Unrated"?null:g}/>
          <div>{group.map(r=><Link key={r.champion} prefetch={false} href={link(r.champion,filters)}
            title={name(r.champion)+" · "+percent(r.winrate)+" · "+fmt(r.games)+" games"}>
            <ChampionIconClient championId={r.champion} size={46}/><small>{name(r.champion)}</small>
          </Link>)}</div></div>:null;
      })}</div>:
      <div className={s.table} data-movers={movers}>
        <div className={s.tableRow}>
          <div className={s.identity}><span>#</span>Champion</div>
          {(Object.keys(columns) as Sort[]).map(k=><button key={k} aria-pressed={sort===k}
            onClick={()=>{setAsc(k===sort?!asc:false);setSort(k);}}>
            {columns[k]}{sort===k&&(asc?<ArrowUp size={13}/>:<ArrowDown size={13}/>)}
          </button>)}
          <span>Sample</span><span/>
        </div>
        {list.slice(0,limit).map(renderRow)}
        {list.length>limit&&<button className={s.more} onClick={()=>setLimit(n=>n+25)}>
          Show {Math.min(25,list.length-limit)} more · {limit} of {list.length}
        </button>}
      </div>}
  </section>;
}

export default function Champions({id}:{id?:number}) {
  const params=useSearchParams();
  const filters:Filters={role:params.get("role")||"",tier:params.get("tier")||"",
    region:params.get("region")||"",patch:params.get("patch")||""};
  const opponent=Number(params.get("opponent"))||undefined;
  const {data:catalog}=useChampionCatalog();
  const name=(key:number)=>catalog?.names[key]??"#"+key;
  const {data,isPlaceholderData,isLoading,isError,refetch}=useQuery({
    queryKey:["champions-v2",filters], staleTime:300000, placeholderData:keepPreviousData,
    queryFn:async ({signal})=>(await api.get<Meta>(link(null,filters),{signal})).data,
  });
  const selected=id?data?.rows.find(r=>r.champion===id):null;
  const change=(diff:Partial<Filters>)=>window.history.replaceState(null,"",link(id??null,{...filters,...diff}));
  const reset=()=>change({role:"",tier:"",region:"",patch:""});
  const art=id?catalog?.map[id]?.key:"Ahri";
  const active=Object.values(filters).some(Boolean);
  return <div className={s.page}>
    {id&&<Link href={link(null,filters)} className={s.back}><ArrowLeft size={15}/> Champion tier list</Link>}
    <header className={s.hero} data-detail={!!id}>
      {art&&<div aria-hidden className={s.art} style={{backgroundImage:
        "url(https://ddragon.leagueoflegends.com/cdn/img/champion/splash/"+art+"_0.jpg)"}}/>}
      <div className={s.heading}>
        <span className={s.eyebrow}><Swords size={15}/> Ranked Solo/Duo <i/>{filters.patch?"Patch "+filters.patch:"All patches"}</span>
        <h1>{id?name(id):"Champion tier list"}{selected&&!isPlaceholderData&&<Grade grade={selected.grade}/>}</h1>
        <div className={s.totals}>
          {id?selected&&!isPlaceholderData?<><b>{percent(selected.winrate)}</b> win rate <i/>
            <b>{selected.wins}W · {selected.games-selected.wins}L</b> <i/><b>{selected.pickrate}%</b> pick rate</>:
            "Champion overview":<><Layers3 size={16}/><b>{data&&!isPlaceholderData?fmt(data.matches):"—"}</b> matches <i/>
            <b>{data&&!isPlaceholderData?data.rows.length:"—"}</b> champions <i/>
            {filters.region?formatSummonerRegion(filters.region).toUpperCase():"All regions"}</>}
        </div>
      </div>
      {!id&&<Link href={link(103,filters)} className={s.artLink}>Ahri <ArrowUpRight size={14}/></Link>}
    </header>
    <div className={s.filters}>
      <div className={s.roles}>{Object.entries(roles).map(([v,label])=><button key={v} aria-pressed={filters.role===v}
        onClick={()=>change({role:v})}>{v?<span aria-hidden style={{backgroundImage:
          "url(/ranked-positions/Position_Plat-"+label+".png)"}}/>:<LayoutGrid size={15}/>} {label}</button>)}</div>
      <div className={s.dropdowns}>
        <select aria-label="Patch" value={filters.patch} onChange={e=>change({patch:e.target.value})}>
          <option value="">All patches</option>{data?.filters.patches.map(p=><option value={p} key={p}>Patch {p}</option>)}
        </select>
        <select aria-label="Region" value={filters.region} onChange={e=>change({region:e.target.value})}>
          <option value="">All regions</option>{data?.filters.regions.map(r=>
            <option value={r} key={r}>{formatSummonerRegion(r).toUpperCase()}</option>)}
        </select>
        <select aria-label="Estimated rank" value={filters.tier} onChange={e=>change({tier:e.target.value})}>
          <option value="">All ranks</option>{ranks.map(r=><option key={r} value={r.toUpperCase()}>{r}</option>)}
        </select>
        <button title="Reset filters" aria-label="Reset filters" disabled={!active&&!opponent} onClick={reset}><RotateCcw size={15}/></button>
      </div>
    </div>
    <details className={s.method}><summary><CircleHelp size={14}/> How we calculate tiers and samples</summary>
      <p>Tracked Solo/Duo games lasting at least five minutes. Pick rate counts matches featuring this champion in the selected role. Imports can overrepresent individual players.</p>
      <p>Grades require ten games. Adjusted win rate adds 20 wins and 20 losses to reduce small-sample swings. S+ starts at 56%, S at 54%, A at 51%, B at 49%, C at 46% and D falls below 46%.</p>
      <p>Sample sizes range from very small (under 10) to small (10–29), moderate (30–99) and large (100+). The 95% Wilson interval estimates uncertainty in the observed win rate. Patch changes use percentage points (pp).</p>
      <p>Rank uses the most common latest Solo/Duo tier of tracked players. Region uses the match ID or, for older games, agreement among known players
        {data?" ("+fmt(data.filters.estimated)+" of "+fmt(data.filters.total)+" matches estimated)":""}. Filters exclude unknown regions and tied or unknown ranks when applicable.</p>
    </details>
    {isError?<div role="alert" className={s.empty}>Couldn’t load the champion list.
      <button onClick={()=>refetch()}>Retry</button><button onClick={reset}>Reset filters</button></div>:
      isLoading||isPlaceholderData||!data?<div className={s.skeleton} role="status">Analyzing matches…</div>:
      data.rows.length===0||(id&&!selected)?<div className={s.empty}>No recorded games for this selection.
        {active&&<button onClick={reset}>Clear filters</button>}<Link href="/champions">All champions</Link></div>:
      selected?<Detail row={selected} name={name} filters={filters} patches={data.trend_patches} opponent={opponent}/>:
        <Rankings data={data} filters={filters} name={name}/>}
  </div>;
}
