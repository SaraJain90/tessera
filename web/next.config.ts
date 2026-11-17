import type { NextConfig } from "next";

const apiUrl = process.env.TESSERA_API_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  devIndicators: false,
  // The browser only talks to this origin, so the API needs no CORS rules and sign-in cookies
  // stay first-party.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiUrl}/:path*` }];
  },
};

export default nextConfig;
