import { notFound, redirect } from "next/navigation";
import { isAxiosError } from "axios";
import PlayerImport from "@/components/profile/PlayerImport";
import { getSummoner, getStatsOverview } from "@/lib/api";
import ProfilePageContent from "@/components/profile/ProfilePageContent";
import { buildSummonerProfilePath } from "@/lib/summonerRoute";

interface ProfilePageProps {
  params: Promise<{ puuid: string }>;
  searchParams: Promise<{region?: string}>;
}

export default async function ProfilePage({ params, searchParams }: ProfilePageProps) {
  const { puuid } = await params;

  // fetch both in parallel
  const [summoner, stats] = await Promise.allSettled([
    getSummoner(puuid),
    getStatsOverview(puuid),
  ]);

  if (summoner.status === "rejected") {
    const {region} = await searchParams;
    if (region && isAxiosError(summoner.reason) && summoner.reason.response?.status === 404) {
      return <div className="profile-view"><section className="player-cover">
        <PlayerImport puuid={puuid} region={region}/>
      </section></div>;
    }
    notFound();
  }

  const summonerData = summoner.value;
  const statsData =
    stats.status === "fulfilled"
      ? stats.value
      : { total_games: 0, winrate: 0, avg_kda: 0, win_streak: 0, most_played_champion_id: null };
  const canonicalPath = buildSummonerProfilePath({
    puuid,
    region: summonerData.region,
    gameName: summonerData.game_name,
    tagLine: summonerData.tag_line,
  });

  if (!summonerData.preview && canonicalPath !== `/summoner/${puuid}`) {
    redirect(canonicalPath);
  }

  return (
    <ProfilePageContent puuid={puuid} summoner={summonerData} stats={statsData} />
  );
}
