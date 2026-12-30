import Link from "next/link";
import type { Game } from "@/components/profile/history";
import { formatDuration, formatRelativeTime, kdaColor } from "@/lib/utils";
import ChampionIconClient from "@/components/ui/ChampionIconClient";

const POSITION_SHORT: Record<string, string> = {
  TOP: "TOP",
  JUNGLE: "JGL",
  MIDDLE: "MID",
  BOTTOM: "BOT",
  UTILITY: "SUP",
  INVALID: "—",
};

interface MatchRowProps {
  match: Game;
  puuid?: string;
}

export default function MatchRow({ match, puuid }: MatchRowProps) {
  const kda = ((match.kills + match.assists) / Math.max(match.deaths, 1));
  const kdaStr = kda.toFixed(2);
  const position = POSITION_SHORT[match.individualPosition] ?? "—";
  const queryString = puuid ? `?puuid=${puuid}` : "";

  return (
    <Link prefetch={false} href={`/match/${match.gameId}${queryString}`}
      className={`match-row ${match.win ? "victory" : "defeat"}`}>
      <ChampionIconClient championId={match.championId} size={42}/>
      <div><strong>{match.win ? "Victory" : "Defeat"}</strong><small>{position}</small></div>
      <div>{match.kills} / {match.deaths} / {match.assists}<small className={kdaColor(kda)}>{kdaStr} KDA</small></div>
      <div>{match.cs_per_min ?? "—"}<small>CS/min</small></div>
      <div className="text-right">{formatDuration(match.gameDuration)}<small>{formatRelativeTime(match.gameStartTimestamp)}</small></div>
      <span aria-hidden="true">→</span>
    </Link>
  );
}
