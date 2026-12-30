import { Suspense } from "react";
import Champions from "./Champions";

export const metadata = { title: "Champion tier list · Farsight" };

export default function TierList() {
  return <Suspense fallback={<p>Loading tier list…</p>}><Champions/></Suspense>;
}
