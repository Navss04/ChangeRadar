import path from "path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Standalone mode is enabled for Docker builds via env var
  output: process.env.NEXT_OUTPUT_STANDALONE === "true" ? "standalone" : undefined,
  devIndicators: false,
};

export default nextConfig;
