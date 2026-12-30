"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowDownRight, ArrowUpRight, Check, ChevronDown, Crosshair, Eye, Flag,
  Focus, Info, Minus, Play, Sprout, Swords, Target, Trophy, Users, X,
} from "lucide-react";
import api from "@/lib/api";
import ChampionIcon from "@/components/ui/ChampionIconClient";
import { useChampionCatalog } from "@/lib/useChampionCatalog";
import { roleNames } from "../history";
import {
  analyse, displayValue, drill, evidence, metrics, minimum, topics, trackGoal,
  type Finding, type Game, type Goal, type Sample, type Topic,
} from "./analysis";
import s from "./Coach.module.css";

const icons = {opening:Swords, farm:Sprout, vision:Eye, fights:Users, objectives:Flag, closing:Trophy};
const signed = (n:number) => (n>0?"+":"")+n.toLocaleString("en-US",{maximumFractionDigits:1});

function readGoal(key:string):Goal|null {
  try {
    const saved = JSON.parse(localStorage.getItem(key) || "null");
    if (saved && topics.includes(saved.key) && (saved.role==="" || Object.hasOwn(roleNames,saved.role)) &&
        Number.isSafeInteger(saved.since)) return saved;
  } catch { /* Storage is optional. */ }
  return null;
}

function goalLink(puuid:string, sample:Sample) {
  const params = new URLSearchParams({puuid,from:"coach"});
  if (sample.minute !== undefined) params.set("minute",String(sample.minute));
  return "/match/"+sample.game.id+"?"+params;
}

function Progress({goal,games,puuid,clear,inspect}:{
  goal:Goal;games:Game[];puuid:string;clear:()=>void;inspect:()=>void;
}) {
  const {results,expired} = trackGoal(games,goal);
  return <section className={s.tracker} aria-label="Tracked goal">
    <Target size={21}/>
    <div>
      <button onClick={inspect}>{metrics[goal.key].name} · {roleNames[goal.role] || "All roles"}</button>
      <p>{expired ? "The 20-game tracking window has passed. Start a new goal." :
        results.length===3 ? "Goal met in "+results.filter(r=>r.hit).length+" of 3 games." :
        "Tracking the next three eligible games on this browser. Refresh the profile after playing."}</p>
    </div>
    {!expired && <div className={s.steps}>{[0,1,2].map(i=>{
      const entry = results[i];
      if (!entry) return <span key={i}>{i+1}</span>;
      return <Link key={i} href={goalLink(puuid,entry)} prefetch={false}
        aria-label={"Game "+(i+1)+(entry.hit?" · Goal met":" · Goal missed")}
        className={entry.hit?s.good:s.bad}>{entry.hit?<Check/>:<X/>}</Link>;
    })}</div>}
    <button className={s.clear} onClick={clear}>{results.length===3 || expired?"Clear":"Stop tracking"}</button>
  </section>;
}

function FocusCard({finding,role,recommended,onTrack,goal}:{
  finding:Finding;role:string;recommended:boolean;onTrack:(now:number)=>void;goal:Goal|null;
}) {
  const {key,hits,samples} = finding;
  const topic = metrics[key];
  const tracking = goal?.key===key && goal.role===role;
  return <section className={s.focus} aria-live="polite">
    <div>
      <div className={s.kicker}><Focus size={16}/> {recommended?"Next game focus":"Selected focus"}</div>
      <h3>{topic.headline}</h3>
      <p>{evidence(finding)}</p>
    </div>
    <div className={s.dial}>
      <svg viewBox="0 0 120 120" aria-hidden="true">
        <circle cx="60" cy="60" r="55" fill="none" stroke="currentColor" opacity=".3" strokeWidth="4" strokeDasharray="1 4.76"/>
        <circle cx="60" cy="60" r="46" fill="none" stroke="currentColor" strokeWidth="6" opacity=".15"/>
        <circle cx="60" cy="60" r="46" fill="none" stroke="currentColor" strokeWidth="6"
          strokeLinecap="round" transform="rotate(-90 60 60)" pathLength="100"
          strokeDasharray={(100*hits/samples.length)+" 100"} visibility={hits?"visible":"hidden"}/>
      </svg>
      <div><b>{hits}<span>/{samples.length}</span></b><small>Goal met</small></div>
    </div>
    <ol>{drill(key,role).map((text,i)=><li key={i}><span>{i+1}</span>{text}</li>)}</ol>
    <div className={s.target}>
      <div><small>Practice goal</small><strong>{topic.goal}</strong></div>
      {(!goal || tracking) && <button className={s.primary} disabled={tracking} onClick={()=>onTrack(Date.now())}>
        {tracking?<Check size={16}/>:<Play size={14}/>} {tracking?"Tracking goal":"Track 3 games"}
      </button>}
      {goal && !tracking && <small>Clear the current goal to track this one.</small>}
    </div>
  </section>;
}

function Trend({finding}:{finding:Finding}) {
  const {change,samples} = finding;
  const values = samples.slice(0,10).map(p=>p.value).reverse();
  const average = (start:number) => values.slice(start,start+5).reduce((sum,n)=>sum+n,0)/5;
  const max = Math.max(100,...values.map(Math.abs));
  const Arrow = change===null || !change ? Minus : change>0 ? ArrowUpRight : ArrowDownRight;
  return <section className={s.note}>
    <div className={s.kicker}><Swords size={16}/> Gold trend at 15</div>
    {change!==null ? <>
      <h3 className={change<0?s.bad:s.good}><Arrow size={19}/> {displayValue("opening",change)}</h3>
      <p>Average gap vs. your role opponent · {signed(average(0))} in the previous five games, {signed(average(5))} in the latest five.</p>
    </> : <p>{samples.length} of 10 checkpoints available. Two sets of five are needed to compare.</p>}
    {values.length>0 && <div className={s.trend} role="img" aria-label={"Gold gaps from oldest to newest, "+values.map(signed).join(", ")}>
      {values.map((v,i)=><span key={i} title={signed(v)+" gold"}
        style={{height:Math.max(3,47*Math.abs(v)/max)+"%",[v<0?"top":"bottom"]:"50%"}}
        className={v<0?s.negative:s.positive}/>)}
    </div>}
  </section>;
}

function AnalysisGrid({findings,active,priority,choose}:{
  findings:Finding[];active?:Topic;priority?:Topic;choose:(key:Topic)=>void;
}) {
  return <section className={s.block}>
    <div className={s.title}><h3>Practice areas</h3><span>Select an area to see the goal and its matches.</span></div>
    <div className={s.metrics}>
      {findings.map(({key,average,samples,hits})=>{
        const Icon = icons[key];
        const ready = samples.length>=minimum;
        return <button key={key} aria-pressed={key===active} onClick={()=>choose(key)} disabled={!ready}>
          <div><Icon size={16}/>{metrics[key].name}
            {key===priority && <Crosshair size={15} aria-label="Coach pick"/>}</div>
          <strong>{displayValue(key,average)}</strong>
          <small>{key==="closing" ? "Win rate with lead" : "Average gap"}</small>
          <span>{ready ? hits+" / "+samples.length+" met goal" : samples.length+" / "+minimum+" games needed"}</span>
        </button>;
      })}
    </div>
    <p className={s.caption}>Gaps compare you with the opposing player in the same role. Positive values favor you. Only measured games count for each goal.</p>
  </section>;
}

function MatchEvidence({finding,puuid}:{finding:Finding;puuid:string}) {
  const [mode,setMode] = useState<"missed"|"all">(finding.hits===finding.samples.length?"all":"missed");
  const [more,setMore] = useState(false);
  const {data} = useChampionCatalog();
  const {key,samples} = finding;
  const list = samples.filter(s=>mode==="all" || !s.hit);
  const name = (id:number)=>data?.names[id] || "#"+id;
  function detail(sample:Sample) {
    const g=sample.game;
    switch (key) {
      case "closing": return "3k lead at "+g.lead_minute+"m";
      case "vision": return g.vision+" vs "+g.rival_vision+" vision";
      case "objectives": return g.objectives+" vs "+g.rival_objectives+" takedowns";
      case "farm": return "CS gap "+signed(g.cs15!)+" → "+signed(g.cs20!);
      case "fights": return g.participation!.toFixed(1)+"% vs "+g.rival_participation!.toFixed(1)+"% KP";
      case "opening": return signed(sample.value)+" gold at 15m";
    }
  }
  return <section className={s.block} id="coach-evidence">
    <div className={s.title}>
      <h3>Review {metrics[key].name.toLowerCase()}</h3>
      <div className={s.switcher}>
        {(["missed","all"] as const).map(m=><button key={m} aria-pressed={mode===m}
          onClick={()=>{setMode(m);setMore(false);}}>{m==="missed"?"Missed goals":"All measured"}</button>)}
      </div>
    </div>
    <p className={s.caption}>{metrics[key].explanation}</p>
    <div className={s.matches}>
      {list.slice(0,more?list.length:4).map(sample=>{
        const g=sample.game;
        return <Link key={g.id} href={goalLink(puuid,sample)} prefetch={false}>
          <ChampionIcon championId={g.champion} size={36}/>
          <div><strong>{name(g.champion)}{g.opponent?" vs "+name(g.opponent):""}</strong>
            <small>{roleNames[g.role] || "Unknown role"} · {new Date(g.started).toLocaleDateString("en-GB",{day:"numeric",month:"short"})} · {g.win?"Win":"Loss"}</small></div>
          <span className={sample.hit?s.good:s.bad}>{detail(sample)}</span>
          <b>{sample.minute?"Go to "+sample.minute+"m":"Review match"} <ArrowUpRight size={15}/></b>
        </Link>;
      })}
      {!list.length && <p>No missed goals in this sample.</p>}
    </div>
    {list.length>4 && <button className={s.more} onClick={()=>setMore(!more)}>{more?"Show fewer":"Show all "+list.length+" games"}</button>}
  </section>;
}

function Report({puuid,games}:{puuid:string;games:Game[]}) {
  const storage = "farsight:coach:v1:"+puuid;
  const [goal,setGoal] = useState(()=>readGoal(storage));
  const [role,setRole] = useState(goal?.role ?? "");
  const [topic,setTopic] = useState<Topic|undefined>(goal?.key);
  const [storageError,setStorageError] = useState(false);
  const report = analyse(games,role);
  const focus = report.findings.find(f=>f.key===topic && f.samples.length>=minimum) || report.priority;
  const {strength} = report;
  function save(next:Goal|null) {
    try {
      if (next) localStorage.setItem(storage, JSON.stringify(next));
      else localStorage.removeItem(storage);
      setStorageError(false);
      setGoal(next);
    } catch { setStorageError(true); }
  }
  function choose(key:Topic, target="coach-plan") {
    setTopic(key);
    requestAnimationFrame(()=>document.getElementById(target)?.scrollIntoView({block:"start"}));
  }
  return <div className={s.coach}>
    <div className={s.header}>
      <div><h2><Crosshair/> Farsight Coach</h2>
        <p>{role ? report.selected.length+" of " : ""}{games.length} recent Solo/Duo games · Minimum 10 minutes</p></div>
      <label>Role <select value={role} onChange={e=>{setRole(e.target.value);setTopic(undefined);}}>
        <option value="">All roles</option>
        {Object.entries(roleNames).map(([id,label])=>{
          const count=games.filter(g=>g.role===id).length;
          return <option key={id} disabled={!count} value={id}>{label} ({count})</option>;
        })}
      </select></label>
    </div>
    {goal && <Progress goal={goal} games={games} puuid={puuid} clear={()=>save(null)}
      inspect={()=>{setRole(goal.role);setTopic(goal.key);}}/>}
    {storageError && <p role="alert">Browser storage is unavailable. The goal couldn’t be updated.</p>}
    <div className={s.plan} id="coach-plan">
      {focus ? <FocusCard finding={focus} role={role} recommended={report.priority?.key===focus.key}
        goal={goal} onTrack={now=>save({key:focus.key,role,since:Math.max(now,games[0].started)})}/>
        : <section className={s.empty}>
          <Target size={32}/><h3>Building your coaching report</h3>
          <p>Coach needs five comparable games for a practice area. {role?"Choose all roles to widen the sample.":"Refresh your profile after playing more Solo/Duo games."}</p>
          {role && <button className={s.primary} onClick={()=>{setRole("");setTopic(undefined);}}>Use all roles</button>}
        </section>}
      <div className={s.notes}>
        <section className={s.note}>
          <div className={s.kicker}><Trophy size={16}/> {strength?"Keep doing":"Strengths"}</div>
          {strength ? <><h3>{metrics[strength.key].name}</h3>
            <p>{strength.key==="closing"?evidence(strength):
              "You met the goal in "+strength.hits+" of "+strength.samples.length+" games. Average gap "+displayValue(strength.key,strength.average)+"."}</p>
            <button onClick={()=>choose(strength.key,"coach-evidence")}>Inspect matches <ArrowUpRight size={14}/></button></>
            : <p>No consistent strength stands out yet. Coach waits for repeated results before highlighting one.</p>}
        </section>
        <Trend finding={report.findings[0]}/>
      </div>
    </div>
    <AnalysisGrid findings={report.findings} active={focus?.key} priority={report.priority?.key} choose={choose}/>
    {focus && <MatchEvidence key={role+focus.key} finding={focus} puuid={puuid}/>}
    <details className={s.method}>
      <summary><Info size={16}/> How Coach selects a focus <ChevronDown size={16}/></summary>
      <p>Coach looks at the last 20 tracked Solo/Duo games lasting at least ten minutes, then applies the role filter. Five measured games are required per area. Ties meet the goal. The suggested focus has the lowest adjusted success rate, calculated as (goals met + 2) / (measured games + 4). This reduces the influence of smaller samples.</p>
      <p>Support games don’t count toward farming. Epic monster comparisons need at least one takedown by either player. A lead counts once per game using complete team snapshots. These patterns can guide practice but can’t explain why a match was lost.</p>
      <p>Tracking is saved on this browser for this player. It scores the first three qualifying games started after you chose the goal, within the 20-game window. Earlier imports don’t count.</p>
    </details>
  </div>;
}

export default function Coach({puuid}:{puuid:string}) {
  const {data,isLoading,isError,refetch} = useQuery({
    queryKey:["coach",puuid],
    queryFn:async ()=>(await api.get<{games:Game[]}>("/summoners/"+encodeURIComponent(puuid)+"/coach")).data,
    staleTime:120000,
  });
  if (isLoading) return <div role="status" className={s.loading}>Comparing your recent games…</div>;
  if (isError || !data) return <div role="alert" className={s.empty}>
    <p>Couldn’t load your coaching report.</p><button className={s.primary} onClick={()=>refetch()}>Retry</button>
  </div>;
  return <Report key={puuid} games={data.games} puuid={puuid}/>;
}
