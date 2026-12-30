"use client";

import { type CSSProperties, useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Globe2, Star, Trophy } from "lucide-react";
import { getLeaderboard } from "@/lib/api";
import { useFavorites, toggleFavoriteSummoner } from "@/lib/favoriteSummoners";
import { buildSummonerProfilePath, formatSummonerRegion } from "@/lib/summonerRoute";
import { REGIONS } from "./RegionSelect";

export default function Leaderboard() {
  const [region, setRegion] = useState("");
  const [expanded, setExpanded] = useState(false);
  const favorites = useFavorites();
  const {data, isError, refetch} = useQuery({
    queryKey: ["leaderboard", region],
    queryFn: () => getLeaderboard(region),
    staleTime: 120000,
  });
  return (
    <section id="leaderboard" aria-labelledby="leader-title">
      <div className="board-heading">
        <h2 id="leader-title"><Trophy size={22}/>Leaderboard</h2>
        <span>Tracked players · Ranked Solo/Duo</span>
        <label className="select-box">
          <Globe2 size={16}/>
          <select aria-label="Leaderboard region" value={region}
            onChange={e => { setRegion(e.target.value); setExpanded(false); }}>
            <option value="">All regions</option>
            {REGIONS.map(r => <option key={r.value} value={r.value}>{r.label}</option>)}
          </select>
          <ChevronDown size={16}/>
        </label>
      </div>
      <div className="board">
        <div className="board-grid board-labels" aria-hidden="true">
          <span>#</span><span>Player</span><span>Rank</span><span>LP</span>
          <span>Win rate</span><span>Last 5</span><span/>
        </div>
        {isError ? <p className="p-6">Rankings unavailable. <button className="text-primary" onClick={()=>refetch()}>Retry</button></p>
          : !data ? <div className="h-64 bg-surface2 animate-pulse"/>
          : !data.length ? <p className="p-6 text-dim">No tracked Solo/Duo ranks in this region yet.</p>
          : data.slice(0, expanded ? 25 : 5).map((player, index) => {
            const identity = {
              puuid: player.puuid, region: player.region, gameName: player.game_name,
              tagLine: player.tag_line, profileIconId: player.profileIconId,
            };
            const total = player.wins + player.losses;
            const rate = total ? Math.round(player.wins * 100 / total) : 0;
            const favorite = favorites.some(f => f.puuid === player.puuid);
            const tier = player.tier.toLowerCase();
            return <div key={player.puuid} className="board-row"
              style={{"--row-delay": Math.min(index < 5 ? index : index - 5, 6) * 55 + "ms"} as CSSProperties}>
              <Link className="board-grid" prefetch={false} href={buildSummonerProfilePath(identity)}>
                <span className="placing">{player.position}</span>
                <span className="board-player">
                  <Image src={`https://ddragon.leagueoflegends.com/cdn/16.8.1/img/profileicon/${player.profileIconId}.png`} alt="" width={38} height={38}/>
                  <span>{player.game_name}<small> #{player.tag_line}</small></span>
                  <b>{formatSummonerRegion(player.region).toUpperCase()}</b>
                </span>
                <span className="board-rank" title={player.tier + " " + (player.rank ?? "")}>
                  <Image src={`/ranked-emblems/${tier}.png`} width={42} height={42} alt={player.tier}/>
                  <span>{tier}{!["master","grandmaster","challenger"].includes(tier) && " " + (player.rank ?? "")}</span>
                </span>
                <span>{player.league_points.toLocaleString("en-US")} LP</span>
                <span className="board-rate" title={`${player.wins} wins, ${player.losses} losses`}>
                  <i><i style={{width: rate+"%"}}/></i>{total ? rate+"%" : "—"}
                </span>
                <span className="form-strip">{player.recent.map((win,i)=>
                  <b key={i} className={win ? "win":"loss"}>{win ? "W":"L"}</b>)}</span>
              </Link>
              <button aria-pressed={favorite} aria-label={`Favorite ${player.game_name}`}
                onClick={()=>toggleFavoriteSummoner(identity)}><Star size={17} fill={favorite ? "currentColor":"none"}/></button>
            </div>;
          })}
        {data && data.length > 5 && <button className="expand-board" aria-expanded={expanded}
          onClick={()=>setExpanded(!expanded)}>{expanded ? "Show fewer" : "Show all " + data.length + " players"} <ChevronDown size={15}/></button>}
      </div>
    </section>
  );
}
