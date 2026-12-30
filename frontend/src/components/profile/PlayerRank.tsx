"use client";

import Image from "next/image";
import { useQuery } from "@tanstack/react-query";
import { Star } from "lucide-react";
import { getRankedSummary, type Summoner } from "@/lib/api";
import { useFavorites, toggleFavoriteSummoner } from "@/lib/favoriteSummoners";

export function PlayerRank({puuid}: {puuid: string}) {
  const {data, isLoading} = useQuery({
    queryKey: ["ranked-summary", puuid],
    queryFn: () => getRankedSummary(puuid),
    staleTime: 600000,
    refetchOnWindowFocus: false,
  });
  const rank = data?.solo;
  if (!rank) return <span className="text-sm text-dim">{isLoading ? "Checking rank…" : "No Solo/Duo rank available"}</span>;
  return <div className="player-rank">
    <Image loading="eager" width={76} height={76} alt="" src={`/ranked-emblems/${rank.tier.toLowerCase()}.png`}/>
    <div><small>Ranked Solo/Duo{data?.solo_source === "snapshot" && " · Saved"}</small>
      <strong>{rank.tier.toLowerCase()} {!["MASTER","GRANDMASTER","CHALLENGER"].includes(rank.tier) && rank.rank}</strong>
      <span>{rank.league_points} LP · {rank.wins}W {rank.losses}L</span>
    </div>
  </div>;
}

export function FavoritePlayer({summoner}: {summoner: Summoner}) {
  const active = useFavorites().some(f=>f.puuid === summoner.puuid);
  const {puuid, game_name, tag_line, region, profileIconId, summonerLevel} = summoner;
  if (!game_name || !tag_line) return null;
  return <button aria-pressed={active} aria-label="Favorite player" onClick={()=>toggleFavoriteSummoner({
    puuid, gameName:game_name, tagLine:tag_line, region, profileIconId, summonerLevel,
  })}><Star size={19} fill={active ? "currentColor":"none"}/></button>;
}
