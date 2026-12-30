import Image from "next/image";
import { Activity, Crosshair, Flame, Trophy } from "lucide-react";
import { FavoritePlayer, PlayerRank } from "./PlayerRank";
import TiltBanner from "@/components/ml/TiltBanner";
import DataFreshnessBadge from "@/components/ui/DataFreshnessBadge";
import CurrentSummonerTracker from "./CurrentSummonerTracker";
import RefreshButton from "./RefreshButton";
import LiveGame from "./LiveGame";
import PlayerImport from "./PlayerImport";
import Tabs from "./Tabs";
import type { StatsOverview, Summoner } from "@/lib/api";
import { formatSummonerDisplayName, formatSummonerRegion } from "@/lib/summonerRoute";

export default function ProfilePageContent({
  puuid,
  summoner,
  stats,
}: {
  puuid: string;
  summoner: Summoner;
  stats: StatsOverview;
}) {
  const preview = summoner.preview;
  const displayName = formatSummonerDisplayName({
    puuid,
    gameName: summoner.game_name,
    tagLine: summoner.tag_line,
  });
  const profileIconUrl = `https://ddragon.leagueoflegends.com/cdn/16.8.1/img/profileicon/${summoner.profileIconId}.png`;
  const statsList = [
    {label:"Tracked games", value:stats.total_games, icon: Activity},
    {label:"Win rate", value:stats.winrate.toFixed(1)+"%", icon:Trophy},
    {label:"Average KDA", value:stats.avg_kda.toFixed(2), icon:Crosshair},
    {label:"Current streak", value:stats.win_streak > 0 ? stats.win_streak+"W" : stats.loss_streak ? stats.loss_streak+"L" : "—", icon:Flame},
  ];
  return (
    <div className="profile-view">
      {!preview && <CurrentSummonerTracker puuid={puuid} region={summoner.region} gameName={summoner.game_name} tagLine={summoner.tag_line}/>}
      <section className="player-cover">
        <div className="player-head">
          <div className="player-identity">
            <Image src={profileIconUrl} width={84} height={84} alt="" loading="eager"/>
            <div className="min-w-0">
              <small>{formatSummonerRegion(summoner.region).toUpperCase()} · {preview ? "New player" : `Level ${summoner.summonerLevel}`}</small>
              <h1>{summoner.game_name || displayName}{summoner.tag_line && <span> #{summoner.tag_line}</span>}
                {!preview && <FavoritePlayer summoner={summoner}/>}
              </h1>
              {!preview && <DataFreshnessBadge puuid={puuid} compact/>}
            </div>
          </div>
          {!preview && <PlayerRank puuid={puuid}/>}
          {!preview && <RefreshButton puuid={puuid}/>}
        </div>
        <LiveGame key={puuid} puuid={puuid}/>
        <PlayerImport puuid={puuid} region={preview ? summoner.region : undefined}/>
        <dl>{statsList.map(({label,value,icon:Icon})=><div key={label}>
          <dt><Icon size={16}/>{label}</dt><dd>{preview && !stats.total_games && label !== "Tracked games" ? "—" : value}</dd>
        </div>)}</dl>
        {!!stats.recent?.length && <div className="recent-results">
          <b>Recent form</b>
          <div>{stats.recent.slice().reverse().map((win,i)=><span key={i} className={win?"positive":"negative"}>{win?"W":"L"}</span>)}</div>
          <small>Latest →</small>
        </div>}
      </section>
      {!preview && <TiltBanner puuid={puuid} />}
      {(!preview || stats.total_games > 0) && <Tabs key={puuid} puuid={puuid} preview={preview}/>}
    </div>
  );
}
