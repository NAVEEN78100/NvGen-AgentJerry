/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        display: ['"Bricolage Grotesque Variable"', 'system-ui', 'sans-serif'],
        sans: ['"Public Sans Variable"', 'system-ui', 'sans-serif'],
      },
      colors: {
        paper: '#F3F4F7',
        surface: '#FFFFFF',
        ink: { DEFAULT: '#1A1C2B', 2: '#4A5065', 3: '#5F6579' },  // ink-3 meets WCAG AA (4.5:1) on paper, white and line
        line: { DEFAULT: '#E2E4EB', strong: '#CDD1DC' },
        brand: { DEFAULT: '#26337A', hover: '#1C275F', soft: '#E8EBFA' },
        focus: '#3B5BDB',
        // field colours: text meets WCAG AA (4.5:1) on its own tint, on white and on paper
        f: {
          trigger: '#916408', triggerbg: '#FFF2D6',
          data: '#246ABA', databg: '#E2EEFD',
          audience: '#6F4DE2', audiencebg: '#EEE9FF',
          action: '#147956', actionbg: '#DDF4EA',
          approval: '#C32E48', approvalbg: '#FFE6EA',
          knowledge: '#107583', knowledgebg: '#DBF3F5',
          memory: '#A0458B', memorybg: '#F9E4F3',
          output: '#A75224', outputbg: '#FCE9DC',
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
