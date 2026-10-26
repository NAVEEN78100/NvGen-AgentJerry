/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        display: ['"Bricolage Grotesque Variable"', 'system-ui', 'sans-serif'],
        sans: ['"Public Sans Variable"', 'system-ui', 'sans-serif'],
      },
      colors: {
        paper: 'rgb(var(--paper) / <alpha-value>)',
        surface: 'rgb(var(--surface) / <alpha-value>)',
        ink: { DEFAULT: 'rgb(var(--ink) / <alpha-value>)', 2: 'rgb(var(--ink-2) / <alpha-value>)', 3: 'rgb(var(--ink-3) / <alpha-value>)' },
        line: { DEFAULT: 'rgb(var(--line) / <alpha-value>)', strong: 'rgb(var(--line-strong) / <alpha-value>)' },
        brand: { DEFAULT: 'rgb(var(--brand) / <alpha-value>)', hover: 'rgb(var(--brand-hover) / <alpha-value>)', soft: 'rgb(var(--brand-soft) / <alpha-value>)' },
        focus: 'rgb(var(--focus) / <alpha-value>)',
        // field colours: text meets WCAG AA (4.5:1) on its own tint, on surface and on paper, light and dark
        f: {
          trigger: 'rgb(var(--f-trigger) / <alpha-value>)', triggerbg: 'rgb(var(--f-triggerbg) / <alpha-value>)',
          data: 'rgb(var(--f-data) / <alpha-value>)', databg: 'rgb(var(--f-databg) / <alpha-value>)',
          audience: 'rgb(var(--f-audience) / <alpha-value>)', audiencebg: 'rgb(var(--f-audiencebg) / <alpha-value>)',
          action: 'rgb(var(--f-action) / <alpha-value>)', actionbg: 'rgb(var(--f-actionbg) / <alpha-value>)',
          approval: 'rgb(var(--f-approval) / <alpha-value>)', approvalbg: 'rgb(var(--f-approvalbg) / <alpha-value>)',
          knowledge: 'rgb(var(--f-knowledge) / <alpha-value>)', knowledgebg: 'rgb(var(--f-knowledgebg) / <alpha-value>)',
          memory: 'rgb(var(--f-memory) / <alpha-value>)', memorybg: 'rgb(var(--f-memorybg) / <alpha-value>)',
          output: 'rgb(var(--f-output) / <alpha-value>)', outputbg: 'rgb(var(--f-outputbg) / <alpha-value>)',
        },
      },
      fontSize: {
        '2xs': ['11px', '16px'],
      },
      boxShadow: {
        card: '0 1px 0 rgba(26,28,43,0.04), 0 1px 2px rgba(26,28,43,0.05)',
        pop: '0 12px 32px -8px rgba(26,28,43,0.22), 0 2px 6px rgba(26,28,43,0.08)',
      },
      keyframes: {
        shimmer: { '0%': { backgroundPosition: '-200% 0' }, '100%': { backgroundPosition: '200% 0' } },
      },
      animation: { shimmer: 'shimmer 1.6s linear infinite' },
    },
  },
  plugins: [],
}
