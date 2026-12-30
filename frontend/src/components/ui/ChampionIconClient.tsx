"use client";

import { useChampionCatalog } from "@/lib/useChampionCatalog";

interface ChampionIconClientProps {
  championId: number;
  size?: number;
}

export default function ChampionIconClient({
  championId,
  size = 40,
}: ChampionIconClientProps) {
  const { data, isError } = useChampionCatalog();
  const champ = data?.map[championId];
  const name = champ?.name ?? "Unknown champion";
  const imageUrl = champ && data
    ? `https://ddragon.leagueoflegends.com/cdn/${data.patch}/img/champion/${champ.key}.png`
    : null;
  if (isError || (data && !champ)) return <span className="text-dim" style={{width:size}}>#{championId}</span>;
  if (!imageUrl) {
    return (
      <div
        style={{ width: size, height: size }}
        className="rounded-md bg-surface2 animate-pulse flex-shrink-0"
      />
    );
  }

  return (
    <div
      title={name}
      style={{ width: size, height: size, flexShrink: 0 }}
      className="rounded-md overflow-hidden border border-primary/40"
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        loading="lazy"
        src={imageUrl}
        alt={name}
        width={size}
        height={size}
        className="object-cover w-full h-full"
      />
    </div>
  );
}
