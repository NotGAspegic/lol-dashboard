import type { Match, RankHistoryPoint } from "@/lib/api";

export type Game = Omit<Match,"cs_per_min"> & {
  cs_per_min: number | null;
  patch: string;
  damage: number;
  vision: number;
  gold: number;
};
export type Peer = {
  puuid: string;
  games: number;
  wins: number;
  ally: boolean;
  latest: number;
  champion: number;
  game_name: string | null;
  tag_line: string | null;
  region: string | null;
};
export type History = { games: Game[]; peers: Peer[] };
export type Filters = {champion?:number; role?:string; result?:string; patch?:string; date?:string};
export type Pool = {id:number; games:number; wins:number; kills:number; deaths:number; assists:number};
export const roleNames:Record<string,string> = {
  TOP:"Top", JUNGLE:"Jungle", MIDDLE:"Mid", BOTTOM:"ADC", UTILITY:"Support",
};
export const pct = (wins:number, games:number) => games ? Math.round(wins/games*100)+"%" : "—";
export const number = (n:number) => n.toLocaleString("en-US");
export const two = (n:number) => String(n).padStart(2,"0");
export function dayKey(date:Date) {
  return [date.getFullYear(),two(date.getMonth()+1),two(date.getDate())].join("-");
}
export function filterGames(games:Game[], f:Filters) {
  return games.filter(g=>
    (!f.champion || g.championId===f.champion) &&
    (!f.role || g.individualPosition===f.role) &&
    (!f.patch || g.patch===f.patch) &&
    (!f.result || g.win===(f.result==="win")) &&
    (!f.date || dayKey(new Date(g.gameStartTimestamp))===f.date));
}

export function championPool(games:Game[]) {
  const groups = new Map<number,Pool>();
  for (const g of games) {
    const item = groups.get(g.championId) ?? {id:g.championId,games:0,wins:0,kills:0,deaths:0,assists:0};
    item.games++;
    item.wins += Number(g.win);
    item.kills += g.kills;
    item.deaths += g.deaths;
    item.assists += g.assists;
    groups.set(item.id,item);
  }
  return [...groups.values()].sort((a,b)=>b.games-a.games || b.wins-a.wins || a.id-b.id);
}

export function groupActivity(games:Game[]) {
  const days = new Map<string,{games:number;wins:number}>();
  const bins = (length:number) => Array.from({length},()=>({games:0,wins:0}));
  const weekdays = bins(7), hours = bins(24);
  for (const g of games) {
    const date = new Date(g.gameStartTimestamp);
    const key = dayKey(date);
    const day = days.get(key) ?? {games:0,wins:0};
    for (const bin of [day,weekdays[(date.getDay()+6)%7],hours[date.getHours()]]) {
      bin.games++;
      bin.wins+=Number(g.win);
    }
    days.set(key,day);
  }
  return {days,weekdays,hours};
}

export function personalBests(games:Game[]) {
  const valid = games.filter(g=>g.gameDuration>=300);
  const fields = [
    ["kills","Most kills"],["assists","Most assists"],["damage","Champion damage"],
    ["gold","Gold earned"],["cs_per_min","CS per minute"],["vision","Vision score"],
  ] as const;
  const records = fields.flatMap(([field,label])=>{
    let best:Game | undefined;
    for (const game of valid) {
      const value = game[field];
      if (value !== null && value > (best?.[field] ?? -1)) best = game;
    }
    if (!best) return [];
    return [{label,game:best,value:number(best[field]!)}];
  });
  let streak=0, longest=0;
  for (const g of valid) {
    streak = g.win ? streak+1 : 0;
    longest = Math.max(longest,streak);
  }
  const milestones = [
    {label:"On a roll",goal:5,value:longest,detail:"consecutive wins"},
    {label:"Untouchable",goal:1,value:valid.filter(g=>g.win && g.deaths===0).length,detail:"deathless win"},
    {label:"Versatile",goal:5,value:new Set(valid.filter(g=>g.win && roleNames[g.individualPosition]).map(g=>g.individualPosition)).size,detail:"roles won"},
    {label:"Champion explorer",goal:10,value:new Set(valid.map(g=>g.championId)).size,detail:"champions played"},
    {label:"Double digits",goal:10,value:valid.reduce((top,g)=>Math.max(top,g.kills),0),detail:"kills in a game"},
    {label:"Team player",goal:20,value:valid.reduce((top,g)=>Math.max(top,g.assists),0),detail:"assists in a game"},
  ];
  return {records,milestones,longest,eligible:valid.length};
}

const tiers = ["IRON","BRONZE","SILVER","GOLD","PLATINUM","EMERALD","DIAMOND"];
const divisions = ["IV","III","II","I"];
export const apex = (tier:string) => ["MASTER","GRANDMASTER","CHALLENGER"].includes(tier);
export function rankValue(point:RankHistoryPoint) {
  // Above Diamond I, promotion between apex tiers doesn't reset LP.
  if (apex(point.tier)) return 2800+point.league_points;
  const tier = tiers.indexOf(point.tier), division = divisions.indexOf(point.rank ?? "");
  return tier<0 || division<0 ? null : tier*400+division*100+point.league_points;
}
export function rankName(point:RankHistoryPoint) {
  return point.tier[0]+point.tier.slice(1).toLowerCase()+
    (!apex(point.tier) && point.rank ? " "+point.rank : "");
}
