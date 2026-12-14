/**** Tailwind CSS config ****/
/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: [
    './app/**/*.{ts,tsx}',
    './components/**/*.{ts,tsx}',
    './pages/**/*.{ts,tsx}'
  ],
  theme: {
    extend: {
      colors: {
        brand: {
          DEFAULT: '#1e3a8a', // Navy blue
          dark: '#0c1f4d'
        },
        cream: {
          DEFAULT: '#f5f1e8',
          light: '#faf8f3',
          dark: '#e8e0d0'
        },
        gold: {
          DEFAULT: '#d4af37',
          light: '#f4e4bc',
          dark: '#a08400'
        }
      }
    }
  },
  plugins: []
};


