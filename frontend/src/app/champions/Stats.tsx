import {useId} from "react";
import {Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis} from "recharts";
import {ChartNoAxesCombined} from "lucide-react";
import {delta, fmt, interval, percent, sampleSize, type Champion, type Sample} from "./data";
import s from "./Meta.module.css";

export function Grade({grade}:{grade:string|null}) {
  return <em className={s.grade} data-grade={grade} title={grade?"Tier "+grade:"Unrated · fewer than 10 games"}>{grade??"—"}</em>;
}
export function Confidence({row}:{row:Sample}) {
  const size=sampleSize(row.games);
  const title=size+" sample · 95% win rate interval "+interval(row);
  return <span className={s.confidence} title={title} aria-label={title} data-size={size}>
    <i/><i/><i/><i/>{size}</span>;
}
export function Sparkline({points}:{points:(Sample|null)[]}) {
  if(points.length<2) return null;
  const x=(i:number)=>2+76*i/(points.length-1);
  const y=(r:Sample)=>28-26*r.winrate/100;
  const path=points.map((r,i)=>r?(points[i-1]?"L":"M")+x(i)+","+y(r):"").join("");
  return <svg className={s.spark} viewBox="0 0 80 30" aria-hidden>
    <path d="M2,15H78" stroke="var(--border-soft)" strokeDasharray="3 2"/>
    <path d={path} fill="none" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.7"/>
    {points.map((r,i)=>r&&<circle key={i} cx={x(i)} cy={y(r)} r={i===points.length-1?2.3:1.3}
      fill="currentColor" opacity={r.games<10?.45:1}/>)}
  </svg>;
}

export function History({row,patches}:{row:Champion;patches:string[]}) {
  const id=useId();
  const data=patches.map((patch,i)=>({patch,...row.history[i]}));
  return <article className={s.card}>
    <div className={s.title}><h2><ChartNoAxesCombined/>Win rate by patch</h2>
      {row.change!==null&&<b className={row.change>=0?s.up:s.down}>{delta(row.change)}</b>}
    </div>
    <p>{patches.length>1?"Last "+patches.length+" tracked patches through "+patches.at(-1):"Patch "+patches[0]}
      {row.change!==null?" · Change from "+patches.at(-2):""}</p>
    <div className={s.chart}>
      {data.some(r=>r.games)?<ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <AreaChart data={data} margin={{top:9,right:20,left:-18,bottom:0}}>
          <defs><linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="var(--primary)" stopOpacity={.35}/>
            <stop offset="100%" stopColor="var(--primary)" stopOpacity={0}/>
          </linearGradient></defs>
          <CartesianGrid stroke="var(--border-soft)" vertical={false}/>
          <ReferenceLine y={50} stroke="var(--dim)" strokeDasharray="4 5"/>
          <XAxis dataKey="patch" tick={{fill:"var(--dim)",fontSize:11}} tickMargin={9} axisLine={false} tickLine={false} minTickGap={10} interval="preserveStartEnd"/>
          <YAxis domain={[0,100]} ticks={[0,25,50,75,100]} tick={{fill:"var(--dim)",fontSize:11}} tickFormatter={v=>v+"%"} tickLine={false} axisLine={false}/>
          <Tooltip cursor={{stroke:"var(--primary)",strokeDasharray:"3 3"}} content={({active,payload})=>{
            const point=payload?.[0]?.payload;
            return active&&point?<div className={s.tip}>Patch {point.patch}<strong>{percent(point.winrate)} · {fmt(point.games)} games</strong>
              {sampleSize(point.games)} sample</div>:null;
          }}/>
          <Area dataKey="winrate" type="linear" stroke="var(--primary)" strokeWidth={2.5}
            fill={"url(#"+id+")"} dot={{r:3,strokeWidth:1,fill:"var(--surface)"}} activeDot={{r:5}} animationDuration={600}/>
        </AreaChart>
      </ResponsiveContainer>:<p>No games in the recent patch window.</p>}
    </div>
    <details className={s.method}><summary>View game counts and win rates</summary>
      <div className={s.history}>{data.map(r=><div key={r.patch}><b>{r.patch}</b>
        <span>{r.games?fmt(r.games)+" games":"No games"}</span><b>{r.winrate!=null?percent(r.winrate):"—"}</b></div>)}</div>
    </details>
  </article>;
}
