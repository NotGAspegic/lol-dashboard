import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("../src/components/profile/coach/analysis.ts", import.meta.url), "utf8");
const {outputText} = ts.transpileModule(source, {
  compilerOptions:{target:ts.ScriptTarget.ES2022, module:ts.ModuleKind.ESNext},
});
const { analyse, trackGoal, evidence, displayValue } = await import(
  "data:text/javascript;base64,"+Buffer.from(outputText).toString("base64")
);

function game(id, overrides = {}) {
  return {
    id, started:id*1000, role:"JUNGLE", champion:12, opponent:19, duration:1800, win:true,
    gold15:225, cs15:4, cs20:12, objectives:2, rival_objectives:2, lead_minute:20,
    vision:31, rival_vision:24, participation:70, rival_participation:60, ...overrides,
  };
}
const games = (n,overrides) => Array.from({length:n},(_,i)=>game(n-i,overrides));
const metric = (report,key)=>report.findings.find(f=>f.key===key);

test("do not infer personal goals from sparse role or missing observations",()=>{
  assert.equal(analyse([],"").priority,undefined);
  assert.equal(analyse(games(4),"").priority,undefined);
  const sparse = [...games(4),game(5,{role:"UTILITY"})];
  assert.equal(analyse(sparse,"JUNGLE").priority,undefined);
  const report=analyse(games(8,{role:"UTILITY", gold15:null, rival_participation:null,
    objectives:0,rival_objectives:0,lead_minute:null}),"");
  for (const key of ["farm","opening","fights","objectives","closing"]) {
    assert.equal(metric(report,key).average,null);
  }
  assert.equal(report.priority.key,"vision");
  const noOpponent=analyse(games(7,{opponent:null,lead_minute:null}),"");
  assert.equal(noOpponent.priority,undefined);
});

test("farm uses change in CS gap, vision ties meet the target and KP uses points",()=>{
  const report=analyse(games(8,{cs15:9,cs20:3,vision:24}),"");
  assert.equal(report.priority.key,"farm");
  assert.equal(report.priority.average,-6);
  assert.equal(metric(report,"vision").hits,8);
  assert.equal(metric(report,"fights").average,10);
  assert.equal(displayValue("fights",10),"+10 pp");
  assert.equal(metric(report,"opening").change,null);
});

test("lead conversion counts only games with an observed lead, including losses",()=>{
  const gamesWithLead=games(10).map((g,i)=>({...g,win:i>=6}));
  const report=analyse([...gamesWithLead,game(0,{lead_minute:null})],"");
  const finding=metric(report,"closing");
  assert.equal(finding.average,40);
  assert.equal(finding.samples.length,10);
  assert.equal(report.priority.key,"closing");
  assert.match(evidence(finding),/won 4 of 10/);
});

test("opening trend compares the latest five measured games with five earlier ones",()=>{
  const report=analyse(games(11).map((g,i)=>({...g,gold15:i===4?null:i<6?400:-100})),"");
  const gold=metric(report,"opening");
  assert.equal(gold.average,150);
  assert.equal(gold.change,500);
  assert.equal(gold.samples[0].minute,15);
  assert.equal(metric(report,"farm").samples[0].minute,20);
});

test("goal uses first three qualifying starts after pinning, not old imports or missing data",()=>{
  const list=games(10).map(g=>({...g,role:g.id===4?"TOP":"JUNGLE",
    gold15:g.id===6?null:g.id===7?-50:20}));
  const goal={role:"JUNGLE",key:"opening",since:3000};
  const {results,expired}=trackGoal(list,goal);
  assert.equal(expired,false);
  assert.deepEqual(results.map(r=>r.game.id),[5,7,8]);
  assert.deepEqual(results.map(r=>r.hit),[true,false,true]);
  assert.equal(trackGoal(games(20),{...goal,since:0}).expired,true);
  assert.equal(trackGoal(games(12),{...goal,since:12000}).results.length,0);
});
