import type { Config } from "tailwindcss";

export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#ecfdf5",
          100: "#d1fae5",
          500: "#0d9488",
          600: "#0d6e5b",
          700: "#0f5144",
          900: "#06332b",
        },
      },
    },
  },
  plugins: [],
} satisfies Config;
