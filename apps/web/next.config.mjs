/** @type {import('next').NextConfig} */
// The browser talks to the worker through this same-origin proxy (/worker/*),
// so the studio works behind remote previews/tunnels where only :3000 is exposed
// and no CORS preflight is needed. Override the upstream with WORKER_INTERNAL_URL.
const WORKER_INTERNAL_URL = (process.env.WORKER_INTERNAL_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");

const nextConfig = {
  reactStrictMode: true,
  eslint: { ignoreDuringBuilds: true },
  images: { unoptimized: true },
  async rewrites() {
    return [{ source: "/worker/:path*", destination: `${WORKER_INTERNAL_URL}/:path*` }];
  },
};

export default nextConfig;
