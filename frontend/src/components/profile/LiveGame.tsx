"use client";

import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Check, ChevronDown, Radio, RefreshCw, WifiOff } from "lucide-react";
import ChampionIconClient from "@/components/ui/ChampionIconClient";
import api from "@/lib/api";
import { useChampionCatalog } from "@/lib/useChampionCatalog";
import styles from "./LiveGame.module.css";

type Player = { team: number; champion: number; name: string | null; subject: boolean;
  profile: string | null;
  role: string | null;
  spells: number[];
  keystone: number | null;
  secondary: number | null;
  rank: {tier: string; division: string | null; lp: number; date: string} | null;
  form: {games: number; wins: number; kda: number} | null;
};
type Live = {
  status: "live";
  game_id: string;
  queue: number | null;
  mode: string | null;
  elapsed: number | null;
  players: Player[];
  bans: {team: number; champion: number}[];
};
type Snapshot = Live & {checked_at: number};
type Response = Snapshot | {
  checked_at: number;
  status: "idle" | "checking" | "private" | "unavailable";
  previous?: Snapshot;
  retrySoon?: boolean;
};

const cacheMs = 15_000;
function pollDelay(result?: Response) {
  if (result?.status === "checking") return 3500;
  // Give the server's 15-second cache time to expire before confirming a miss.
  if (result?.status === "idle" && result.retrySoon) return cacheMs + 1000;
  return 60_000;
}

const queues: Record<number, string> = {
  400: "Normal draft", 420: "Ranked Solo/Duo", 440: "Ranked Flex", 450: "ARAM",
  490: "Quickplay", 700: "Clash", 1700: "Arena",
};

function clock(seconds: number) {
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

type Icon = { name: string; url: string };
type Icons = Record<string, Icon>;
const roles = ["Top", "Jungle", "Mid", "ADC", "Support"] as const;

async function loadIcons(patch: string) {
  const cdn = "https://ddragon.leagueoflegends.com/cdn/";
  const read = async (file: string) => {
    const res = await fetch(cdn + patch + "/data/en_US/" + file + ".json");
    if (!res.ok) throw new Error("Missing loadout catalog");
    return res.json();
  };
  const [spells, trees] = await Promise.all([read("summoner"), read("runesReforged")]);
  const icons: Icons = {};
  for (const spell of Object.values<{key: string; name: string; image: {full: string}}>(spells.data)) {
    icons["s" + spell.key] = {name: spell.name, url: cdn + patch + "/img/spell/" + spell.image.full};
  }
  for (const tree of trees) {
    icons["r" + tree.id] = {name: tree.name, url: cdn + "img/" + tree.icon};
    for (const rune of tree.slots[0].runes) {
      icons["r" + rune.id] = {name: rune.name, url: cdn + "img/" + rune.icon};
    }
  }
  return icons;
}

function PlayerRow({player, icons, champion}: {player: Player; icons?: Icons; champion: string}) {
  const {name, rank, form, profile, subject} = player;
  const loadout = [
    ...player.spells.map(id => "s" + id),
    "r" + player.keystone, "r" + player.secondary,
  ];
  const content = <>
    <div className={styles.portrait}>
      {player.champion > 0 && <ChampionIconClient championId={player.champion} size={42}/>}
    </div>
    <div className={styles.identity}>
      <b title={name || champion}>{name || champion}</b>
      <span>{name ? champion : "Name hidden"} {subject && <em>Viewing</em>}</span>
    </div>
    <div className={styles.loadout}>
      {loadout.map(key => {
        const icon = icons?.[key];
        return icon && (
          // eslint-disable-next-line @next/next/no-img-element
          <img key={key} src={icon.url} width={20} height={20} alt={icon.name} title={icon.name}/>
        );
      })}
    </div>
    <div className={styles.record}>
      {rank && <strong title={"Solo/Duo rank recorded " + rank.date}>
        {rank.tier.toLowerCase()} {!["MASTER","GRANDMASTER","CHALLENGER"].includes(rank.tier) && rank.division} · {rank.lp} LP
      </strong>}
      {form && <span title={form.wins + " wins in " + form.games + " recorded Solo/Duo games"}>
        {Math.round(100 * form.wins / form.games)}% WR · {form.games}G · {form.kda.toFixed(2)} KDA
      </span>}
      {!rank && !form && name && <span>No ranked data</span>}
    </div>
  </>;
  if (name && profile && !subject) {
    return <a className={styles.player} href={"/summoner/" + encodeURIComponent(profile)}
      target="_blank" rel="noopener noreferrer" aria-label={"Open " + name + " in a new tab"}>
      {content}<ArrowUpRight size={14} className={styles.arrow}/>
    </a>;
  }
  return <div className={styles.player} data-subject={subject}>{content}</div>;
}

function Roster({game}: {game: Live}) {
  const {players, bans} = game;
  const {data} = useChampionCatalog();
  const patch = data?.patch;
  const {data: icons} = useQuery({
    queryKey: ["live-loadout", patch], enabled: !!patch,
    queryFn: () => loadIcons(patch!), staleTime: 86400000,
  });
  const teams = [...new Set(players.map(p => p.team))].sort((a,b) => a-b);
  const paired = players.length === 10 && players.every(p => p.role);
  function row(player: Player, index: number) {
    return <PlayerRow key={index} player={player} icons={icons}
      champion={data?.names[player.champion] ?? (player.champion ? "#" + player.champion : "Unknown champion")}/>;
  }
  function heading(team: number) {
    const picks = bans.filter(b => b.team === team);
    return <div key={team} className={styles.heading}>
      <h3 data-team={team}>{team === 100 ? "Blue side" : team === 200 ? "Red side" : team ? "Team " + team : "Players"}</h3>
      {picks.length > 0 && <div className={styles.bans}>Bans
        {picks.map(({champion}, i) => <ChampionIconClient key={i} championId={champion} size={21}/>)}
      </div>}
    </div>;
  }
  return <div className={styles.roster}>
    {paired ? <>
      <div className={styles.headings}>{teams.map(heading)}</div>
      {roles.map(role => <div key={role} className={styles.lane}>
        <h4>{role}</h4>
        {teams.map((team, index) => row(players.find(p => p.team === team && p.role === role)!, index))}
      </div>)}
    </> : <div className={styles.groups}>
      {teams.map(team => <div key={team}>
        {heading(team)}
        {players.filter(p => p.team === team).map(row)}
      </div>)}
    </div>}
    <p>{paired && "Estimated lanes from champion picks, spells and match history. "}
      Solo/Duo stats use the latest saved rank and up to 20 recorded games.
    </p>
  </div>;
}

export default function LiveGame({puuid}: {puuid: string}) {
  const [expanded, setExpanded] = useState<string | null>(null);
  const [now, setNow] = useState(0);
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["live-game", puuid],
    queryFn: async ({signal, queryKey}): Promise<Response> => {
      const {data} = await api.get<Response>(
        `/summoners/${encodeURIComponent(puuid)}/live-game`, {signal, timeout: 27000}
      );
      if (data.status === "checking" || data.status === "idle") {
        const last = client.getQueryData<Response>(queryKey);
        // A quota wait can span multiple polls. Only retry the first miss quickly.
        data.retrySoon = last?.status === "checking" ? last.retrySoon : last?.status !== "idle";
        if (data.status === "checking") {
          data.previous = last?.status === "live" ? last : last?.previous;
        }
      }
      return data;
    },
    staleTime: cacheMs,
    refetchInterval: query => pollDelay(query.state.status === "error" ? undefined : query.state.data),
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    retry: false,
  });
  const result = query.isError ? undefined : query.data;
  const checking = result?.status === "checking";
  const live = result?.status === "live" ? result : checking ? result.previous : null;
  const open = !!live && expanded === live.game_id;
  const unavailable = query.isError || result?.status === "unavailable";

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const age = result ? Math.max(0, Math.floor((now - (live?.checked_at ?? result.checked_at)) / 1000)) : 0;
  const cooldown = result ? Math.max(0, cacheMs / 1000 - age) : 0;
  const nextCheck = Math.ceil((pollDelay(result) - Math.max(0, now - query.dataUpdatedAt)) / 1000);
  const busy = query.isFetching || checking;
  const justChecked = !busy && result?.status === "idle" && cooldown > 0;
  const retryHint = nextCheck > 0 ? `Rechecking in ${nextCheck}s` : "Recheck pending";
  const mode = live && (queues[live.queue ?? -1] || live.mode?.replaceAll("_", " ") || "In game");
  const label = checking ? "Waiting for Riot" : query.isPending ? "Checking live game" : unavailable ? "Live status unavailable"
    : live ? "Live now" : result?.status === "private" ? "Private game" : "No public game found";
  const Icon = unavailable ? WifiOff : Radio;
  return (
    <section className={styles.status} data-live={!!live} aria-label="Live game">
      <div className={styles.row}>
        <div className={styles.state} role="status">
          <Icon size={17} className={query.isFetching || checking || live ? styles.pulse : undefined}/>
          <strong>{label}</strong>
        </div>
        {live ? (
          <span className={styles.mode}>{mode} · {live.elapsed == null ? "Starting" : clock(live.elapsed + age)}</span>
        ) : (
          <span className={styles.hint}>{checking ? "Checking automatically as quota frees up…" : query.isFetching ? "Contacting Riot…" : unavailable
            ? "We’ll check again automatically." : result?.status === "private"
            ? "Match details hidden" : `Riot may not show every match. ${retryHint}`}</span>
        )}
        <div className={styles.controls}>
          {live && live.players.length > 0 && (
            <button type="button" aria-expanded={open} onClick={() => setExpanded(open ? null : live.game_id)}>
              {open ? "Hide teams" : "View teams"} <ChevronDown size={15}/>
            </button>
          )}
          <button type="button" disabled={busy || cooldown > 0} onClick={() => query.refetch()}
            aria-label="Check live game again" title={justChecked ? `Check again in ${cooldown}s` : "Check live game again"}>
            {justChecked ? <><Check size={14}/> Checked</> : <>
              <RefreshCw size={14} className={busy ? styles.spin : undefined}/>
              {busy ? "Checking" : cooldown ? `Check in ${cooldown}s` : "Check now"}
            </>}
          </button>
        </div>
      </div>
      {open && live && <Roster game={live}/>}
    </section>
  );
}
