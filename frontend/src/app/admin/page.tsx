import type {Metadata} from "next";
import Console from "./Console";

export const metadata:Metadata = {
  title:"Operations · Farsight", robots:{index:false,follow:false},referrer:"no-referrer",
};

export default function Administration() {
  return <Console/>;
}
