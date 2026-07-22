import type { Config } from 'tailwindcss'

const config: Config = {
  content: [
    './app/**/*.{ts,tsx}',
    './components/**/*.{ts,tsx}',
    './lib/**/*.{ts,tsx}',
  ],
  theme: {
    extend: {
      colors: {
        surface:  '#111827',
        panel:    '#1f2937',
        border:   '#374151',
        accent:   '#3b82f6',
        nominal:  '#22c55e',
        marginal: '#facc15',
        defect:   '#ef4444',
      },
    },
  },
  plugins: [],
}

export default config
