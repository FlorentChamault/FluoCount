import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // En production, Caddy envoie /api vers FastAPI. Cette règle ne sert qu'en développement.
  rewrites: async () =>
    process.env.API_URL ? [{ source: "/api/:path*", destination: `${process.env.API_URL}/api/:path*` }] : [],
};

export default config;
