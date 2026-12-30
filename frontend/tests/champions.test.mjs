import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("../src/app/champions/data.ts",import.meta.url),"utf8");
const {outputText}=ts.transpileModule(source,{
  compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext},
});
const {interval,link,pairings,sortRows,sampleSize}=await import(
  "data:text/javascript;base64,"+Buffer.from(outputText).toString("base64")
);

test("filtered report links preserve role, rank, region and patch",()=>{
  const filters={role:"BOTTOM",tier:"DIAMOND",region:"na1",patch:"16.24"};
  assert.equal(link(81,filters,202),"/champions/81?role=BOTTOM&tier=DIAMOND&region=na1&patch=16.24&opponent=202");
  assert.equal(link(null,{...filters,region:""}),"/champions?role=BOTTOM&tier=DIAMOND&patch=16.24");
});

test("unknown trends and ungraded champions stay below measured rows",()=>{
  const a={score:53,grade:"A",change:2};
  const b={score:45,grade:"D",change:-1};
  const c={score:55,grade:null,change:null};
  assert.deepEqual(sortRows([c,b,a],"score",false),[a,b,c]);
  assert.deepEqual(sortRows([c,b,a],"change",true),[b,a,c]);
  assert.deepEqual(sortRows([c,b,a],"change",false),[a,b,c]);
});

test("pair direction is from the chosen champion’s perspective",()=>{
  const a={games:20,wins:5,winrate:25}, b={games:20,wins:14,winrate:70};
  const c={games:1,wins:1,winrate:100};
  const data={opponents:[a,b,c],synergies:[c,b]};
  assert.deepEqual(pairings(data,"Counters"),[a]);
  assert.deepEqual(pairings(data,"Favorable"),[b]);
  assert.deepEqual(pairings(data,"Synergies"),[b,c]);
  assert.equal(pairings(data,"All matchups").length,3);
  assert.equal(sampleSize(1),"Very small");
  assert.equal(interval(c),"20.7% – 100.0%");
});
