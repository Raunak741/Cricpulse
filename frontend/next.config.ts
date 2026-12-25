import type { NextConfig } from "next";

// Production is a static export that the API server hosts itself, so the page, the API and the
// WebSocket share one origin. In development, `next dev` forwards API calls to port 8000.
const dev = process.env.NODE_ENV === "development";

const config: NextConfig = dev
  ? { rewrites: async () => [{ source: "/api/:path*", destination: "http://127.0.0.1:8000/api/:path*" }] }
  : { output: "export", images: { unoptimized: true }, eslint: { ignoreDuringBuilds: true } }; // `npm run lint` is a step of its own

export default config;
