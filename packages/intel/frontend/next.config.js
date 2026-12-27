const backendOrigin = process.env.OMEGACLIPS_API_ORIGIN || 'http://127.0.0.1:8685';

/** @type {import('next').NextConfig} */
const nextConfig = {
    async rewrites() {
        return [
            {
                source: '/api/:path*',
                destination: `${backendOrigin}/api/:path*`,
            },
        ];
    },
    experimental: {
        serverActions: {
            bodySizeLimit: '10mb',
        },
    },
};

module.exports = nextConfig;
