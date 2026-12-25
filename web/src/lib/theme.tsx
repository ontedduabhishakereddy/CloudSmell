import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { safeStorage } from "./utils";

export type ThemeChoice = "system" | "light" | "dark";
const KEY = "ccg-theme";
const store = safeStorage("local");

const ThemeContext = createContext<{ theme: ThemeChoice; setTheme: (t: ThemeChoice) => void }>({
  theme: "system",
  setTheme: () => {},
});

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<ThemeChoice>(() => (store.get(KEY) === "dark" ? "dark" : "light"));

  useEffect(() => {
    store.set(KEY, theme);
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () =>
      document.documentElement.classList.toggle("dark", theme === "dark" || (theme === "system" && media.matches));
    apply();
    media.addEventListener("change", apply);
    return () => media.removeEventListener("change", apply);
  }, [theme]);

  return <ThemeContext.Provider value={{ theme, setTheme }}>{children}</ThemeContext.Provider>;
}

export const useTheme = () => useContext(ThemeContext);
