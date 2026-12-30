import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

// Kali's Node build lacks native TS stripping. Compile the pure module in memory.
const source = readFileSync(new URL("../src/components/profile/history.ts", import.meta.url), "utf8");
const {outputText} = ts.transpileModule(source, {
  compilerOptions:{target:ts.ScriptTarget.ES2022, module:ts.ModuleKind.ESNext},
});
const {
  championPool, dayKey, filterGames, groupActivity, personalBests, rankName, rankValue,
} = await import("data:text/javascript;base64,"+Buffer.from(outputText).toString("base64"));

function game(n, overrides={}) {
  return {
    gameId:n, championId:1, win:true, individualPosition:"MIDDLE", patch:"16.24",
    gameStartTimestamp:new Date(2026, 11, 28, 22, n).getTime(), gameDuration:1600,
    kills:6, deaths:2, assists:9, vision:20, gold:14000, damage:23000, cs_per_min:8.2,
    ...overrides,
  };
}

test("filters intersect over the complete history, including records beyond page 1",()=>{
  const games=Array.from({length:25},(_,i)=>game(i,{win:false}));
  games.push(game(28,{championId:6,patch:"16.23"}));
  const options={champion:6,role:"MIDDLE",result:"win",date:"2026-12-28",patch:"16.23"};
  assert.deepEqual(filterGames(games,options).map(g=>g.gameId),[28]);
  assert.equal(filterGames(games,{...options,role:"TOP"}).length,0);
  assert.equal(filterGames(games,{result:"loss"}).length,25);
  assert.equal(filterGames(games,{}).length,26);
});

test("calendar and hourly report agree across local midnight and week boundary",()=>{
  const a=new Date(2026,11,27,23,59), b=new Date(2026,11,28,0,1);
  const games=[game(0,{gameStartTimestamp:+a}), game(1,{gameStartTimestamp:+b,win:false})];
  const {days,hours,weekdays}=groupActivity(games);
  assert.equal(dayKey(a),"2026-12-27");
  assert.equal(days.get(dayKey(a)).wins,1);
  assert.equal(hours[23].wins,1);
  assert.equal(hours[0].games,1);
  assert.equal(weekdays[6].wins,1);
  assert.deepEqual(weekdays[0],{games:1,wins:0});
});

test("personal bests exclude short games, preserve zeroes and handle absent CS",()=>{
  const games=[game(0,{kills:40,gameDuration:210}),game(1,{cs_per_min:null,vision:0}),
    game(2,{cs_per_min:0,vision:0}),game(3,{win:false}),game(4)];
  const stats=personalBests(games);
  assert.equal(stats.eligible,4);
  assert.equal(stats.longest,2);
  assert.equal(stats.records[0].game.gameId,1);
  assert.equal(personalBests(games.slice(1,3)).records.length,6);
  assert.equal(personalBests(games.slice(1,2)).records.length,5);
  assert.equal(personalBests([]).records.length,0);
  assert.deepEqual(championPool(games)[0],{id:1,games:5,wins:4,kills:64,deaths:10,assists:45});
});

test("LP progression handles promotions, demotions and apex tier changes",()=>{
  const value=(tier,rank,league_points)=>rankValue({tier,rank,league_points});
  assert.equal(value("GOLD","IV",10)-value("SILVER","I",92),18);
  assert.equal(value("GOLD","II",80)-value("GOLD","I",0),-20);
  assert.equal(value("MASTER","I",12)-value("DIAMOND","I",95),17);
  assert.equal(value("CHALLENGER","I",830)-value("GRANDMASTER","I",819),11);
  assert.equal(value("UNKNOWN","IV",2),null);
  assert.equal(rankName({tier:"MASTER",rank:"I"}),"Master");
});
