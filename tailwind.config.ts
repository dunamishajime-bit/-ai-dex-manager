import type { Config } from "tailwindcss";

const config: Config = {
    content: [
        "./pages/**/*.{js,ts,jsx,tsx,mdx}",
        "./components/**/*.{js,ts,jsx,tsx,mdx}",
        "./app/**/*.{js,ts,jsx,tsx,mdx}",
    ],
    theme: {
        extend: {
            colors: {
                primary: "var(--color-primary)",
                secondary: "var(--color-secondary)",
                success: "var(--color-success)",
                danger: "var(--color-danger)",
                warning: "var(--color-warning)",
                background: "var(--background)",
                foreground: "var(--foreground)",
                "cyber-black": "#061326",
                "cyber-gray": "#12263e",
                "glass": "rgba(255, 255, 255, 0.05)",
                "gold-100": "#e5f6ff",
                "gold-200": "#ccecff",
                "gold-300": "#9adaff",
                "gold-400": "#64caff",
                "gold-500": "#38bdf8",
                "gold-600": "#2589d9",
                "gold-700": "#1b609e",
                "gold-800": "#103e70",
            },
            fontFamily: {
                sans: ['Inter', 'Noto Sans JP', 'sans-serif'],
                mono: ['JetBrains Mono', 'Share Tech Mono', 'monospace'],
            },
            backgroundImage: {
                "gradient-radial": "radial-gradient(var(--tw-gradient-stops))",
                "gradient-conic":
                    "conic-gradient(from 180deg at 50% 50%, var(--tw-gradient-stops))",
                'grid-pattern': "linear-gradient(to right, #12263e 1px, transparent 1px), linear-gradient(to bottom, #12263e 1px, transparent 1px)",
            },
            animation: {
                flash: 'flash 0.5s ease-in-out',
                scanline: 'scanline 2s linear infinite',
            },
            keyframes: {
                flash: {
                    '0%, 100%': { opacity: '0' },
                    '50%': { opacity: '0.8' },
                },
                scanline: {
                    '0%': { top: '0%' },
                    '100%': { top: '100%' },
                }
            },
        },
    },
    plugins: [],
};
export default config;
