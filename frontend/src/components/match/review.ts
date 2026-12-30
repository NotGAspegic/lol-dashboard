import type { GoldDiffPoint } from "@/lib/api";

export const roles: Record<string, string> = {
  TOP: "Top", JUNGLE: "Jungle", MIDDLE: "Mid", BOTTOM: "ADC", UTILITY: "Support",
};
export const format = (n: number) => n.toLocaleString("en-US");
export const delta = (n: number) => (n > 0 ? "+" : "") + format(n);
export const clock = (s: number) => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");

export type Grade = {
  grade: string; score: number; role: string; tier: string | null;
  sample: number; badge: "MVP" | "ACE" | null;
};
export type Player = {slot: number; puuid: string; champion: number; team: number; role: string};
export type GameEvent =
  | {kind: "death"; at: number; actor: number; victim: number; assists: number[]}
  | {kind: "item"; at: number; actor: number; action: string; item: number}
  | {kind: "objective"; at: number; actor: number; team: number | null; target: string; lane: string | null}
  | {kind: "fight"; at: number; end: number; actors: number[]; blue: number; red: number};
export type Review = {
  curve: GoldDiffPoint[];
  players: Player[];
  grades: Record<string, Grade>;
  lanes: {role: string; blue: number; red: number;
    points: {minute: number; gold: number; cs: number; xp: number}[]}[];
  swings: {minute: number; change: number; before: number; after: number; reversal: boolean}[];
  events: GameEvent[] | null;
  can_load: boolean;
};
