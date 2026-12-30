"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BarChart3, Medal, Timer } from "lucide-react";
import api, { type MatchDetail, type MatchParticipant } from "@/lib/api";
import { useChampionCatalog } from "@/lib/useChampionCatalog";
import { buildSummonerProfilePath } from "@/lib/summonerRoute";
import ChampionIcon from "@/components/ui/ChampionIconClient";
import DataFreshnessBadge from "@/components/ui/DataFreshnessBadge";
import ParticipantIdentity from "./ParticipantIdentity";
import { Lanes, Momentum } from "./Momentum";
import EventLog from "./EventLog";
import Timeline from "./Timeline";
import { clock, format, roles, type GameEvent, type Review } from "./review";
import s from "./Review.module.css";

const total = (team:MatchParticipant[], field:"kills"|"goldEarned"|"totalDamageDealtToChampions") =>
  team.reduce((sum,p)=>sum+p[field],0);

function objectiveTotals(match: MatchDetail, events?: GameEvent[] | null) {
  const rows = [
    ["Dragons", "dragons", "DRAGON"], ["Barons", "barons", "BARON_NASHOR"],
    ["Heralds", "heralds", "RIFTHERALD"], ["Turrets", "turrets", "TOWER_BUILDING"],
  ] as const;
  return rows.map(([label, key, target]) => {
    const captures = events?.filter(e => e.kind === "objective" &&
      (e.target === target || (key === "dragons" && e.target.endsWith("_DRAGON"))));
    const values = captures && !captures.some(e => e.kind==="objective" && !e.team)
      ? [100, 200].map(side => captures.filter(e=>e.kind==="objective" && e.team===side).length)
      : null;
    return { label, estimated: !values, blue: values?.[0] ?? match.objectives.blue[key],
      red: values?.[1] ?? match.objectives.red[key] };
  });
}

export default function MatchReview({id,match,puuid,initialMinute}:{
  id:number; match:MatchDetail; puuid?:string; initialMinute?:number;
}) {
  const {data:catalog} = useChampionCatalog();
  const {data, isLoading, isError, refetch} = useQuery({
    queryKey:["review",id], staleTime:300000,
    queryFn:async ()=>(await api.get<Review>("/matches/"+id+"/review")).data,
  });
  const [picked,select] = useState<number | undefined>(initialMinute);
  const strongest = data?.swings.reduce<number|undefined>((best,point,i,rows)=>
    best===undefined || Math.abs(point.change)>Math.abs(rows[best].change) ? i : best, undefined);
  const minute = picked ?? (strongest!==undefined ? data?.swings[strongest].minute : undefined) ??
    data?.curve.at(-1)?.minute ?? Math.floor(match.match.duration/60);
  const {blue_team:blue, red_team:red, match:game} = match;
  const region = game.riot_match_id?.split("_")[0].toLowerCase() ||
    [...blue,...red].find(p=>p.identity?.region)?.identity?.region;
  const maxDamage = Math.max(1,...[...blue,...red].map(p=>p.totalDamageDealtToChampions));
  const role = (p:MatchParticipant) => data?.players.find(x=>x.puuid===p.puuid)?.role || p.individualPosition;
  const order = Object.keys(roles);
  const objectives = objectiveTotals(match, data?.events);
  const awards = (["MVP","ACE"] as const).map(badge =>
    [...blue,...red].find(p => data?.grades[p.puuid]?.badge === badge));
  function row(p:MatchParticipant) {
    const grade = data?.grades[p.puuid];
    const identity = p.identity;
    const href = identity ? buildSummonerProfilePath({
      puuid:p.puuid, region:identity.region, gameName:identity.game_name, tagLine:identity.tag_line,
    }) : null;
    const label = roles[role(p)] ?? role(p);
    const cohort = grade && (grade.tier || "All ranks");
    return <tr key={p.puuid} className={puuid===p.puuid?s.me:undefined}>
      <td><div className={s.player}>
        <ChampionIcon championId={p.championId} size={38}/>
        <ParticipantIdentity puuid={p.puuid} initialGameName={identity?.game_name || catalog?.names[p.championId] || "Untracked"}
          initialTagLine={identity?.tag_line} initialProfileHref={href} matchRegion={region}
          roleLabel={label} roleAccent="var(--primary)" isCurrentPlayer={puuid===p.puuid}/>
      </div></td>
      <td>{grade ? <div className={s.grade}>
        <div><strong>{grade.grade}</strong> {grade.score.toFixed(1)}
        {grade.badge && <b data-badge={grade.badge}>{grade.badge}</b>}</div>
        <small title={format(grade.sample)+" "+label+" games"}>{cohort} · {format(grade.sample)}</small>
      </div> : "—"}</td>
      <td>{p.kills} / {p.deaths} / {p.assists}<small>{p.kill_participation.toFixed(0)}% KP</small></td>
      <td>{format(p.totalDamageDealtToChampions)}<small>{Math.round(p.damage_share*100)}% share</small>
        <i style={{width:Math.max(0,100*p.totalDamageDealtToChampions/maxDamage)+"%"}}/></td>
      <td>{format(p.goldEarned)}<small>{p.cs_per_min.toFixed(1)} CS/min</small></td>
      <td>{p.visionScore}</td>
    </tr>;
  }
  return <div className={s.review}>
    <header className={s.banner}>
      <div><div className={s.label}>Match review · Patch {game.patch ?? "—"}</div>
        <h1><span className={game.winning_team===100?s.blue:s.red}>{game.winning_team===100?"Blue":"Red"} victory</span>
          <span className={s.score}>{total(blue,"kills")} <em>–</em> {total(red,"kills")}</span></h1>
        <div className={s.meta}><Timer size={14}/>{clock(game.duration)} · {game.riot_match_id ?? id} · Blue vs Red</div>
      </div>
      <div className={s.awards}>
        {awards.map(p => p && <a key={p.puuid} href="#scoreboard">
          <ChampionIcon championId={p.championId} size={38}/>
          <div><small>{data?.grades[p.puuid]?.badge} · {data?.grades[p.puuid]?.grade}</small>
            <strong>{catalog?.names[p.championId] ?? "#"+p.championId}</strong></div>
        </a>)}
      </div>
      {puuid && <div className={s.fresh}><DataFreshnessBadge compact puuid={puuid} timelineMissing={!!data&&!data.curve.length}/></div>}
    </header>
    {isLoading && <div role="status" className={s.loading}>Comparing the lanes and calculating grades…</div>}
    {isError && <div className={s.panel} role="alert">Match analysis unavailable. <button className={s.swap} onClick={()=>refetch()}>Retry</button></div>}
    {data && <>
      <div className={s.grid}>
        <Momentum review={data} minute={minute} select={select}/>
        <Lanes review={data} puuid={puuid} minute={minute} select={select}/>
      </div>
      <section className={s.panel}>
        <div className={s.heading}><h2><BarChart3 size={18}/> Minute {minute}</h2><span>Player comparison</span></div>
        <Timeline gameId={id} puuid={puuid} minute={minute} onMinute={select}/>
      </section>
      <EventLog id={id} review={data} minute={minute} select={select} puuid={puuid}/>
    </>}
    <section className={s.panel} id="scoreboard">
      <div className={s.heading}><h2><Medal size={18}/> Scoreboard</h2><span>Ranked Solo/Duo</span></div>
      <details className={s.method}>
        <summary>How Farsight grades work</summary>
        <p>Each row shows the reference tier and number of games. We compare players with their role and latest tracked tier, falling back to all ranks in that role if the tier is unknown or has fewer than 30 samples. Games under 10 minutes are ungraded.</p>
        <p>We weight log KDA, kill participation, damage/min, gold/min and vision/min at 30 / 20 / 20 / 20 / 10%. Support weights are 25 / 25 / 10 / 10 / 30%. An average performance scores 60. Each weighted standard deviation adds 22 points.</p>
        <p>S+ ≥ 92 · S ≥ 82 · A ≥ 70 · B ≥ 55 · C ≥ 40 · D below 40. MVP and ACE go to the highest scores on the winning and losing teams when all five players on that team have grades. These are Farsight estimates.</p>
      </details>
      {[blue,red].map((team,i)=><div key={i} className={s.team} data-team={i?"red":"blue"}>
        <div className={s.teamTitle}><strong>{i?"Red":"Blue"} team · {total(team,"kills")} kills</strong>
          <span>{format(total(team,"goldEarned"))} gold · {format(total(team,"totalDamageDealtToChampions"))} damage</span></div>
        <div className={s.scroll}><table>
          <thead><tr>{["Player","Grade","K / D / A","Damage","Gold","Vision"].map(t=><th key={t}>{t}</th>)}</tr></thead>
          <tbody>{[...team].sort((a,b)=>order.indexOf(role(a))-order.indexOf(role(b))).map(row)}</tbody>
        </table></div>
      </div>)}
      <div className={s.objectives}>
        {objectives.map(o=>
          <span key={o.label}>{o.label}{o.estimated && "*"} <b className={s.blue}>{o.blue}</b> / <b className={s.red}>{o.red}</b></span>)}
        <span>Plates* <b className={s.blue}>{match.objectives.blue.plates}</b> / <b className={s.red}>{match.objectives.red.plates}</b></span>
      </div>
      <p className={s.note}>Blue / red totals. * Estimated from participant challenges. Shared takedowns can undercount totals.</p>
    </section>
  </div>;
}
