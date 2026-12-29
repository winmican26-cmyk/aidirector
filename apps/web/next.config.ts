import path from "node:path";
import type { NextConfig } from "next";
import { withSentryConfig } from "@sentry/nextjs";

const isDev = process.env.NODE_ENV === "development";
const configuredApiOrigin = (() => {
  try {
    return process.env.NEXT_PUBLIC_API_URL ? new URL(process.env.NEXT_PUBLIC_API_URL).origin : "";
  } catch {
    return "";
  }
})();

const cspDirectives = [
  "default-src 'self'",
  // Scripts: allow self + Next.js inline chunks + Google APIs for Firebase Auth
  isDev
    ? "script-src 'self' 'unsafe-eval' 'unsafe-inline' https://apis.google.com"
    : "script-src 'self' 'unsafe-inline' https://apis.google.com",
  // Styles: allow self + inline (Tailwind inlines critical CSS)
  "style-src 'self' 'unsafe-inline'",
  // Keep browser workers limited to this app and blob URLs.
  "worker-src 'self' blob:",
  "child-src 'self' blob:",
  // Images: allow self + data URIs + Google user avatars + R2 public bucket
  "img-src 'self' data: blob: https://*.cloudflare.com https://*.r2.cloudflarestorage.com https://lh3.googleusercontent.com",
  `media-src 'self' blob: https://*.r2.cloudflarestorage.com ${configuredApiOrigin}`,
  // Fonts: self only
  "font-src 'self'",
  // Connect: API + Firebase Auth + Google APIs + Sentry + Stripe
  [
    "connect-src 'self'",
    "https://identitytoolkit.googleapis.com https://securetoken.googleapis.com https://*.firebaseapp.com https://www.googleapis.com https://sentry.io https://*.ingest.sentry.io",
    "https://api.stripe.com",
    "https://*.r2.cloudflarestorage.com",
    configuredApiOrigin,
    isDev ? "ws://localhost:*" : "",
  ]
    .filter(Boolean)
    .join(" "),
  // Frames: Stripe payment element + Firebase Auth Google Sign-In popup/iframe
  "frame-src 'self' https://js.stripe.com https://hooks.stripe.com https://*.firebaseapp.com https://accounts.google.com",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  ...(isDev ? [] : ["upgrade-insecure-requests"]),
].join("; ");

const securityHeaders = [
  { key: "X-DNS-Prefetch-Control", value: "on" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  { key: "Content-Security-Policy", value: cspDirectives },
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  typedRoutes: true,
  compress: true,
  poweredByHeader: false,
  // Pin the file-tracing root to apps/web so the monorepo lockfile at the
  // repo root doesn't drag Next.js up a level (was causing /_next route 404s).
  outputFileTracingRoot: path.resolve(__dirname),
  // "standalone" produces a minimal self-contained server bundle for the
  // Dockerfile (apps/web/Dockerfile) — set only for that build, not for the
  // primary Vercel deploy path (deploy.yml), which has its own optimized
  // output format and doesn't want/need this.
  ...(process.env.NEXT_OUTPUT_STANDALONE === "true" ? { output: "standalone" as const } : {}),

  async headers() {
    return [
      {
        source: "/((?!__/auth/).*)",
        headers: securityHeaders,
      },
    ];
    },
    async rewrites() {
        return [
        {
        source: "/__/auth/:path*",
        destination: "https://aidirector-5ea19.firebaseapp.com/__/auth/:path*",
      },
      ];
    },
};

export default withSentryConfig(nextConfig, {
  silent: !process.env.CI,
  org: process.env.SENTRY_ORG,
  project: process.env.SENTRY_PROJECT,
  authToken: process.env.SENTRY_AUTH_TOKEN,
  widenClientFileUpload: true,
  sourcemaps: { disable: false },
  // Replaces deprecated `disableLogger` — treeshake debug logs at build time
  webpack: {
    treeshake: {
      removeDebugLogging: true,
    },
    automaticVercelMonitors: false,
  },
});
