export const roles: Record<string,string> = {
  "":"All roles",TOP:"Top",JUNGLE:"Jungle",MIDDLE:"Mid",BOTTOM:"Bot",UTILITY:"Support",
};
export const ranks = ["Challenger","Grandmaster","Master","Diamond","Emerald","Platinum","Gold","Silver","Bronze","Iron"];
export const grades = ["S+","S","A","B","C","D","Unrated"];
export type Filters = {role:string; tier:string; region:string; patch:string};
export type Sample = {games:number; wins:number; winrate:number};
export type Entry<T=number> = Sample & {id:T};
export type Champion = Sample & {
  champion:number; score:number; grade:string|null; pickrate:number; kda:number;
  dpm:number; gpm:number; history:(Sample|null)[]; change:number|null;
};
export type Meta = {
  matches:number; rows:Champion[]; trend_patches:string[];
  filters:{patches:string[]; regions:string[]; total:number; estimated:number};
};
export type Report = {
  loadable:number|null;
  coverage: Record<"games"|"runes"|"builds"|"orders"|"skills",number>;
  opponents:Entry[]; synergies:Entry[]; roles:Entry<string>[];
  runes:Entry<number[]>[]; builds:Entry<number[]>[]; items:Entry[];
  orders:Entry<number[]>[]; skills:Entry<number[]>[]; pairs:Entry<number[]>[];
};
export const fmt = (n:number) => n.toLocaleString("en-US");
export const percent = (n:number) => n.toFixed(1)+"%";
export const delta = (n:number) => (n>0?"+":"")+n.toFixed(1)+" pp";
export const sampleSize = (n:number) => n<10 ? "Very small" : n<30 ? "Small" : n<100 ? "Moderate" : "Large";

export function interval({wins,games}: Sample) {
  // 95% Wilson score interval for the observed win proportion.
  const p=wins/games, z=1.96, d=1+z*z/games;
  const mid=(p+z*z/(2*games))/d;
  const margin=z*Math.sqrt((p*(1-p)+z*z/(4*games))/games)/d;
  return percent(Math.max(0,mid-margin)*100)+" – "+percent(Math.min(1,mid+margin)*100);
}

export const columns = {score:"Tier",winrate:"Win rate",pickrate:"Pick rate",kda:"KDA",games:"Games",change:"Trend"};
export type Sort = keyof typeof columns;
export function sortRows(rows:Champion[], sort:Sort, asc:boolean) {
  return [...rows].sort((a,b)=>{
    if (sort==="score" && Boolean(a.grade)!==Boolean(b.grade)) return a.grade?-1:1;
    const x=a[sort],y=b[sort];
    if (x==null || y==null) return Number(x==null)-Number(y==null) || b.games-a.games;
    return (asc?1:-1)*(x-y)||b.games-a.games||a.champion-b.champion;
  });
}

export function link(id:number|null, f:Filters, opponent?:number) {
  const params=new URLSearchParams();
  for(const [key,value] of Object.entries(f)) if(value) params.set(key,value);
  if(opponent) params.set("opponent",String(opponent));
  return "/champions"+(id?"/"+id:"")+(params.size?"?"+params:"");
}

export const groups=["All matchups","Counters","Favorable","Synergies"] as const;
export type Group = typeof groups[number];
export function pairings(data:Report, group:Group) {
  const pairs=group==="Synergies"?data.synergies:data.opponents;
  const score=(r:Entry)=>(r.wins+20)/(r.games+40);
  return pairs.filter(r=>group==="All matchups"||group==="Synergies"||
    (r.games>=3 && (group==="Counters"?r.winrate<50:r.winrate>50)))
    .sort((a,b)=>group==="All matchups"?b.games-a.games:
      Number(a.games<3)-Number(b.games<3)||(group==="Counters"?1:-1)*(score(a)-score(b))||b.games-a.games);
}
