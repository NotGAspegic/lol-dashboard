import type { Metadata } from "next";
import { Analytics } from "@vercel/analytics/next";
import { SpeedInsights } from "@vercel/speed-insights/next";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/latin-600.css";
import "@fontsource/inter/latin-700.css";
import "@fontsource/inter/latin-800.css";
import "./globals.css";
import "./dashboard.css";
import "./analytics.css";
import Navbar from "@/components/ui/Navbar";
import Footer from "@/components/ui/Footer";
import Providers from "./providers";

export const metadata: Metadata = {
  title: "Farsight — League of Legends Analytics",
  description:
    "Advanced League of Legends analytics with deep match analysis, gold curve visualization, vision tracking, and ML-powered tilt detection.",
  metadataBase: new URL("https://farsight-gg.vercel.app"),
  openGraph: {
    title: "Farsight — League of Legends Analytics",
    description:
      "Advanced League of Legends analytics with deep match analysis, gold curve visualization, vision tracking, and ML-powered tilt detection.",
    url: "https://farsight-gg.vercel.app",
    siteName: "Farsight",
    images: [
      {
        url: "/graph.png",
        width: 512,
        height: 512,
        alt: "Farsight logo",
      },
    ],
    locale: "en_US",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Farsight — League of Legends Analytics",
    description:
      "Advanced League of Legends analytics with deep match analysis, gold curve visualization, vision tracking, and ML-powered tilt detection.",
    images: ["/graph.png"],
  },
  icons: {
    icon: [
      { url: "/favicon/favicon.ico?v=2", sizes: "16x16 32x32 48x48" },
      { url: "/favicon/favicon-96x96.png?v=2", sizes: "96x96", type: "image/png" },
      { url: "/favicon/favicon.svg?v=2", sizes: "any", type: "image/svg+xml" },
    ],
    apple: "/favicon/apple-touch-icon.png?v=2",
  },
  manifest: "/favicon/site.webmanifest?v=2",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
        <body
          className="min-h-screen antialiased"
          style={{ background: "var(--app-bg)", color: "var(--foreground)", fontFamily: "Inter, sans-serif" }}
        >
        <Providers>
          <Navbar />
          <main className="wrap main-content">
            {children}
          </main>
          <Footer />
        </Providers>
        <Analytics />
        <SpeedInsights />
      </body>
    </html>
  );
}
