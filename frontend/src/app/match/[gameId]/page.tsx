import Link from "next/link";
import { notFound } from "next/navigation";
import { isAxiosError } from "axios";
import { ArrowLeft } from "lucide-react";
import { getMatchDetail } from "@/lib/api";
import { buildSummonerProfilePath } from "@/lib/summonerRoute";
import MatchReview from "@/components/match/MatchReview";

interface Props {
  params: Promise<{ gameId: string }>;
  searchParams: Promise<{ puuid?: string; minute?: string; from?: string }>;
}

export default async function MatchPage({ params, searchParams }: Props) {
  const id = Number((await params).gameId);
  if (!Number.isSafeInteger(id) || id < 1) notFound();
  const { puuid, minute, from } = await searchParams;
  const match = await getMatchDetail(id).catch(error => {
    if (isAxiosError(error) && error.response?.status === 404) notFound();
    throw error;
  });
  const player = [...match.blue_team, ...match.red_team].find(p => p.puuid === puuid);
  const coached = from === "coach" && !!player;
  const requested = Number(minute);
  const initialMinute = Number.isInteger(requested) && requested >= 0 && requested*60 <= match.match.duration
    ? requested : undefined;
  const back = player ? buildSummonerProfilePath({
    puuid: player.puuid, region: player.identity?.region,
    gameName: player.identity?.game_name, tagLine: player.identity?.tag_line,
  }) : "/";
  return (
    <div className="flex flex-col gap-4">
      <Link href={coached ? back+"?tab=coach" : back} className="inline-flex items-center gap-2 text-sm text-dim hover:text-primary w-fit">
        <ArrowLeft size={15}/> {coached ? "Back to Coach" : player ? "Back to profile" : "Home"}
      </Link>
      <MatchReview key={id+"-"+initialMinute} id={id} match={match} puuid={player?.puuid} initialMinute={initialMinute}/>
    </div>
  );
}
