/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Inter"', "-apple-system", "BlinkMacSystemFont", '"Segoe UI"', "Roboto", "sans-serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      colors: {
        navy: {
          950: "#07152B",
          900: "#0B1F3A",
          800: "#173054",
          700: "#334155",
        },
        brand: {
          50: "#EFF4FB",
          100: "#D7E4F7",
          600: "#0B4EA2",
          700: "#083B7C",
        },
      },
    },
  },
  plugins: [],
};
