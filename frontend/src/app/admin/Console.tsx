"use client";

import {useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode} from "react";
import {Activity, ArrowRight, Clock3, Database as Storage, Gauge, KeyRound, Layers3, LoaderCircle, LockKeyhole,
  Pause, Play, Radio, RefreshCw, Server, ShieldCheck, Swords, Users, Workflow} from "lucide-react";
import {age, count, mb, schedulerStatus, storage, width, type Database, type Overview, type Usage, type Workers} from "./status";
import s from "./Console.module.css";

const formatTime=(at:number)=>new Date(at*1000).toLocaleTimeString("en-GB",{hour:"2-digit",minute:"2-digit",second:"2-digit"});
const names:Record<string,string>={match_timeline_frames:"Timeline frames",match_participants:"Participants",
  rank_snapshots:"Rank snapshots",matches:"Match records",summoners:"Summoners",failed_ingestions:"Failed imports"};
function Card({icon,title,children,label}:{icon:ReactNode;title:string;children:ReactNode;label?:string}) {
  return <section className={s.card}><div className={s.title}><h2>{icon}{title}</h2><small>{label}</small></div>{children}</section>;
}
function Metric({icon,title,value,detail}:{icon:ReactNode;title:string;value:string;detail:string}) {
  return <div className={s.metric}><small>{icon}{title}</small><strong>{value}</strong><p>{detail}</p></div>;
}
function Status({good,children}:{good:boolean;children:ReactNode}) {
  return <span className={s.status} data-ok={good}><i/>{children}</span>;
}
function DatabaseCard({db,max,redis,at}:{db:Database;max:number;redis:Workers|null;at:number}) {
  const {percent,remaining,state}=storage(db.bytes,max);
  const history=redis?.storage??[];
  const previous=history.findLast(point=>point.at<=at-86400);
  const change=previous?db.bytes-previous.bytes:0;
  return <Card icon={<Storage/>} title="Database storage" label={age(at,db.at)}>
    <div className={s.storage}>
      <div><strong>{mb(db.bytes)}</strong> / {count(max)} MB</div>
      <Status good={state==="Within limit"}>{state}</Status>
    </div>
    <div className={s.bar} role="meter" aria-label="Database usage" aria-valuenow={Math.min(100,Math.round(percent))}
      data-high={percent>=90}><i style={{width:width(db.bytes,max*1e6)}}/></div>
    <div className={s.legend}><span>{percent.toFixed(1)}% used</span><span>{mb(remaining)} remaining</span></div>
    <div className={s.table}>
      <div><small>Table</small><small>Indexes</small><small>Total</small></div>
      {db.tables.map(t=><div key={t.name}><span>{names[t.name]??t.name}</span><span>{mb(t.indexes)}</span>
        <b>{mb(t.bytes)}</b></div>)}
    </div>
    <p className={s.note}>{previous?"Change since "+age(at,previous.at)+" · "+(change>0?"+":"")+mb(change)+". ":""}
      Totals include indexes. The import cutoff applies to the whole database.</p>
  </Card>;
}
function Quota({period,usage}:{period:string;usage:Usage}) {
  return <div className={s.quota}>
    <div className={s.legend}><span>{period}</span><span><b>{usage.used}</b> / {usage.limit} requests</span></div>
    <div className={s.bar}>
      <span style={{width:width(usage.reserve,usage.limit)}}/>
      <i style={{width:width(usage.used,usage.limit)}}/>
    </div>
  </div>;
}
function Health({data}:{data:Overview}) {
  const {database:db,redis:r,at}=data;
  const checks=[
    {name:"FastAPI",value:"Online",ok:true},
    {name:"PostgreSQL",value:db?db.ping_ms+" ms":"Unavailable",ok:!!db},
    {name:"Redis",value:r?r.ping_ms+" ms":"Unavailable",ok:!!r},
    ...(["interactive","background"] as const).map(kind=>{
      const beat=r?.[kind];
      return {name:kind==="interactive"?"Interactive worker":"Background worker",
        value:age(at,beat?.at),ok:!!beat&&at-beat.at<=65};
    }),
  ];
  return <Card title="Service health" icon={<Radio/>} label="Latest checks">
    {checks.map(c=><div className={s.line} key={c.name}>{c.name}<Status good={c.ok}>{c.value}</Status></div>)}
    <h3>Riot API usage</h3>
    {r?<><Quota period="Last second" usage={r.short}/><Quota period="Last 2 minutes" usage={r.long}/>
      <p className={s.note}>{r.denied>0?"Riot rejected a request. Automatic batches paused for "+r.denied+"s.":
        r.cooldown>0?"Riot requested a cooldown. "+r.cooldown+"s remaining.":
        "Striped space is reserved for interactive lookups. Background calls stop at "+
        (r.short.limit-r.short.reserve)+"/s and "+(r.long.limit-r.long.reserve)+" per two minutes."}</p></>:
      <p>Quota unavailable while Redis is offline.</p>}
  </Card>;
}
function ActivityCard({r}:{r:Workers}) {
  const peak=Math.max(1,...r.hourly.map(v=>v.matches+v.profiles));
  return <Card title="Import activity" icon={<Activity/>} label="24 hourly buckets">
    <div className={s.stats}>
      <span><b>{count(r.totals.profiles)}</b> Profiles updated</span>
      <span><b>{count(r.totals.matches)}</b> Matches added</span>
    </div>
    <div className={s.history} aria-label="Imports by hour">
      {r.hourly.map(point=><div key={point.at}
        title={formatTime(point.at)+" · "+point.profiles+" profiles · "+point.matches+" matches"}>
        <i style={{height:width(point.matches,peak)}}/><i style={{height:width(point.profiles,peak)}}/>
      </div>)}
      {!r.totals.profiles&&!r.totals.matches&&<span>No imports recorded</span>}
    </div>
    <div className={s.legend}><span>23h ago</span><span>12h ago</span><span>This hour</span></div>
    <h3>Worker tasks</h3>
    <div className={s.grid4}>{(["success","failure","retry","blocked"] as const).map(key=>
      <span key={key}><b>{count(r.totals[key])}</b>{key==="blocked"?"At cutoff":key}</span>)}</div>
    <p className={s.note}>Task outcomes include maintenance jobs. Cutoff skips can finish successfully.</p>
  </Card>;
}
function Jobs({data,r}:{data:Overview;r:Workers}) {
  const c=r.collector;
  const stale=c&&c.phase!=="stopped"&&data.at-c.at>65;
  const active=!!c&&!stale&&c.phase!=="stopped"&&c.phase!=="paused";
  const automatic=schedulerStatus(data);
  return <Card title="Collection & updates" icon={<Workflow/>}>
    <div className={s.line}>Player discovery<Status good={active}>{stale?"Signal lost":c?.phase??"No recent run"}</Status></div>
    {c?<p>{c.region?.toUpperCase()} {c.tier} · {c.players} players · {c.games} games · {c.errors} errors · {age(data.at,c.at)}</p>:
      <p>Discovery reports appear when the collector sends a heartbeat.</p>}
    <div className={s.line}>Automatic updates<Status good={["Dispatching","Up to date","Already scheduled"].includes(automatic)}>{automatic}</Status></div>
    <p>Up to {data.schedule.batch} players per minute, eligible every {data.schedule.hours}h. Last tick · {age(data.at,r.scheduler?.at)}</p>
    <h3>Queued tasks</h3>
    {Object.entries(r.queues).map(([name,value])=><div className={s.line} key={name}>
      {name==="priority_ingestion"?"Interactive imports":name==="ingestion"?"Background imports":"Profile requests"}
      <b>{count(value)}</b></div>)}
  </Card>;
}
function Summary({data}:{data:Overview}) {
  const {database:db,redis:r,api}=data;
  const {hit,miss,error,joined}=api.cache;
  return <>
    {(!r||!db)&&<p role="alert" className={s.warn}>Partial report. {!db?"Database checks failed. ":""}{!r?"Redis checks failed.":""}</p>}
    {db&&db.bytes>=data.limit_mb*1e6&&<p role="alert" className={s.warn}>Storage cutoff reached. New match imports are paused. Saved players and matches remain available.</p>}
    <div className={s.metrics}>
      <Metric icon={<Users/>} title="Tracked players" value={db?count(db.players):"—"} detail={db?count(db.due)+" due for refresh":"Database unavailable"}/>
      <Metric icon={<Swords/>} title="Saved matches" value={db?count(db.matches):"—"} detail={db?count(db.failed)+" failed imports on file":"Database unavailable"}/>
      <Metric icon={<Gauge/>} title="API latency · p95" value={api.p95_ms==null?"—":api.p95_ms+" ms"} detail={api.errors+" server errors · "+api.requests+" requests"}/>
      <Metric icon={<Layers3/>} title="Cache hit rate" value={hit+miss?(100*hit/(hit+miss)).toFixed(1)+"%":"—"}
        detail={count(hit)+" hits · "+count(miss)+" misses"}/>
    </div>
    <div className={s.grid}>
      {db&&<DatabaseCard db={db} max={data.limit_mb} at={data.at} redis={r}/>}
      <Health data={data}/>
      {r&&<><ActivityCard r={r}/><Jobs data={data} r={r}/></>}
    </div>
    <p className={s.foot}>Latency covers the last 500 public API responses at most. Cache counts are per API process since start · {error} errors · {joined} shared reads.</p>
  </>;
}

export default function Console() {
  const [data,setData]=useState<Overview|null>(null);
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  const [auto,setAuto]=useState(true);
  const token=useRef("");
  const pending=useRef<AbortController|null>(null);
  const expires=useRef(0);

  const lock=useCallback((reason="")=>{
    token.current="";
    pending.current?.abort();
    pending.current=null;
    setData(null);
    setBusy(false);
    setMessage(reason);
  },[]);

  const refresh=useCallback(async()=>{
    if(!token.current||pending.current) return;
    if(Date.now()>=expires.current) return lock("Session expired. Enter the token again.");
    const request=new AbortController();
    pending.current=request;
    const timeout=setTimeout(()=>request.abort(),12000);
    setBusy(true);
    try {
      const response=await fetch("/api/v1/admin/overview",{
        headers:{Authorization:"Bearer "+token.current},cache:"no-store",credentials:"omit",
        redirect:"error",signal:request.signal,
      });
      if(pending.current!==request) return;
      if(response.status===401||response.status===403) return lock("Access denied. Check your admin token.");
      if(response.status===404) return lock("Admin access is not configured on this server.");
      if(!response.ok) throw Error();
      const report=await response.json();
      if(pending.current!==request) return;
      if(!report.api||!report.at) throw Error();
      setData(report);
      setMessage("");
    } catch {
      if(pending.current===request) setMessage("Can’t reach the admin API. Check the backend and retry.");
    } finally {
      clearTimeout(timeout);
      if(pending.current===request) {
        pending.current=null;
        setBusy(false);
      }
    }
  },[lock]);

  const open=!!data;
  useEffect(()=>{
    const leave=()=>lock();
    window.addEventListener("pagehide",leave);
    const onVisible=()=>{
      if(document.hidden||!open) return;
      if(Date.now()>=expires.current) lock("Session expired.");
      else if(auto) void refresh();
    };
    document.addEventListener("visibilitychange",onVisible);
    const tick=setInterval(onVisible,30000);
    const timer=open?setTimeout(()=>lock("Session expired."),Math.max(0,expires.current-Date.now())):null;
    return ()=>{
      clearInterval(tick);
      if(timer!==null) clearTimeout(timer);
      document.removeEventListener("visibilitychange",onVisible);
      window.removeEventListener("pagehide",leave);
    };
  },[auto,open,lock,refresh]);

  function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if(!window.isSecureContext) return setMessage("Use HTTPS or open the dashboard on localhost.");
    token.current=e.currentTarget.querySelector("input")!.value.trim();
    e.currentTarget.reset();
    if(!token.current) return setMessage("Enter your admin token.");
    expires.current=Date.now()+15*60*1000;
    void refresh();
  }

  if(!data) return <div className={s.login}>
    <form onSubmit={submit} className={s.form} autoComplete="off">
      <div className={s.key}><LockKeyhole size={28}/></div>
      <small><ShieldCheck size={14}/> Private access</small>
      <h1>Farsight operations</h1>
      <p>Sign in to check service health, storage and match imports.</p>
      <label htmlFor="access">Admin token</label>
      <div className={s.input}><KeyRound size={17}/><input autoComplete="off" type="password" id="access"
        placeholder="Enter your token" required disabled={busy}/></div>
      {message&&<p role="alert" className={s.warn}>{message}</p>}
      <button disabled={busy}>{busy?<><LoaderCircle className={s.spin} size={16}/>Checking access…</>:<>Open dashboard <ArrowRight size={17}/></>}</button>
      <p className={s.hint}><Clock3 size={14}/> This tab locks after 15 minutes or a reload.</p>
    </form>
  </div>;
  return <div className={s.page}>
    <header className={s.header}>
      <div><small><ShieldCheck size={14}/> Private · Read only</small><h1>Operations</h1></div>
      <div className={s.actions}>
        <button onClick={()=>setAuto(!auto)}>{auto?<Pause size={15}/>:<Play size={15}/>}{auto?"Pause updates":"Resume updates"}</button>
        <button disabled={busy} onClick={()=>refresh()} aria-label="Refresh dashboard"><RefreshCw className={busy?s.spin:undefined} size={15}/></button>
        <button onClick={()=>lock()}><LockKeyhole size={15}/>Lock</button>
      </div>
    </header>
    <p className={s.sub}><Server size={13}/> Snapshot at {formatTime(data.at)} · {auto?"Refreshes every 30 seconds":"Display paused"}</p>
    {message&&<p role="alert" className={s.warn}>{message} Showing the previous snapshot.</p>}
    <Summary data={data}/>
  </div>;
}
