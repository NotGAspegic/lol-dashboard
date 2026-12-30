import { useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight, Clock3, Layers3 } from "lucide-react";
import ChampionIcon from "@/components/ui/ChampionIconClient";
import { useChampionCatalog } from "@/lib/useChampionCatalog";
import { championPool, dayKey, groupActivity, pct, two, type Game } from "./history";
import s from "./History.module.css";

const weekdays = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"];
const weeks = 18;
function offset(date:Date, days:number) {
  return new Date(date.getFullYear(),date.getMonth(),date.getDate()+days,12);
}
const short = (day:Date) => day.toLocaleDateString("en-GB",{day:"numeric",month:"short",year:"numeric"});

export function Calendar({games,selected,choose}:{
  games:Game[];selected?:string;choose:(date?:string)=>void;
}) {
  const {days} = groupActivity(games);
  const [page,setPage] = useState(0);
  const [focus,setFocus] = useState<string>();
  const today = new Date();
  const start = offset(today,-(weeks-1+page*weeks)*7-(today.getDay()+6)%7);
  const end = page ? offset(start,weeks*7-1) : today;
  const cells = Array.from({length:weeks*7},(_,i)=>offset(start,i));
  const dates = cells.filter(d=>days.has(dayKey(d)));
  const count = dates.reduce((total,d)=>total+days.get(dayKey(d))!.games,0);
  const detail = focus || selected;
  const totals = detail ? days.get(detail) : null;
  const oldest = games.at(-1)?.gameStartTimestamp;
  return <section className={s.card}>
    <div className={s.heading}><h2><CalendarDays/> Ranked activity</h2>
      <div className={s.pager}>
        <button aria-label="Previous 18 weeks" disabled={!oldest || dayKey(new Date(oldest))>=dayKey(start)}
          onClick={()=>{setFocus(undefined);setPage(page+1);}}><ChevronLeft/></button>
        <span>{short(start)} – {short(end)}</span>
        <button aria-label="Next 18 weeks" disabled={page===0}
          onClick={()=>{setFocus(undefined);setPage(page-1);}}><ChevronRight/></button>
      </div>
    </div>
    <div className={s.summary}><b>{count}</b> games <span>·</span> <b>{dates.length}</b> active days
      <small>· {Intl.DateTimeFormat().resolvedOptions().timeZone}</small></div>
    <div className={s.calendar} onPointerLeave={()=>setFocus(undefined)}>
      <div className={s.weekdays}>{weekdays.map((d,i)=><span key={d}>{i%2===0 ? d : ""}</span>)}</div>
      <div className={s.months}>{cells.filter((_,i)=>i%7===0).map((date,i)=>
        <span key={i}>{date.getDate()<=7 && i<weeks-1 ? date.toLocaleString("en",{month:"short"}) : ""}</span>)}</div>
      <div className={s.days}>
        {cells.map(day=>{
          const key = dayKey(day), n = days.get(key)?.games ?? 0;
          if(key>dayKey(today)) return <span key={key}/>;
          const label = short(day)+" · "+n+" games";
          return <button key={key} type="button" aria-label={label} title={label}
            aria-pressed={selected===key} disabled={!n} data-level={!n?0:n<3?1:n<6?2:n<10?3:4}
            onPointerEnter={()=>setFocus(key)} onFocus={()=>setFocus(key)} onBlur={()=>setFocus(undefined)}
            onClick={()=>choose(key===selected ? undefined : key)}/>;
        })}
      </div>
    </div>
    <div className={s.foot}>
      <span>{detail ? short(new Date(detail+"T12:00:00"))+" · "+
        (totals ? totals.wins+"W "+(totals.games-totals.wins)+"L" : "No games") : "Select a day to filter matches"}</span>
      <div className={s.legend}>Less {[0,1,2,3,4].map(v=><i key={v} data-level={v}/>)} More</div>
    </div>
  </section>;
}

export function PoolCard({games,selected,choose}:{
  games:Game[];selected?:number;choose?:(id?:number)=>void;
}) {
  const {data} = useChampionCatalog();
  const pool = championPool(games);
  const share = pool.slice(0,3).reduce((n,c)=>n+c.games,0);
  const reliable = pool.filter(c=>c.games>=5).sort((a,b)=>b.wins/b.games-a.wins/a.games)[0];
  const name = (id:number)=>data?.names[id] ?? "#"+id;
  return <section className={s.card}>
    <div className={s.heading}><h2><Layers3/> Champion pool</h2><span>{pool.length} played</span></div>
    <div className={s.summary}><b>{pct(share,games.length)}</b> of games on {pool.length>=3 ? "top 3" : "main picks"}</div>
    <div className={s.poolBar}>{pool.slice(0,5).map(c=>
      <span key={c.id} style={{width:100*c.games/games.length+"%"}} title={name(c.id)+" · "+pct(c.games,games.length)}/>)}</div>
    <div className={s.pool}>
      {pool.slice(0,choose?3:5).map(c=><button type="button" key={c.id} disabled={!choose}
        aria-pressed={selected===c.id} onClick={()=>choose?.(selected===c.id?undefined:c.id)}>
        <ChampionIcon championId={c.id} size={30}/>
        <strong>{name(c.id)}</strong><span>{c.games} {c.games===1?"game":"games"}</span>
        <span>{((c.kills+c.assists)/Math.max(c.deaths,1)).toFixed(2)} KDA</span>
        <b className={c.wins*2>=c.games?s.good:s.bad}>{pct(c.wins,c.games)}</b>
      </button>)}
    </div>
    <p>{reliable ? "Best win rate with 5+ games · "+name(reliable.id)+" ("+reliable.wins+"W "+(reliable.games-reliable.wins)+"L)" :
      "Best win rate appears after five games on a champion."}</p>
  </section>;
}

export function TimeReport({games}:{games:Game[]}) {
  const [mode,setMode] = useState<"weekday"|"hour">("weekday");
  const [index,setIndex] = useState<number>();
  const bins = groupActivity(games);
  const hourly = mode==="hour";
  const values = hourly ? bins.hours : bins.weekdays;
  const label = (n:number)=>hourly ? two(n)+":00" : weekdays[n];
  const mostPlayed = Math.max(...values.map(v=>v.games));
  const active = index ?? values.findIndex(v=>v.games===mostPlayed);
  const bin = values[active];
  return <section className={s.card}>
    <div className={s.heading}><h2><Clock3/> Performance by start time</h2>
      <div className={s.toggle}>{(["weekday","hour"] as const).map(m=>
        <button key={m} aria-pressed={mode===m} onClick={()=>{setMode(m);setIndex(undefined);}}>
          {m==="hour"?"Hour":"Weekday"}</button>)}</div>
    </div>
    <div className={s.summary} aria-live="polite"><b>{label(active)}</b> {bin.games} games ·
      <span className={s.good}>{bin.wins}W</span><span className={s.bad}>{bin.games-bin.wins}L</span>
      <b>{pct(bin.wins,bin.games)}</b> win rate</div>
    <div className={s.bars} data-hourly={hourly}>
      {values.map((v,i)=><button type="button" key={i} onClick={()=>setIndex(i)}
        onPointerEnter={()=>setIndex(i)} onFocus={()=>setIndex(i)} aria-pressed={i===active}
        aria-label={label(i)+" · "+v.wins+" wins, "+(v.games-v.wins)+" losses"}>
        <span>
          <i style={{height:100*v.wins/mostPlayed+"%"}}/>
          <i style={{height:100*(v.games-v.wins)/mostPlayed+"%"}}/>
        </span>
        <small>{hourly ? (i%3===0?two(i):"") : label(i)}</small>
      </button>)}
    </div>
    <p>Tracked Solo/Duo games · {Intl.DateTimeFormat().resolvedOptions().timeZone}. Bars show wins and losses. Small samples can exaggerate differences.</p>
  </section>;
}
