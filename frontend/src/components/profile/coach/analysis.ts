/** All comparisons are relative to the opposing player in the same role. */
export type Game = {
  id: number;
  started: number;
  duration: number;
  role: string;
  champion: number;
  opponent: number | null;
  win: boolean;
  gold15: number | null;
  cs15: number | null;
  cs20: number | null;
  lead_minute: number | null;
  vision: number;
  rival_vision: number | null;
  participation: number | null;
  rival_participation: number | null;
  objectives: number | null;
  rival_objectives: number | null;
};

export const metrics = {
  opening: {
    name: "Gold at 15",
    unit: "gold",
    goal: "Be level or ahead in gold at 15 minutes.",
    headline: "Keep pace in the opening minutes",
    explanation: "Gold earned by 15 minutes compared with the opposite role.",
  },
  farm: {
    name: "Mid-game farm",
    unit: "CS",
    goal: "Match or exceed your opponent’s CS gained from 15 to 20 minutes.",
    headline: "Protect your farm between fights",
    explanation: "Change in the CS gap between 15 and 20 minutes. Support games are excluded.",
  },
  vision: {
    name: "Vision control",
    unit: "vision",
    goal: "Finish with at least as much vision score as your role opponent.",
    headline: "Set up vision before the fight",
    explanation: "Final vision score compared with the opposite role.",
  },
  fights: {
    name: "Kill participation",
    unit: "pp",
    goal: "Match or beat your opponent’s share of team kills.",
    headline: "Arrive in time to help your team",
    explanation: "Kill participation gap in percentage points. Both teams need at least one kill.",
  },
  objectives: {
    name: "Epic monsters",
    unit: "takedowns",
    goal: "Match or beat your opponent’s objective takedowns.",
    headline: "Plan your route around neutral objectives",
    explanation: "Dragon, Herald and Baron takedowns. Games where neither player took part are excluded.",
  },
  closing: {
    name: "Closing out leads",
    unit: "%",
    goal: "Win after your team builds a 3,000-gold lead.",
    headline: "Turn a big lead into a win",
    explanation: "Team wins after a 3,000+ gold lead with at least two minutes left. A team result, not an individual grade.",
  },
} as const;

export type Topic = keyof typeof metrics;
export const topics = Object.keys(metrics) as Topic[];
export type Sample = { game: Game; value: number; minute?: number; hit: boolean };
export type Finding = {
  key: Topic; samples: Sample[]; hits: number; average: number | null;
  change: number | null; rating: number;
};
export const minimum = 5;

export type Goal = {key:Topic; role:string; since:number};

export function trackGoal(games:Game[], goal:Goal) {
  // Only count games played after pinning, never older imports or replays.
  const matches = games.filter(g=>g.started>goal.since && (!goal.role || g.role===goal.role));
  const results = matches.map(g=>observation(g,goal.key))
    .filter((s):s is Sample=>s!==null).reverse().slice(0,3);
  const expired = games.length>=20 && games[games.length-1].started>goal.since;
  return {results,expired};
}

function observation(game:Game, key:Topic): Sample | null {
  let value: number;
  let minute: number | undefined;
  if (key !== "closing" && !game.opponent) return null;
  switch (key) {
    case "opening":
      if (game.gold15 === null) return null;
      value = game.gold15;
      minute = 15;
      break;
    case "farm":
      if (game.role === "UTILITY" || game.cs15 === null || game.cs20 === null) return null;
      value = game.cs20 - game.cs15;
      minute = 20;
      break;
    case "vision":
      if (game.rival_vision === null) return null;
      value = game.vision - game.rival_vision;
      break;
    case "fights":
      if (game.participation === null || game.rival_participation === null) return null;
      value = game.participation - game.rival_participation;
      break;
    case "objectives":
      if (game.objectives === null || game.rival_objectives === null ||
          game.objectives + game.rival_objectives === 0) return null;
      value = game.objectives - game.rival_objectives;
      break;
    case "closing":
      if (game.lead_minute === null) return null;
      return {game, minute: game.lead_minute, value: game.win ? 100 : 0, hit: game.win};
  }
  return {game, value, minute, hit: value >= 0};
}

const mean = (samples:Sample[]) => samples.reduce((sum,s)=>sum+s.value,0)/samples.length;

export function analyse(games:Game[], role:string) {
  const selected = games.filter(g=>!role || g.role === role);
  const findings = topics.map(key=>{
    const samples = selected.map(g=>observation(g,key)).filter((s):s is Sample=>s!==null);
    const hits = samples.filter(s=>s.hit).length;
    const count = samples.length;
    return {
      key, samples, hits, average: count ? mean(samples) : null,
      change: count>=10 ? mean(samples.slice(0,5))-mean(samples.slice(5,10)) : null,
      // Pull short samples towards 50% to avoid over-prioritising rare situations.
      rating: (hits+2)/(count+4),
    };
  });
  const eligible = findings.filter(f=>f.samples.length>=minimum).sort((a,b)=>a.rating-b.rating);
  const priority = eligible[0];
  const strongest = eligible.at(-1);
  const strength = strongest && strongest!==priority && strongest.rating>=0.6 &&
    (strongest.average??0)>=0 ? strongest : undefined;
  return {selected, findings, priority, strength};
}

export function displayValue(key: Topic, value: number | null, change=false) {
  if (value===null) return "—";
  const delta = change || key!=="closing";
  const rounded = Number(value.toFixed(key==="opening" || key==="closing" ? 0 : 1));
  const unit = key==="closing" && change ? "pp" : metrics[key].unit;
  return (delta && rounded>0 ? "+" : "") + rounded.toLocaleString("en-US") +
    (unit==="%" ? "%" : " "+(unit==="takedowns" && Math.abs(rounded)===1?"takedown":unit));
}

export function evidence(f:Finding) {
  const n = f.samples.length;
  if (f.key==="closing") {
    return "Your team won "+f.hits+" of "+n+" games after reaching a 3,000-gold lead with at least two minutes left.";
  }
  const missed = n-f.hits;
  const noun = {
    opening:"had less gold at 15 minutes", farm:"gained fewer CS from 15 to 20 minutes",
    vision:"finished with less vision score", fights:"had lower kill participation",
    objectives:"took part in fewer epic monster kills",
  }[f.key];
  if (!missed) return "You met this target in all "+n+" measured games. See if you can keep it going.";
  return "You "+noun+" than your role opponent in "+missed+" of "+n+" games.";
}

export function drill(key:Topic, role:string) {
  const jungle = role==="JUNGLE";
  const support = role==="UTILITY";
  switch (key) {
    case "opening": return jungle ? [
      "Choose a first clear that ends near the lane most likely to need help.",
      "If a gank has no clear opening, return to your camps instead of waiting in the river.",
    ] : support ? [
      "Use the first three waves to secure your support quest income without taking your carry’s farm.",
      "Roam after the wave reaches the enemy tower, then return before the next wave crashes.",
    ] : [
      "Plan your first recall around a completed wave or camp cycle.",
      "At 10 minutes, check the CS gap and catch the next safe wave or camp before looking for a play.",
    ];
    case "farm": return jungle ? [
      "At 15 minutes, check your next camp respawns and the next neutral objective.",
      "Clear toward the objective and skip the last camp if your team needs you to contest vision.",
    ] : [
      "At 15 minutes, identify the next safe source of farm before you rotate.",
      "After a fight, collect the nearest safe wave or camp before recalling if the map allows it.",
    ];
    case "vision": return [
      "Check the next Dragon or Baron timer when you recall. Plan to reach the river 45 seconds before it spawns.",
      support ? "Refill your wards first. Enter with a teammate, sweep the approach and ward the enemy entrance."
        : jungle ? "Bring a teammate into the river, sweep the pit and cover the route the enemy jungler is likely to take."
        : "Move with a teammate and cover an entrance the enemy can use. Replace the ward if they clear it.",
    ];
    case "fights": return [
      "Before starting a long wave or camp, check which teammates are moving toward a contested area.",
      role==="TOP" ? "If you plan to split, ping your Teleport cooldown and choose a flank ward before the fight."
        : "Ping your route early. If the fight is playable, move before your teammates have to commit.",
    ];
    case "objectives": return [
      "Check Dragon, Herald and Baron timers before choosing your next recall.",
      jungle ? "Path toward the next contest with Smite ready. Ask the closest lane to move before starting."
        : "When your team can contest, push the nearby wave and move into the river together before the spawn.",
    ];
    case "closing": return [
      "With a lead, choose one tower or neutral objective to play for and ping it before leaving base.",
      "Spend your gold together and set up vision. After a pick, take the objective before chasing another kill.",
    ];
  }
}
