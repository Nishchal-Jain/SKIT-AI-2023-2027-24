import { useEffect, useState } from 'react';
import { Leaf, Moon, Sun } from 'lucide-react';

const startTheme = () =>
  localStorage.getItem('theme') ||
  (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

export default function Header() {
  const [theme, setTheme] = useState(startTheme);
  const dark = theme === 'dark';

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('theme', theme);
  }, [theme]);

  return (
    <header className="header">
      <a href="/" className="brand"><Leaf size={20} /> EcoRoute AI</a>
      <nav>
        <a href="#planner">Plan</a>
        <a href="#comparison">Compare</a>
        <button type="button" onClick={() => setTheme(dark ? 'light' : 'dark')}
          aria-label={dark ? 'Switch to light mode' : 'Switch to dark mode'}>
          {dark ? <Sun size={20} /> : <Moon size={20} />}
        </button>
      </nav>
    </header>
  );
}