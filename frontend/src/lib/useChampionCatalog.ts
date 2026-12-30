"use client";

import { useQuery } from "@tanstack/react-query";
import { getChampionMap, getLatestPatch } from "./champions";

export function useChampionCatalog() {
  return useQuery({
    queryKey: ["champion-catalog"],
    queryFn: async () => {
      const patch = await getLatestPatch();
      const map = await getChampionMap();
      const names: Record<number, string> = {};
      for (const champion of Object.values(map)) names[champion.id] = champion.name;
      return {patch, map, names};
    },
    staleTime: 86400000,
  });
}
