"use client";

import type { MouseEvent } from "react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";
import { useDebounce } from "use-debounce";
import Image from "next/image";
import axios from "axios";
import { useQuery } from "@tanstack/react-query";
import { Search, Star, ChevronDown, LoaderCircle, Pause, Play } from "lucide-react";
import Leaderboard from "@/components/ui/Leaderboard";
import RegionSelect from "@/components/ui/RegionSelect";
import { getApiErrorMessage, getSummonerSuggestions, searchSummoner, getTaskStatus } from "@/lib/api";
import { buildSummonerProfilePath } from "@/lib/summonerRoute";
import {
  FavoriteSummonerIdentity,
  useFavorites,
  toggleFavoriteSummoner,
} from "@/lib/favoriteSummoners";

const reducedMotion = "(prefers-reduced-motion: reduce)";
function subscribeToMotion(callback: () => void) {
  const media = window.matchMedia(reducedMotion);
  media.addEventListener("change", callback);
  return () => media.removeEventListener("change", callback);
}

export default function Home() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [region, setRegion] = useState("euw1");
  const [loading, setLoading] = useState(false);
  const prefersStill = useSyncExternalStore(subscribeToMotion,
    () => window.matchMedia(reducedMotion).matches, () => false);
  const [pauseOverride, setPauseOverride] = useState<boolean | null>(null);
  const paused = pauseOverride ?? prefersStill;
  const [message, setMessage] = useState("");
  const [hasFocus, setHasFocus] = useState(false);
  const [debouncedQuery] = useDebounce(query, 250);

  const parts = query.split("#");
  const isValid = parts.length === 2 && parts[0].trim() !== "" && parts[1].trim() !== "";
  const suggestionsQuery = useQuery({
    queryKey: ["summoner-suggestions", debouncedQuery, region],
    queryFn: () => getSummonerSuggestions(debouncedQuery, region),
    enabled: debouncedQuery.trim().length >= 2,
    staleTime: 1000 * 30,
    refetchOnWindowFocus: false,
  });
  const showSuggestions =
    debouncedQuery === query &&
    hasFocus &&
    debouncedQuery.trim().length >= 2 &&
    !loading &&
    (
      suggestionsQuery.isLoading ||
      suggestionsQuery.isFetching ||
      (suggestionsQuery.data?.length ?? 0) > 0
    );
  const favorites = useFavorites();
  const favoriteIds = new Set(favorites.map(f => f.puuid));
  const input = useRef<HTMLInputElement>(null);
  const polling = useRef<ReturnType<typeof setInterval> | null>(null);
  useEffect(() => {
    function focusSearch(e: KeyboardEvent) {
      if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey &&
          !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) {
        e.preventDefault();
        input.current?.focus();
      }
    }
    window.addEventListener("keydown", focusSearch);
    return () => {
      window.removeEventListener("keydown", focusSearch);
      if (polling.current) clearInterval(polling.current);
    };
  }, []);

  const handleSearch = async () => {
    if (loading) return;
    if (!isValid) {
      setMessage("Enter a Riot ID including the tag, e.g. NattyNatt#Lion.");
      input.current?.focus();
      return;
    }
    setHasFocus(false);

    const [gameName, tagLine] = parts;
    const existing = suggestionsQuery.data?.find(player =>
      (player.game_name + "#" + player.tag_line).toLowerCase() ===
      (gameName.trim() + "#" + tagLine.trim()).toLowerCase());
    if (existing) {
      handleSuggestionClick(existing);
      return;
    }
    setLoading(true);
    setMessage("Searching...");

    try {
      const result = await searchSummoner(
        gameName.trim(),
        tagLine.trim(),
        region
      );
      const destination = buildSummonerProfilePath({
        puuid: result.puuid,
        region: result.region,
        gameName: result.game_name ?? gameName.trim(),
        tagLine: result.tag_line ?? tagLine.trim(),
      });

      if (result.status === "ready") {
        router.push(destination);
        return;
      }

      // onboarding — poll until done
      setMessage("Fetching summoner data...");
      const interval = setInterval(async () => {
        try {
          const status = await getTaskStatus(result.task_id!);
          setMessage(status.message ?? "Ingesting match history...");

          if (status.status === "SUCCESS") {
            clearInterval(interval);
            router.push(destination);
          }
          if (status.status === "FAILURE") {
            clearInterval(interval);
            setMessage("Something went wrong. Please try again.");
            setLoading(false);
          }
        } catch {
          clearInterval(interval);
          setMessage("Lost connection. Please try again.");
          setLoading(false);
        }
      }, 2000);
      polling.current = interval;
    } catch (error) {
      if (axios.isAxiosError(error) && error.response?.status === 404) {
        router.push(
          buildSummonerProfilePath({
            puuid: "",
            region,
            gameName: gameName.trim(),
            tagLine: tagLine.trim(),
          })
        );
        return;
      }

      setMessage(getApiErrorMessage(error, "Failed to reach the API. Is it running?"));
      setLoading(false);
    }
  };

  const handleSuggestionClick = (suggestion: Awaited<ReturnType<typeof getSummonerSuggestions>>[number]) => {
    setQuery(`${suggestion.game_name}#${suggestion.tag_line}`);
    setHasFocus(false);
    router.push(
      buildSummonerProfilePath({
        puuid: suggestion.puuid,
        region: suggestion.region ?? undefined,
        gameName: suggestion.game_name,
        tagLine: suggestion.tag_line,
      })
    );
  };

  const handleFavoriteToggle = (
    event: MouseEvent<HTMLButtonElement>,
    summoner: FavoriteSummonerIdentity
  ) => {
    event.preventDefault();
    event.stopPropagation();
    toggleFavoriteSummoner(summoner);
  };

  return (
    <>
      <section className="hero" id="summoner-search" data-paused={paused}
        data-motion-opt-in={pauseOverride === false || undefined}>
        <div className="hero-art" aria-hidden="true">
          <div className="hero-viewport">
            <div className="hero-scene">
              <Image src="/rift.webp" alt="" fill preload unoptimized />
              <div className="rift-sun"/>
              <div className="rift-eye"/>
              <div className="rift-meteor"/>
            </div>
          </div>
          <div className="motes">{Array.from({ length: 20 }, (_,i) =>
            <i key={i} style={{left: (i * 17 % 66 + 32) + "%", bottom: (i * 19 % 63) + "%", animationDelay: -i*1.3+"s"}} />)}</div>
        </div>
        <div className="hero-content">
          <div className="eyebrow">League of Legends</div>
          <h1>See beyond<br/>the <em>scoreboard.</em></h1>
          <p>Explore player stats, match timelines, and ranked trends.</p>
          <form className="summoner-search" role="search" aria-busy={loading}
            onSubmit={e=>{ e.preventDefault(); void handleSearch(); }}
            onBlur={e=>{if (!e.currentTarget.contains(e.relatedTarget)) setHasFocus(false);}}
            onKeyDown={e=>{if(e.key==="Escape") setHasFocus(false);}}>
            <div className="region-box"><RegionSelect value={region} onChange={setRegion}/><ChevronDown size={16}/></div>
            <input ref={input} value={query} aria-label="Riot ID" autoComplete="off"
              placeholder="Game name #TAG" disabled={loading}
              onFocus={()=>setHasFocus(true)}
              onChange={e=>{setQuery(e.target.value); setHasFocus(true); setMessage("");}}/>
            {!query && <kbd>/</kbd>}
            <button type="submit" className="search-go" disabled={loading} aria-label="Search">
              {loading ? <LoaderCircle className="animate-spin" size={19}/> : <Search size={19}/>}<span>Search</span>
            </button>
            {showSuggestions && <div className="suggestions">
              {suggestionsQuery.isLoading || suggestionsQuery.isFetching ? (
                  <div className="px-4 py-3 text-sm text-dim">Searching tracked summoners...</div>
                ) : (
                  suggestionsQuery.data?.map((suggestion) => (
                    <div
                      key={suggestion.puuid}
                      className="flex items-center justify-between gap-3 border-b border-primary/10 px-4 py-3 transition-colors last:border-b-0 hover:bg-surface2"
                    >
                      <button
                        type="button"
                        onClick={(event) => {
                          event.preventDefault();
                          handleSuggestionClick(suggestion);
                        }}
                        className="min-w-0 flex-1 text-left"
                      >
                        <div className="truncate text-sm text-white">
                          {suggestion.game_name}#{suggestion.tag_line}
                        </div>
                        <div className="truncate text-xs font-mono text-dim">
                          {suggestion.region?.toUpperCase() ?? region.toUpperCase()} • level {suggestion.summonerLevel}
                        </div>
                      </button>
                      <div className="flex items-center gap-2">
                        <div className="text-xs font-mono text-primary/60">
                          tracked
                        </div>
                        <button
                          type="button"
                          aria-label={favoriteIds.has(suggestion.puuid) ? "Remove favorite" : "Add favorite"}
                          aria-pressed={favoriteIds.has(suggestion.puuid)}
                          onClick={(event) => {
                            handleFavoriteToggle(event, {
                              puuid: suggestion.puuid,
                              region: suggestion.region ?? region,
                              gameName: suggestion.game_name,
                              tagLine: suggestion.tag_line,
                              profileIconId: suggestion.profileIconId,
                              summonerLevel: suggestion.summonerLevel,
                            });
                          }}
                          className={`rounded-md border p-2 transition-colors ${
                            favoriteIds.has(suggestion.puuid)
                              ? "border-amber-400/40 bg-amber-400/10 text-amber-300"
                              : "border-primary/15 bg-surface2 text-dim hover:text-white"
                          }`}
                        >
                          <Star className="h-3.5 w-3.5" fill={favoriteIds.has(suggestion.puuid) ? "currentColor" : "none"} />
                        </button>
                      </div>
                    </div>
                  ))
                )}

            </div>}
          </form>
          <div role="status" className="search-message">{message}</div>
        </div>
        <button type="button" className="motion-toggle" onClick={() => setPauseOverride(!paused)}
          aria-label={paused ? "Play background animation" : "Pause background animation"}>
          {paused ? <Play size={14} fill="currentColor"/> : <Pause size={14} fill="currentColor"/>}
        </button>
      </section>
      <Leaderboard />
    </>
  );
}
