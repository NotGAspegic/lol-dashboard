import { Suspense } from "react";
import { notFound } from "next/navigation";
import Champions from "../Champions";

export default async function ChampionPage({params}:{params:Promise<{championId:string}>}) {
  const {championId} = await params;
  if (!/^[1-9]\d{0,5}$/.test(championId)) notFound();
  return <Suspense fallback={<p>Loading champion…</p>}><Champions id={Number(championId)}/></Suspense>;
}
