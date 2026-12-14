/**** Next.js config ****/
const path = require('path'); // <-- tambahkan baris ini

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Reduce ChunkLoadError when dev server or disk is slow
  experimental: {
    staleTimes: { dynamic: 30, static: 180 },
  },
  images: {
    remotePatterns: [],
  },
  async rewrites() {
    // Backend URL for /api proxy. Use localhost:8000 when FE and BE run on same machine.
    const backendUrl =
      process.env.BACKEND_URL ||
      process.env.NEXT_PUBLIC_CONTROL_PLANE_URL ||
      'http://localhost:8000';
    return [
      // Exclude routes that have Next.js route handlers
      {
        source: '/api/clusters/:id/backups',
        destination: '/api/clusters/:id/backups', // Keep as Next.js route
      },
      {
        source: '/api/clusters/:id/backup-plans',
        destination: '/api/clusters/:id/backup-plans', // Keep as Next.js route
      },
      {
        source: '/api/clusters/:id/backup-summary',
        destination: '/api/clusters/:id/backup-summary', // Keep as Next.js route
      },
      // Anomaly detection routes - use Next.js route handlers
      {
        source: '/api/clusters/:id/anomaly-detection/:path*',
        destination: '/api/clusters/:id/anomaly-detection/:path*', // Keep as Next.js route
      },
      // Rewrite all other /api routes to backend
      {
        source: '/api/:path*',
        destination: `${backendUrl}/:path*`,
      },
    ];
  },
  // <-- tambahkan blok webpack ini
  webpack(config) {
    config.resolve.alias = {
      ...(config.resolve.alias || {}),
      '@': path.resolve(__dirname),
    };
    return config;
  },
};

module.exports = nextConfig;