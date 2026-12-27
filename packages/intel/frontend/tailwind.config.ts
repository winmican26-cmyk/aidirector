import type { Config } from 'tailwindcss';

const config: Config = {
  content: [
    './src/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      colors: {
        bg: { primary: '#0a0a0f', secondary: '#12121a', card: '#16161f', hover: '#1e1e2a' },
        border: { subtle: '#2a2a3a', default: '#3a3a4a' },
        text: { primary: '#e8e8f0', secondary: '#9090a8', muted: '#606078' },
      },
    },
  },
  plugins: [],
};

export default config;
