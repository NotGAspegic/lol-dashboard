"use client";

import Image from "next/image";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Activity, Flame, Shield, Swords, TrendingUp, UserRound } from "lucide-react";

import { apex } from "./history";
import LpHistory from "./LpHistory";
import Card from "@/components/ui/Card";
import {
  getRankedSummary,
  RankHistoryPoint,
  RankedQueueSummary,
  RankedTrendPoint,
  RoleSummary,
} from "@/lib/api";

const ROLE_META: Record<string, { short: string; label: string; accent: string }> = {
  TOP: { short: "TOP", label: "Top", accent: "#4DB8FF" },
  JUNGLE: { short: "JGL", label: "Jungle", accent: "#34C759" },
  MIDDLE: { short: "MID", label: "Mid", accent: "#C86BFF" },
  BOTTOM: { short: "BOT", label: "Bot", accent: "#E8523C" },
  UTILITY: { short: "SUP", label: "Support", accent: "#45C5A1" },
};

function tierAccent(tier?: string | null): string {
  switch ((tier ?? "").toUpperCase()) {
    case "IRON":
      return "#7B8798";
    case "BRONZE":
      return "#B77958";
    case "SILVER":
      return "#A9B7D0";
    case "GOLD":
      return "#D9B14A";
    case "PLATINUM":
      return "#45C5A1";
    case "EMERALD":
      return "#34C759";
    case "DIAMOND":
      return "#4DB8FF";
    case "MASTER":
      return "#C86BFF";
    case "GRANDMASTER":
      return "#FF6A8A";
    case "CHALLENGER":
      return "#6EE7FF";
    default:
      return "#1E9BE8";
  }
}

function formatTierName(queue: RankedQueueSummary): string {
  const tier = queue.tier.charAt(0) + queue.tier.slice(1).toLowerCase();
  return queue.rank && !apex(queue.tier) ? `${tier} ${queue.rank}` : tier;
}

function countSnapshotDays(history: RankHistoryPoint[]): number {
  return new Set(
    history.map((point) => {
      const date = new Date(point.captured_at);
      if (Number.isNaN(date.getTime())) return point.captured_at;
      return `${date.getUTCFullYear()}-${date.getUTCMonth()}-${date.getUTCDate()}`;
    })
  ).size;
}

function emblemAssetPath(tier: string): string {
  return `/ranked-emblems/${tier.toLowerCase()}.png`;
}

function positionAssetPath(tier: string | null | undefined, role: string): string | null {
  const tierLabelMap: Record<string, string> = {
    IRON: "Iron",
    BRONZE: "Bronze",
    SILVER: "Silver",
    GOLD: "Gold",
    PLATINUM: "Plat",
    DIAMOND: "Diamond",
    MASTER: "Master",
    GRANDMASTER: "Grandmaster",
    CHALLENGER: "Challenger",
  };
  const roleLabelMap: Record<string, string> = {
    TOP: "Top",
    JUNGLE: "Jungle",
    MIDDLE: "Mid",
    BOTTOM: "Bot",
    UTILITY: "Support",
  };

  const tierLabel = tier ? tierLabelMap[tier.toUpperCase()] : null;
  const roleLabel = roleLabelMap[role];
  if (!tierLabel || !roleLabel) return null;

  return `/ranked-positions/Position_${tierLabel}-${roleLabel}.png`;
}

function crestLabel(queue: RankedQueueSummary): string {
  if (queue.tier.toUpperCase() === "GRANDMASTER") return "GM";
  if (queue.tier.toUpperCase() === "CHALLENGER") return "CH";
  return queue.tier.slice(0, 2).toUpperCase();
}

function RoleLabel({ role }: { role: string }) {
  return ROLE_META[role]?.label ?? role;
}

function RoleBadge({
  role,
  tier,
  isFavorite,
}: {
  role: string;
  tier: string | null;
  isFavorite: boolean;
}) {
  const [imageMissing, setImageMissing] = useState(false);
  const meta = ROLE_META[role] ?? { short: role, label: role, accent: "#1E9BE8" };
  const assetPath = positionAssetPath(tier, role);

  if (!assetPath || imageMissing) {
    return (
      <div
        className="flex h-11 w-11 items-center justify-center rounded-md border text-[11px] font-mono font-semibold"
        style={{
          borderColor: `${meta.accent}55`,
          color: meta.accent,
          background: isFavorite ? `${meta.accent}12` : "rgba(13,30,58,0.48)",
          boxShadow: isFavorite ? `0 0 18px ${meta.accent}22` : "none",
        }}
      >
        {meta.short}
      </div>
    );
  }

  return (
    <div
      className="relative h-11 w-11 overflow-hidden rounded-md"
      style={{
        background: isFavorite ? `${meta.accent}12` : "rgba(13,30,58,0.48)",
        boxShadow: isFavorite ? `0 0 18px ${meta.accent}22` : "none",
      }}
    >
      <Image
        src={assetPath}
        alt={`${meta.label} ranked position`}
        fill
        className="object-contain p-1.5"
        sizes="44px"
        onError={() => setImageMissing(true)}
      />
    </div>
  );
}

function RankEmblem({
  queue,
  compact = false,
}: {
  queue: RankedQueueSummary;
  compact?: boolean;
}) {
  const [imageMissing, setImageMissing] = useState(false);
  const accent = tierAccent(queue.tier);
  const size = compact ? 80 : 96;

  if (imageMissing) {
    return (
      <div
        className="flex items-center justify-center rounded-2xl border text-lg font-bold uppercase tracking-wide"
        style={{
          width: size,
          height: size,
          color: accent,
          borderColor: `${accent}66`,
          background: `radial-gradient(circle at 30% 20%, ${accent}22 0%, rgba(13,30,58,0.88) 65%)`,
          boxShadow: `0 0 28px ${accent}18`,
        }}
      >
        {crestLabel(queue)}
      </div>
    );
  }

  return (
    <div
      className="relative overflow-hidden rounded-2xl"
      style={{
        width: size,
        height: size,
        filter: "drop-shadow(0 0 16px rgba(0,0,0,0.35))",
      }}
    >
      <Image
        src={emblemAssetPath(queue.tier)}
        alt={`${queue.tier} emblem`}
        fill
        sizes={compact ? "80px" : "96px"}
        className="object-contain"
        onError={() => setImageMissing(true)}
      />
    </div>
  );
}

function getLpProgress(queue: RankedQueueSummary): {
  percent: number;
  leftLabel: string;
  rightLabel: string;
  centerLabel: string;
} {
  return {
    percent: Math.max(0, Math.min(100, queue.league_points)),
    leftLabel: "0 LP",
    rightLabel: "100 LP",
    centerLabel: `${queue.league_points} LP`,
  };
}

function RecentFormSparkline({
  trend,
  color,
}: {
  trend: RankedTrendPoint[];
  color: string;
}) {
  if (trend.length === 0) {
    return (
      <div className="flex h-36 items-center justify-center rounded-lg border border-primary/10 bg-surface/40 text-xs font-mono text-dim">
        Not enough tracked games yet
      </div>
    );
  }

  const values = trend.map((point) => point.net_wins);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = Math.max(max - min, 1);
  const width = 520;
  const height = 144;
  const step = trend.length === 1 ? 0 : width / (trend.length - 1);

  const points = trend
    .map((point, index) => {
      const x = index * step;
      const normalized = (point.net_wins - min) / range;
      const y = height - normalized * (height - 12) - 6;
      return `${x},${y}`;
    })
    .join(" ");

  return (
    <div className="rounded-lg border border-primary/10 p-3" style={{ background: "var(--panel-strong)" }}>
      <svg viewBox={`0 0 ${width} ${height}`} className="h-36 w-full">
        <line x1="0" y1={height - 8} x2={width} y2={height - 8} stroke="color-mix(in srgb, var(--chart-axis) 45%, transparent)" strokeDasharray="4 4" />
        <polyline
          fill="none"
          stroke={color}
          strokeWidth="3"
          strokeLinejoin="round"
          strokeLinecap="round"
          points={points}
        />
      </svg>
      <div className="mt-2 flex items-center justify-between text-[11px] font-mono uppercase tracking-wide text-dim">
        <span>Older</span>
        <span>Latest {trend.length}</span>
      </div>
    </div>
  );
}

function QueueStatusPills({ queue }: { queue: RankedQueueSummary }) {
  const pills = [
    queue.hot_streak ? "Hot streak" : null,
    queue.fresh_blood ? "Fresh blood" : null,
    queue.veteran ? "Veteran" : null,
    queue.inactive ? "Inactive" : null,
  ].filter(Boolean);

  if (pills.length === 0) return null;

  return (
    <div className="flex flex-wrap gap-2">
      {pills.map((pill) => (
        <span
          key={pill}
          className="rounded-full border border-primary/15 bg-surface2 px-2.5 py-1 text-[11px] font-mono uppercase tracking-wide text-dim"
        >
          {pill}
        </span>
      ))}
    </div>
  );
}

function RankedCoverageStrip({
  snapshotDays,
  snapshots,
  trackedGames,
  liveSource,
  recentGames,
}: {
  snapshotDays: number;
  snapshots: number;
  trackedGames: number;
  liveSource: string;
  recentGames: number;
}) {
  const coverageTone =
    snapshotDays >= 7 ? "text-green-300" : snapshotDays >= 3 ? "text-cyan-300" : "text-amber-300";
  const liveSourceLabel =
    liveSource === "live" ? "Live Riot" : liveSource === "snapshot" ? "Stored snapshot" : "Unavailable";

  return (
    <div className="grid gap-2 md:grid-cols-2 2xl:grid-cols-4">
      <div className="min-w-0 rounded-lg border border-primary/10 bg-surface2/45 p-3">
        <div className="text-[11px] font-mono uppercase tracking-wide text-dim">Snapshot Days</div>
        <div className={`mt-1 text-lg font-semibold ${coverageTone}`}>{snapshotDays}</div>
        <div className="text-[11px] text-dim">{snapshots} total captures</div>
      </div>
      <div className="min-w-0 rounded-lg border border-primary/10 bg-surface2/45 p-3">
        <div className="text-[11px] font-mono uppercase tracking-wide text-dim">Tracked Ranked</div>
        <div className="mt-1 text-lg font-semibold text-white">{trackedGames}</div>
        <div className="text-[11px] text-dim">{recentGames} games in last 30d</div>
      </div>
      <div className="min-w-0 rounded-lg border border-primary/10 bg-surface2/45 p-3">
        <div className="text-[11px] font-mono uppercase tracking-wide text-dim">LP Chart Mode</div>
        <div className="mt-1 text-lg font-semibold text-white">
          {snapshotDays >= 2 ? "Trend" : snapshotDays >= 1 ? "Snapshot" : "Pending"}
        </div>
        <div className="text-[11px] text-dim">
          {snapshotDays >= 2 ? "Daily rank history" : "Collecting daily coverage"}
        </div>
      </div>
      <div className="min-w-0 rounded-lg border border-primary/10 bg-surface2/45 p-3">
        <div className="text-[11px] font-mono uppercase tracking-wide text-dim">Live Queue Source</div>
        <div className="mt-1 break-words text-base font-semibold text-white xl:text-lg">{liveSourceLabel}</div>
        <div className="text-[11px] text-dim">
          {liveSource === "live" ? "Fresh queue lookup from Riot" : "Falling back to tracked rank state"}
        </div>
      </div>
    </div>
  );
}

function TopRolesCard({
  favoriteRole,
  roles,
  tier,
}: {
  favoriteRole: string | null;
  roles: RoleSummary[];
  tier: string | null;
}) {
  const visibleRoles = roles.slice(0, 5);

  return (
    <Card className="flex min-h-[210px] flex-col gap-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <UserRound className="h-4 w-4 text-primary" />
          <span className="text-sm font-semibold text-white">Top Roles</span>
        </div>
        <span className="text-xs font-mono uppercase tracking-wide text-dim">
          {favoriteRole ? `Fav: ${ROLE_META[favoriteRole]?.short ?? favoriteRole}` : "Tracked ranked"}
        </span>
      </div>

      {visibleRoles.length > 0 ? (
        <>
          <div className="flex min-h-[92px] items-end gap-3 rounded-lg border border-primary/10 px-3 pb-3 pt-4" style={{ background: "var(--panel-strong)" }}>
            {visibleRoles.map((role) => {
              const meta = ROLE_META[role.role] ?? { short: role.role, label: role.role, accent: "#1E9BE8" };
              const height = Math.max(12, Math.round(role.share * 0.72));
              const isFavorite = favoriteRole === role.role;

              return (
                <div key={role.role} className="flex flex-1 flex-col items-center gap-2">
                  <div className="text-[11px] font-mono text-dim">
                    {role.games}
                  </div>
                  <div className="flex h-16 items-end">
                    <div
                      className="w-4 rounded-t-sm transition-[height] duration-500 ease-in-out"
                      style={{
                        height,
                        background: meta.accent,
                        boxShadow: isFavorite ? `0 0 14px ${meta.accent}66` : "none",
                      }}
                    />
                  </div>
                </div>
              );
            })}
          </div>

          <div className="grid grid-cols-5 gap-2">
            {visibleRoles.map((role) => {
              const isFavorite = favoriteRole === role.role;
              return (
                <div key={role.role} className="flex flex-col items-center gap-1 text-center">
                  <RoleBadge role={role.role} tier={tier} isFavorite={isFavorite} />
                  <div className="text-[11px] font-mono text-dim">{role.share.toFixed(0)}%</div>
                </div>
              );
            })}
          </div>

          <div className="grid gap-2 sm:grid-cols-2">
            {visibleRoles.slice(0, 2).map((role) => (
              <div key={role.role} className="rounded-lg border border-primary/10 bg-surface2/45 p-3">
                <div className="flex items-center justify-between text-xs font-mono uppercase tracking-wide text-dim">
                  <span><RoleLabel role={role.role} /></span>
                  <span>{role.games}G</span>
                </div>
                <div className="mt-1 text-sm font-semibold text-white">
                  {role.winrate.toFixed(1)}% WR
                </div>
                <div className="text-xs text-dim">{role.avg_kda.toFixed(2)} KDA</div>
              </div>
            ))}
          </div>
        </>
      ) : (
        <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-primary/15 px-4 text-center text-sm text-dim" style={{ background: "var(--panel-soft)" }}>
          Play more ranked across roles to build a role profile.
        </div>
      )}
    </Card>
  );
}

function QueueCard({
  label,
  queue,
  compact = false,
  emptyMessage,
  source = "unavailable",
}: {
  label: string;
  queue: RankedQueueSummary | null;
  compact?: boolean;
  emptyMessage?: string;
  source?: string;
}) {
  if (!queue) {
    return (
      <Card className={compact ? "flex min-h-[168px] flex-col justify-between gap-4" : "flex min-h-[280px] flex-col justify-between gap-5"}>
        <div className="flex items-center justify-between">
          <span className="text-sm font-semibold text-white">{label}</span>
          <span className="text-xs font-mono uppercase tracking-wide text-dim">Unavailable</span>
        </div>
        <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-primary/15 px-4 text-center text-sm text-dim" style={{ background: "var(--panel-soft)" }}>
          {emptyMessage ?? "No current ranked entry from Riot for this queue."}
        </div>
      </Card>
    );
  }

  const accent = tierAccent(queue.tier);
  const progress = getLpProgress(queue);

  return (
    <Card
      className={compact ? "flex min-h-[168px] flex-col gap-4" : "flex min-h-[280px] flex-col gap-5"}
      style={{
        borderColor: `${accent}40`,
        background: `linear-gradient(180deg, color-mix(in srgb, var(--surface) 96%, ${accent}10) 0%, color-mix(in srgb, var(--surface2) 90%, ${accent}8) 100%)`,
      }}
    >
      <div className="flex items-center justify-between">
        <span className="text-sm font-semibold text-white">{label}</span>
        <span className="text-xs font-mono uppercase tracking-wide text-dim">
          {source === "snapshot" ? "Last stored snapshot" : "Live Riot rank"}
        </span>
      </div>

      <div className={`grid gap-4 ${compact ? "grid-cols-[80px_minmax(0,1fr)]" : "grid-cols-[84px_minmax(0,1fr)] md:grid-cols-[96px_minmax(0,1fr)_140px]"}`}>
        <RankEmblem queue={queue} compact={compact} />

        <div className="flex min-w-0 flex-col justify-center gap-1">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 className="text-2xl font-bold tracking-tight" style={{ color: accent }}>
              {formatTierName(queue)}
            </h2>
            <span className="text-lg font-semibold text-white">
              {queue.league_points} LP
            </span>
          </div>
          <p className="text-sm text-dim">
            {queue.wins + queue.losses} ranked games on this queue
          </p>
        </div>

        {!compact ? (
          <div className="flex flex-col justify-center gap-1 md:text-right">
            <div className="text-lg font-semibold text-white">
              {queue.wins}W {queue.losses}L
            </div>
            <div className="text-sm text-dim">
              Win Rate <span className="font-semibold text-white">{queue.winrate.toFixed(1)}%</span>
            </div>
          </div>
        ) : null}
      </div>

      {!apex(queue.tier) && <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between text-sm font-semibold">
          <span style={{ color: accent }}>{progress.centerLabel}</span>
          {compact ? (
            <span className="text-dim">{queue.wins}W {queue.losses}L</span>
          ) : (
            <span className="text-dim">{queue.winrate.toFixed(1)}% WR</span>
          )}
        </div>
        <div className="relative h-3 overflow-hidden rounded-full bg-[rgba(58,80,112,0.24)]">
          <div
            className="h-full rounded-full transition-[width] duration-500 ease-in-out"
            style={{
              width: `${progress.percent}%`,
              background: `linear-gradient(90deg, ${accent}AA 0%, ${accent} 100%)`,
            }}
          />
          <div
            className="absolute top-1/2 h-5 w-5 -translate-y-1/2 rounded-full border-2 bg-surface"
            style={{
              left: `calc(${progress.percent}% - 10px)`,
              borderColor: accent,
              boxShadow: `0 0 12px ${accent}55`,
            }}
          />
        </div>
        <div className="flex items-center justify-between text-[11px] font-mono uppercase tracking-wide text-dim">
          <span>{progress.leftLabel}</span>
          <span>{progress.rightLabel}</span>
        </div>
      </div>}

      <QueueStatusPills queue={queue} />
    </Card>
  );
}

function LoadingState() {
  return (
    <div className="grid gap-4">
      <div className="h-[280px] animate-pulse rounded-lg border border-primary/15 bg-surface2/50" />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(280px,1fr)]">
        <div className="h-[260px] animate-pulse rounded-lg border border-primary/15 bg-surface2/50" />
        <div className="h-[168px] animate-pulse rounded-lg border border-primary/15 bg-surface2/50" />
      </div>
    </div>
  );
}

export default function RankedOverview({ puuid }: { puuid: string }) {
  const rankedSummaryQuery = useQuery({
    queryKey: ["ranked-summary", puuid],
    queryFn: () => getRankedSummary(puuid),
    staleTime: 1000 * 60 * 10,
    gcTime: 1000 * 60 * 20,
    refetchOnWindowFocus: false,
  });

  if (rankedSummaryQuery.isLoading) {
    return <LoadingState />;
  }

  if (rankedSummaryQuery.isError || !rankedSummaryQuery.data) {
    return null;
  }

  const {
    solo,
    flex,
    solo_source: soloSource,
    flex_source: flexSource,
    solo_history: soloHistory,
    flex_history: flexHistory,
    favorite_role: favoriteRole,
    top_roles: topRoles,
    tracked_recent_30d: recent,
    live_rank_status: liveRankStatus,
    live_rank_message: liveRankMessage,
    note,
  } = rankedSummaryQuery.data;
  if (!solo && !flex && !recent && soloHistory.length === 0 && flexHistory.length === 0) {
    return null;
  }

  const soloAccent = tierAccent(solo?.tier);
  const liveLookupUnavailable = liveRankStatus === "missing_region" || liveRankStatus === "riot_error";
  const noLiveEntry = liveRankStatus === "no_entry";
  const soloSnapshotDays = countSnapshotDays(soloHistory);
  const trackedGames = recent?.games ?? 0;

  return (
    <div className="flex flex-col gap-4">
      {(liveLookupUnavailable || noLiveEntry) ? (
        <Card
          className="flex items-start gap-3"
          style={{
            borderColor: liveLookupUnavailable ? "rgba(200,155,60,0.35)" : "rgba(58,80,112,0.35)",
            background: liveLookupUnavailable
              ? "rgba(200,155,60,0.08)"
              : "rgba(58,80,112,0.08)",
          }}
        >
          <div className={`mt-0.5 h-2.5 w-2.5 flex-shrink-0 rounded-full ${liveLookupUnavailable ? "bg-yellow-400" : "bg-primary"}`} />
          <div className="flex flex-col gap-1">
            <p className="text-sm font-semibold text-white">
              {liveLookupUnavailable ? "Live Riot rank unavailable" : "No live ranked queue entry"}
            </p>
            <p className="text-sm text-dim">{liveRankMessage}</p>
          </div>
        </Card>
      ) : null}

      <LpHistory solo={soloHistory} flex={flexHistory}/>
      <QueueCard
        label="Solo Queue"
        queue={solo}
        source={soloSource}
        emptyMessage={
          liveLookupUnavailable
            ? "Riot did not return the live league lookup id for this profile."
            : "No current solo queue entry returned by Riot."
        }
      />

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(280px,1fr)]">
        <Card className="flex min-h-[260px] flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <TrendingUp className="h-4 w-4 text-primary" />
              <span className="text-sm font-semibold text-white">Tracked Ranked · 30d</span>
            </div>
            {recent ? (
              <span className="text-xs font-mono uppercase tracking-wide text-dim">
                {recent.games} games
              </span>
            ) : (
              <span className="text-xs font-mono uppercase tracking-wide text-dim">
                No recent tracked games
              </span>
            )}
          </div>

          {recent || soloHistory.length > 0 ? (
            <>
              <RankedCoverageStrip
                snapshotDays={soloSnapshotDays}
                snapshots={soloHistory.length}
                trackedGames={trackedGames}
                liveSource={soloSource}
                recentGames={trackedGames}
              />
              {recent ? (
                <div className="grid gap-3 sm:grid-cols-4">
                  <div className="rounded-lg border border-primary/10 bg-surface2/45 p-3">
                    <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wide text-dim">
                      <Swords className="h-3.5 w-3.5" />
                      Record
                    </div>
                    <div className="mt-1 text-lg font-semibold text-white">
                      {recent.wins}W {recent.losses}L
                    </div>
                  </div>
                  <div className="rounded-lg border border-primary/10 bg-surface2/45 p-3">
                    <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wide text-dim">
                      <Shield className="h-3.5 w-3.5" />
                      Win Rate
                    </div>
                    <div className="mt-1 text-lg font-semibold text-white">
                      {recent.winrate.toFixed(1)}%
                    </div>
                  </div>
                  <div className="rounded-lg border border-primary/10 bg-surface2/45 p-3">
                    <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wide text-dim">
                      <Activity className="h-3.5 w-3.5" />
                      Avg KDA
                    </div>
                    <div className="mt-1 text-lg font-semibold text-white">
                      {recent.avg_kda.toFixed(2)}
                    </div>
                  </div>
                  <div className="rounded-lg border border-primary/10 bg-surface2/45 p-3">
                    <div className="flex items-center gap-2 text-xs font-mono uppercase tracking-wide text-dim">
                      <Flame className="h-3.5 w-3.5" />
                      Net Wins
                    </div>
                    <div className={`mt-1 text-lg font-semibold ${recent.net_wins >= 0 ? "text-green-400" : "text-red-400"}`}>
                      {recent.net_wins >= 0 ? "+" : ""}
                      {recent.net_wins}
                    </div>
                  </div>
                </div>
              ) : null}
              {recent && (
                <div className="flex flex-col gap-3">
                  <div className="flex items-center justify-between text-[11px] font-mono uppercase tracking-wide text-dim">
                    <span>Recent Form</span>
                    <span>Tracked matches</span>
                  </div>
                  <RecentFormSparkline trend={recent?.trend ?? []} color={soloAccent} />
                </div>
              )}
            </>
          ) : (
            <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-primary/15 bg-[rgba(13,30,58,0.38)] px-4 text-center text-sm text-dim">
              No tracked ranked matches in the last 30 days yet.
            </div>
          )}
        </Card>

        <div className="flex flex-col gap-4">
          <QueueCard
            label="Flex Queue"
            queue={flex}
            compact
            source={flexSource}
            emptyMessage={
              liveLookupUnavailable
                ? "Riot did not return the live league lookup id for this profile."
                : "No current flex queue entry returned by Riot."
            }
          />
          <TopRolesCard favoriteRole={favoriteRole} roles={topRoles} tier={solo?.tier ?? flex?.tier ?? null} />
        </div>
      </div>

      <p className="text-xs text-dim">{note}</p>
    </div>
  );
}
