import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "@fontsource-variable/plus-jakarta-sans";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";

export const metadata: Metadata = {
  title: "CricPulse: live cricket, ball by ball",
  description:
    "A live match centre with ball-by-ball commentary, over predictions, fan chat and answers drawn from the match itself.",
  manifest: "/manifest.json",
  openGraph: {
    title: "CricPulse: live cricket, ball by ball",
    description: "Live score, over predictions, fan chat and an AI that only says what the match shows.",
    type: "website",
    siteName: "CricPulse",
  },
  icons: { icon: [{ url: "/icon.svg", type: "image/svg+xml" }], apple: "/icon-192.png" },
  appleWebApp: { capable: true, title: "CricPulse", statusBarStyle: "black-translucent" },
};
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#0E131B",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en-IN">
      <body>{children}</body>
    </html>
  );
}
