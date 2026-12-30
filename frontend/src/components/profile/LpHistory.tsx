import { useState } from "react";
import { TrendingUp } from "lucide-react";
import type { RankHistoryPoint } from "@/lib/api";
import { number, rankName, rankValue } from "./history";
import s from "./History.module.css";

const stamp = (p:RankHistoryPoint) => new Date(p.captured_at).getTime();
const label = (p:RankHistoryPoint) => new Date(p.captured_at).toLocaleDateString("en-GB",{
  day:"numeric",month:"short",year:"numeric",timeZone:"UTC",
});
const describe = (p:RankHistoryPoint) => rankName(p)+" · "+number(p.league_points)+" LP";

function Chart({history}:{history:RankHistoryPoint[]}) {
  const [picked,setPicked] = useState<number>();
  const [windowDays,setWindowDays] = useState(0);
  const latest = history.at(-1);
  if (!latest) return <p>No snapshots saved for this queue yet. Refresh on a ranked day to start tracking.</p>;
  const points = history.filter(p=>!windowDays || stamp(p)>stamp(latest)-windowDays*86400000);
  const first = points[0];
  const values = points.map(rankValue);
  if (values.some(v=>v===null)) return <p>{describe(latest)} · Incomplete division history.</p>;
  const scores = values as number[];
  const low = Math.min(...scores), high = Math.max(...scores);
  const peak = points[scores.lastIndexOf(high)];
  const net = scores[scores.length-1]-scores[0];
  const center = (high+low)/2;
  const span = Math.max(high-low,40);
  const duration = stamp(latest)-stamp(first);
  const x = (p:RankHistoryPoint)=>duration ? 100*(stamp(p)-stamp(first))/duration : 50;
  const y = (score:number)=>50-76*(score-center)/span;
  const coords = points.map((p,i)=>x(p)+","+y(scores[i])).join(" ");
  const active = Math.min(picked ?? points.length-1,points.length-1);
  const current = points[active];
  return <>
    <div className={s.heading}>
      <div className={s.summary} aria-live="polite">
        <b>{describe(current)}</b> {label(current)}
      </div>
      <div className={s.toggle}>{[7,30,0].map(n=>
        <button key={n} aria-pressed={windowDays===n} onClick={()=>{setWindowDays(n);setPicked(undefined);}}>
          {n?n+"d":"All"}</button>)}</div>
    </div>
    {points.length===1 ? <p>One saved day. The curve starts when a second daily snapshot is recorded.</p> :
      <>
        <div className={s.graph}>
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <defs><linearGradient id="rankShade" x2="0" y2="1">
              <stop stopColor="var(--primary)" stopOpacity=".33"/><stop offset="1" stopColor="var(--primary)" stopOpacity="0"/>
            </linearGradient></defs>
            {[12,31,50,69,88].map(n=><line key={n} x2="100" y1={n} y2={n} stroke="var(--border-soft)" vectorEffect="non-scaling-stroke" strokeDasharray="5 6"/>)}
            <polygon points={"0,100 "+coords+" 100,100"} fill="url(#rankShade)"/>
            <polyline points={coords} fill="none" stroke="var(--primary)" strokeWidth="2.5" strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>
          </svg>
          <div className={s.guide} style={{left:x(current)+"%"}}/>
          {points.map((p,i)=>(points.length<40 || i===active) && <i key={p.captured_at}
            data-active={active===i} style={{left:x(p)+"%",top:y(scores[i])+"%"}}/>)}
          <input type="range" min={0} max={points.length-1} aria-label="Inspect LP history" value={active}
            aria-valuetext={label(current)+" "+describe(current)}
            onPointerMove={e=>{
              const rect=e.currentTarget.getBoundingClientRect();
              const pos=100*(e.clientX-rect.left)/rect.width;
              setPicked(points.reduce((best,p,i)=>Math.abs(x(p)-pos)<Math.abs(x(points[best])-pos)?i:best,0));
            }}
            onChange={e=>setPicked(Number(e.target.value))}/>
        </div>
        <div className={s.foot}><span>{label(first)}</span><span>{label(latest)}</span></div>
        <div className={s.stats}>
          <div><small>Net change</small><strong className={net<0?s.bad:s.good}>{net>0?"+":""}{number(net)} LP</strong></div>
          <div><small>Peak in range</small><strong>{describe(peak)}</strong></div>
          <div><small>Captured days</small><strong>{points.length}</strong></div>
        </div>
      </>}
    <p>Up to 365 daily UTC snapshots through {label(latest)}. Net change includes division crossings at 100 LP each. Master and higher share one LP scale. Gaps connect saved days only.</p>
  </>;
}

export default function LpHistory({solo,flex}:{solo:RankHistoryPoint[];flex:RankHistoryPoint[]}) {
  const [isFlex,setFlex] = useState(!solo.length && !!flex.length);
  return <section className={s.card}>
    <div className={s.heading}><h2><TrendingUp/> LP progression</h2>
      <div className={s.toggle}><button aria-pressed={!isFlex} onClick={()=>setFlex(false)}>Solo/Duo</button>
        <button aria-pressed={isFlex} onClick={()=>setFlex(true)}>Flex</button></div>
    </div>
    <Chart key={String(isFlex)} history={isFlex?flex:solo}/>
  </section>;
}
