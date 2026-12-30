"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Layers3, Code2, Moon, Star, Sun, Swords, Trophy, Home } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useTheme } from "next-themes";
import FavoriteSummonerCard from "@/components/ui/FavoriteSummonerCard";
import { useFavorites, toggleFavoriteSummoner } from "@/lib/favoriteSummoners";

const links = [
  { href: "/", name: "Home", icon: Home },
  { href: "/#leaderboard", name: "Leaderboard", icon: Trophy },
  { href: "/champions", name: "Champions", icon: Layers3 },
  { href: "/draft", name: "Draft Analyzer", icon: Swords },
];
function subscribe(callback: () => void) {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}

export default function Navbar() {
  const pathname = usePathname();
  const hash = useSyncExternalStore(subscribe, () => location.hash, () => "");
  const { resolvedTheme, setTheme } = useTheme();
  const favorites = useFavorites();
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const close = () => { if (menu.current) menu.current.open = false; };
    close();
    const outside = (e: PointerEvent) => { if (!menu.current?.contains(e.target as Node)) close(); };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [pathname, hash]);

  return (
    <header className="topbar">
      <div className="wrap">
        <Link className="brand" href="/">
          <svg width="38" height="38" viewBox="0 0 42 42" aria-hidden="true">
            <path fill="currentColor" d="M1 21 21 4l16 13-16-7L8 21l6 7zm40 0L21 38 5 25l16 7 13-11-6-7z"/>
            <path fill="currentColor" d="m21 12 3 6 6 3-6 3-3 6-3-6-6-3 6-3z"/>
          </svg>
          Farsight
        </Link>
        <nav aria-label="Main">
          {links.map(({ href, name, icon: Icon }) => (
            <a key={href} href={href} aria-label={name}
              aria-current={href === (pathname === "/" ? pathname + hash : pathname) ||
                (href === "/champions" && pathname.startsWith("/champions/")) ? "page" : undefined}>
              <Icon size={17} /><span>{name}</span>
            </a>
          ))}
        </nav>
        <div className="utilities">
          <details ref={menu} onToggle={e => setOpen(e.currentTarget.open)}>
            <summary aria-label="Favorites"><Star size={17}/><span>Favorites</span>{favorites.length > 0 && <b>{favorites.length}</b>}</summary>
            {open && <FavoritesList />}
          </details>
          <a aria-label="GitHub" href="https://github.com/NotGAspegic/lol-dashboard" target="_blank" rel="noopener noreferrer"><Code2 size={19}/></a>
          <button aria-label="Toggle color theme" onClick={() => setTheme(resolvedTheme === "light" ? "dark" : "light")}>
            <Sun size={20} className="sun"/><Moon size={19} className="moon"/>
          </button>
        </div>
      </div>
    </header>
  );
}

function FavoritesList() {
  const favorites = useFavorites();
  return <div className="favorites-menu">
    <strong>Favorite players</strong>
    {!favorites.length && <p className="text-dim mt-2">Star a player to keep their profile here.</p>}
    {favorites.map(f => <FavoriteSummonerCard key={f.puuid} favorite={f} compact onRemove={() => toggleFavoriteSummoner(f)} />)}
  </div>;
}
