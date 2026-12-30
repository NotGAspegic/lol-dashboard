import { useState } from "react";
import Link from "next/link";
import { ArrowUpRight, Award, Check, Crown, LockKeyhole, Users } from "lucide-react";
import ChampionIcon from "@/components/ui/ChampionIconClient";
import { useChampionCatalog } from "@/lib/useChampionCatalog";
import { buildSummonerProfilePath } from "@/lib/summonerRoute";
import { pct, personalBests, type Game, type Peer } from "./history";
import s from "./History.module.css";

function matchLink(id:number, puuid:string) {
  return "/match/"+id+"?puuid="+encodeURIComponent(puuid);
}

export function Encounters({peers,puuid}:{peers:Peer[];puuid:string}) {
  const [allies,setAllies] = useState(true);
  const [expanded,setExpanded] = useState(false);
  const {data} = useChampionCatalog();
  const group = peers.filter(p=>p.ally===allies);
  return <section className={s.card}>
    <div className={s.heading}><h2><Users/> Familiar players</h2>
      <div className={s.toggle}>{[true,false].map(side=>
        <button key={String(side)} aria-pressed={allies===side} onClick={()=>{setAllies(side);setExpanded(false);}}>
          {side?"With":"Against"}</button>)}</div>
    </div>
    <p>{allies?"Teammates":"Opponents"} in two or more games. Results are from this profile’s perspective.</p>
    <div className={s.peers}>
      {group.slice(0,expanded?10:5).map((player,i)=>{
        const href = player.game_name && player.tag_line && player.region
          ? buildSummonerProfilePath({puuid:player.puuid,region:player.region,gameName:player.game_name,tagLine:player.tag_line})
          : "/summoner/"+encodeURIComponent(player.puuid)+(player.region?"?region="+encodeURIComponent(player.region):"");
        const champion = data?.names[player.champion] || "#"+player.champion;
        return <div key={player.puuid}>
          <Link href={href} prefetch={false} target="_blank" rel="noopener noreferrer">
            <ChampionIcon championId={player.champion} size={34}/>
            <div><strong>{player.game_name || "Player "+(i+1)+" · "+champion}</strong>
              <small>{player.tag_line ? "#"+player.tag_line : "Open to import"} ↗</small></div>
          </Link>
          <div className={s.rates}><b className={player.wins*2>=player.games?s.good:s.bad}>{pct(player.wins,player.games)}</b>
            <small>{player.wins}W {player.games-player.wins}L</small></div>
          <Link href={matchLink(player.latest,puuid)} prefetch={false} title="Most recent shared match"
            aria-label={"Most recent shared match with "+(player.game_name||champion)}><ArrowUpRight size={17}/></Link>
        </div>;
      })}
    </div>
    {!group.length && <p>No repeat {allies?"teammates":"opponents"} yet.</p>}
    {group.length>5 && <button className={s.more} onClick={()=>setExpanded(!expanded)}>
      {expanded?"Show fewer":"Show top "+group.length}</button>}
  </section>;
}

export function Records({games,puuid}:{games:Game[];puuid:string}) {
  const {records,milestones,longest,eligible} = personalBests(games);
  const {data} = useChampionCatalog();
  if (!eligible) return <p className={s.card}>Records need at least one tracked Solo/Duo game lasting five minutes.</p>;
  return <div className={s.stack}>
    <section className={s.card}>
      <div className={s.heading}><h2><Crown/> Personal records</h2>
        <span>Best tracked streak · {longest} wins</span></div>
      <p>Across {eligible} tracked Solo/Duo games lasting at least five minutes. Open a record to review the match.</p>
      <div className={s.records}>
        {records.map(({label,game:g,value})=><Link key={label} href={matchLink(g.gameId,puuid)} prefetch={false}>
          <div>{label} <ArrowUpRight size={15}/></div>
          <b>{value}</b>
          <div><ChampionIcon championId={g.championId} size={28}/>
            <strong>{data?.names[g.championId] || "#"+g.championId}</strong>
            <span className={g.win?s.good:s.bad}>{g.kills}/{g.deaths}/{g.assists}</span></div>
          <small>{new Date(g.gameStartTimestamp).toLocaleDateString("en-GB",{dateStyle:"medium"})} · Patch {g.patch}</small>
        </Link>)}
      </div>
    </section>
    <section className={s.card}>
      <div className={s.heading}><h2><Award/> Achievements</h2>
        <span>{milestones.filter(m=>m.value>=m.goal).length} / {milestones.length} earned</span></div>
      <div className={s.records}>
        {milestones.map(m=>{
          const earned = m.value>=m.goal;
          return <div key={m.label} className={s.medal} data-earned={earned}>
            <strong>{earned?<Check/>:<LockKeyhole/>}{m.label}</strong>
            <p>{m.goal} {m.detail}</p>
            <progress aria-label={m.label} value={Math.min(m.value,m.goal)} max={m.goal}/>
            <small>{earned?"Earned":m.value+" / "+m.goal}</small>
          </div>;
        })}
      </div>
    </section>
  </div>;
}
