export type Heartbeat = {at:number};
export type Usage = {used:number;limit:number;reserve:number};
export type Counts = {success:number;failure:number;retry:number;matches:number;profiles:number;blocked:number};
export type Sample = Heartbeat & {bytes:number};
export type Database = Sample & {
  players:number;matches:number;due:number;failed:number;latest:number|null;ping_ms:number;
  tables:{name:string;bytes:number;indexes:number}[];
};
export type Workers = {
  ping_ms:number;queues:Record<string,number>; short:Usage;long:Usage;denied:number;cooldown:number;
  collector:(Heartbeat & {region?:string;tier?:string;phase:string;players:number;games:number;errors:number;limit_mb:number})|null;
  scheduler:(Heartbeat & {reason:string;dispatched:number})|null;
  interactive:Heartbeat|null;background:Heartbeat|null;
  storage:Sample[];hourly:(Counts&Heartbeat)[];totals:Counts;
};
export type Overview = {
  at:number;limit_mb:number;database:Database|null;redis:Workers|null;
  schedule:{enabled:boolean;hours:number;batch:number};
  api:{requests:number;errors:number;p95_ms:number|null;cache:{hit:number;miss:number;error:number;joined:number}};
};
export const count = (n:number)=>n.toLocaleString("en-US");
export const mb = (n:number)=>(n/1e6).toFixed(1)+" MB";
export const width = (n:number,total:number)=>Math.max(0,Math.min(100,total?n*100/total:0))+"%";
export function age(now:number, at?:number) {
  if(at==null) return "No recent signal";
  const seconds=Math.max(0,now-at);
  if(seconds<60) return seconds+"s ago";
  if(seconds<3600) return Math.floor(seconds/60)+"m ago";
  return Math.floor(seconds/3600)+"h ago";
}

export function storage(used:number,limitMB:number) {
  const max=limitMB*1e6;
  return {remaining:Math.max(0,max-used), percent:used*100/max,
    state:used>=max?"Paused":used>=max*.9?"Near limit":"Within limit"};
}

export function schedulerStatus(data:Overview) {
  const {schedule,redis,at,database}=data;
  if(!schedule.enabled) return "Disabled";
  if(database && storage(database.bytes,data.limit_mb).state==="Paused") return "Storage cutoff";
  if(!redis) return "Unknown";
  if(redis.denied>0) return "Riot key rejected";
  if(!redis.scheduler || at-redis.scheduler.at>150) return "No recent tick";
  const names:Record<string,string>={idle:"Up to date",dispatched:"Dispatching",storage_cutoff:"Storage cutoff",
    backlog:"Waiting for workers",leased:"Already scheduled",riot_denied:"Riot key rejected",disabled:"Disabled"};
  return names[redis.scheduler.reason]??"Waiting";
}
