import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  async rewrites() {
    const backend = process.env.FARSIGHT_API_ORIGIN ||
      (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "");
    if (!backend) return [];
    const url = new URL(backend);
    if (url.username || url.password || url.search || url.hash || url.pathname !== "/" ||
        (url.protocol !== "https:" &&
         !(url.protocol === "http:" && ["localhost", "127.0.0.1"].includes(url.hostname)))) {
      throw new Error("FARSIGHT_API_ORIGIN must be an HTTPS origin or loopback HTTP address");
    }
    return [
      {
        source: "/api/:path*",
        destination: url.origin + "/api/:path*",
      },
    ];
  },
  images: {
    remotePatterns: [
      {
        protocol: "https",
        hostname: "ddragon.leagueoflegends.com",
      },
      {
        protocol: "https",
        hostname: "cdn.merakianalytics.com",
      },
    ],
  },
};

export default nextConfig;
