import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("../src/app/admin/status.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
});
const { mb, width, storage, schedulerStatus, age } = await import(
  "data:text/javascript;base64," + Buffer.from(outputText).toString("base64")
);

test("database usage uses decimal MB, warns at 90% and clamps past the cutoff", () => {
  assert.equal(mb(729_636_864), "729.6 MB");
  assert.equal(storage(729_636_864, 900).remaining, 170_363_136);
  assert.equal(storage(809_999_999, 900).state, "Within limit");
  assert.equal(storage(810_000_000, 900).state, "Near limit");
  assert.equal(storage(900_000_000, 900).state, "Paused");
  assert.equal(storage(920_000_000, 900).remaining, 0);
  assert.equal(width(920, 900), "100%");
  assert.equal(width(0, 0), "0%");
});

test("stale worker data cannot appear current", () => {
  const snapshot = {
    at: 1000, limit_mb: 900, database: { bytes: 800_000_000 },
    schedule: { enabled: true }, redis: { denied: 0, scheduler: { at: 999, reason: "dispatched" } },
  };
  assert.equal(schedulerStatus(snapshot), "Dispatching");
  assert.equal(schedulerStatus({ ...snapshot, at: 1150 }), "No recent tick");
  assert.equal(schedulerStatus({ ...snapshot, redis: null }), "Unknown");
  snapshot.redis.denied = 600;
  assert.equal(schedulerStatus(snapshot), "Riot key rejected");
  snapshot.database.bytes = 900_000_000;
  assert.equal(schedulerStatus(snapshot), "Storage cutoff");
  snapshot.schedule.enabled = false;
  assert.equal(schedulerStatus(snapshot), "Disabled");
  assert.equal(age(100, 105), "0s ago");
  assert.equal(age(600, 500), "1m ago");
  assert.equal(age(600), "No recent signal");
});
