"use client";

import Link from "next/link";

interface ParticipantIdentityProps {
  puuid: string;
  initialGameName: string;
  initialTagLine?: string | null;
  initialProfileHref?: string | null;
  matchRegion?: string | null;
  roleLabel: string;
  roleAccent: string;
  isCurrentPlayer: boolean;
}

function IdentityLink({
  href,
  gameName,
  tagLine,
  roleLabel,
  roleAccent,
  isCurrentPlayer,
}: {
  href: string;
  gameName: string;
  tagLine?: string | null;
  roleLabel: string;
  roleAccent: string;
  isCurrentPlayer: boolean;
}) {
  return (
    <Link
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      prefetch={false}
      className="group inline-flex min-w-0 flex-col rounded-md border border-transparent px-2 py-1 transition-colors hover:border-primary/20 hover:bg-primary/5"
    >
      <div className="flex min-w-0 items-center gap-2">
        <span className="truncate text-sm font-semibold text-white transition-colors group-hover:text-primary">
          {gameName}
        </span>
        {tagLine ? (
          <span className="rounded-full border border-primary/20 bg-primary/10 px-2 py-0.5 text-[10px] font-mono uppercase tracking-[0.18em] text-primary/75">
            #{tagLine}
          </span>
        ) : null}
      </div>
      <div className="mt-1 flex items-center gap-2 text-[11px] font-mono uppercase tracking-[0.16em] text-dim">
        <span
          className="rounded-full border px-2 py-0.5"
          style={{
            borderColor: `${roleAccent}55`,
            color: roleAccent,
          }}
        >
          {roleLabel}
        </span>
        {isCurrentPlayer ? (
          <span className="rounded-full border border-primary/25 bg-primary/15 px-2 py-0.5 text-primary">
            You
          </span>
        ) : null}
      </div>
    </Link>
  );
}

export default function ParticipantIdentity({
  puuid,
  initialGameName,
  initialTagLine,
  initialProfileHref,
  matchRegion,
  roleLabel,
  roleAccent,
  isCurrentPlayer,
}: ParticipantIdentityProps) {
  const href = initialProfileHref || (puuid && matchRegion
    ? `/summoner/${encodeURIComponent(puuid)}?region=${encodeURIComponent(matchRegion)}`
    : null);
  if (!href) return <span className="text-dim">{initialGameName}</span>;
  return <IdentityLink
    href={href}
    gameName={initialGameName}
    tagLine={initialTagLine}
    roleLabel={initialProfileHref ? roleLabel : roleLabel + " · Import ↗"}
    roleAccent={roleAccent}
    isCurrentPlayer={isCurrentPlayer}
  />;
}
