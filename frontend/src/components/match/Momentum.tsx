import { useState } from "react";
import { ArrowRight, ChartNoAxesCombined, Swords } from "lucide-react";
import ChampionIcon from "@/components/ui/ChampionIconClient";
import { useChampionCatalog } from "@/lib/useChampionCatalog";
import { delta, format, roles, type Review } from "./review";
import s from "./Review.module.css";

type Props = {review: Review; minute: number; select: (minute: number) => void};

export function Momentum({review, minute, select}: Props) {
  const { curve, swings } = review;
  const [hover, setHover] = useState<number>();
  const last = curve.at(-1);
  if (!last || !last.minute) return <div className={s.panel}>No complete team gold snapshots.</div>;
  const max = Math.max(1000, ...curve.map(p => Math.abs(p.gold_diff)));
  const x = (m: number) => 600 * m / last.minute;
  const y = (gold: number) => 85 - 77 * gold / max;
  const points = curve.map(p => x(p.minute) + "," + y(p.gold_diff)).join(" ");
  const current = curve.find(p => p.minute >= (hover ?? minute)) ?? last;
  const side = current.gold_diff > 0 ? "Blue" : "Red";
  const active = current.minute;
  return <section className={s.panel}>
    <div className={s.heading}>
      <h2><ChartNoAxesCombined size={18}/> Gold lead</h2>
      <span className={current.gold_diff > 0 ? s.blue : s.red}>
        {active}m · {current.gold_diff ? side + " +" + format(Math.abs(current.gold_diff)) : "Even"}
      </span>
    </div>
    <div className={s.plot} onPointerLeave={() => setHover(undefined)}>
      <svg viewBox="0 0 600 170" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id="goldSides" x1="0" x2="0" y1="0" y2="170" gradientUnits="userSpaceOnUse">
            <stop offset="50%" stopColor="var(--blue)"/><stop offset="50%" stopColor="var(--red)"/>
          </linearGradient>
        </defs>
        {[8,46,85,124,162].map(n => <line key={n} x2="600" y1={n} y2={n} stroke="currentColor"
          opacity={n === 85 ? .4 : .12} strokeDasharray={n === 85 ? undefined : "4 4"}/>)}
        <polygon points={x(curve[0].minute)+",85 "+points+" 600,85"} fill="url(#goldSides)" opacity=".16"/>
        <polyline points={points} fill="none" stroke="url(#goldSides)" strokeWidth="2.5" strokeLinejoin="round"/>
        <line x1={x(active)} x2={x(active)} y2="170" stroke="currentColor" opacity=".6" strokeDasharray="3 3"/>
        {swings.map(p => <circle key={p.minute} cx={x(p.minute)} cy={y(p.after)}
          r="4" fill="var(--surface)" stroke="url(#goldSides)" strokeWidth="2"/>)}
        <circle cx={x(active)} cy={y(current.gold_diff)} r="5" fill="var(--foreground-strong)" stroke="var(--surface)" strokeWidth="2"/>
      </svg>
      <input type="range" min={0} max={last.minute} value={Math.min(minute,last.minute)}
        aria-label="Inspect gold lead" aria-valuetext={active + " minutes, blue minus red " + current.gold_diff}
        onPointerMove={e => {
          const rect = e.currentTarget.getBoundingClientRect();
          setHover(Math.round((e.clientX-rect.left)/rect.width*last.minute));
        }}
        onChange={e => {setHover(undefined);select(Number(e.target.value));}}/>
    </div>
    <div className={s.axis}>{[0,.25,.5,.75,1].map(n => <span key={n}>{Math.round(n*last.minute)}m</span>)}</div>
    <div className={s.totals}><span className={s.blue}>Blue · {format(current.blue_gold)}</span>
      <span>Gold at {active}m</span><span className={s.red}>{format(current.red_gold)} · Red</span></div>
    <h3 className={s.label}>Turning points · change in gold lead</h3>
    <div className={s.swings}>
      {swings.map(p => <button key={p.minute} aria-pressed={p.minute === minute} onClick={() => select(p.minute)}>
        <small>{p.minute-1}–{p.minute}m · {p.reversal ? "Lead flip" : "Swing"}</small>
        <strong className={p.change > 0 ? s.blue : s.red}>{p.change > 0 ? "Blue" : "Red"} +{format(Math.abs(p.change))}</strong>
        <span>Inspect <ArrowRight size={12}/></span>
      </button>)}
      {!swings.length && <p>No one-minute swing reached 500 gold.</p>}
    </div>
  </section>;
}

export function Lanes({review, puuid, select, minute}: Props & {puuid?: string}) {
  const {data} = useChampionCatalog();
  const me = review.players.find(p => p.puuid === puuid);
  const [choice, setChoice] = useState(me?.role);
  const [reverse, setReverse] = useState(me?.team === 200);
  const lane = review.lanes.find(l => l.role === choice) ?? review.lanes[0];
  if (!lane) return <section className={s.panel}>No verified lane pairs.</section>;
  const players = [lane.blue,lane.red].map(slot => review.players.find(p=>p.slot===slot)!);
  if (reverse) players.reverse();
  const sign = reverse ? -1 : 1;
  return <section className={s.panel}>
    <div className={s.heading}>
      <h2><Swords size={18}/> Lane matchup</h2>
      <button className={s.swap} onClick={() => setReverse(v => !v)}>Swap sides ⇄</button>
    </div>
    <div className={s.tabs}>{review.lanes.map(l =>
      <button key={l.role} aria-pressed={l.role === lane.role} onClick={() => setChoice(l.role)}>{roles[l.role]}</button>)}</div>
    <div className={s.duel}>
      {players.map(p => <div key={p.slot} className={p.team === 100 ? s.blue : s.red}>
        <ChampionIcon championId={p.champion} size={42}/>
        <div><strong>{data?.names[p.champion] || "#"+p.champion}</strong>
        <small>{p.team === 100 ? "Blue" : "Red"}{p.puuid === puuid && " · You"}</small></div>
      </div>)}
    </div>
    <div className={s.gapRow}><span>Minute</span><span>Gold</span><span>CS</span><span>XP</span></div>
    {[10,15,20].map(m => {
      const row = lane.points.find(p=>p.minute===m);
      return <button key={m} className={s.gapRow} disabled={!row} aria-pressed={minute === m}
        onClick={() => select(m)}>
        <b>{m}m</b>{(["gold","cs","xp"] as const).map(metric => {
          const n = row && sign*row[metric];
          return <span key={metric} className={!n ? "" : n > 0 ? s.gain : s.loss}>{n === undefined ? "—" : delta(n)}</span>;
        })}
      </button>;
    })}
    <p className={s.note}>Differences from the left champion’s perspective. Select a minute to inspect the lead.</p>
  </section>;
}
