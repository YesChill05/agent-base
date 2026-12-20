import type { NextConfig } from "next";
const config: NextConfig = {
  async rewrites() {
    const origin = process.env.FASTAPI_ORIGIN || "http://127.0.0.1:8000";
    return [{ source: "/api/:path*", destination: origin + "/api/:path*" }];
  },
};
export default config;
