import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export type ThemePreference = "system" | "light" | "dark";

interface UiPreferencesContextValue {
  theme: ThemePreference;
  setTheme: (theme: ThemePreference) => void;
  hideValues: boolean;
  toggleHideValues: () => void;
}

const UiPreferencesContext = createContext<UiPreferencesContextValue | null>(null);

const THEME_KEY = "financas_web_theme";
const HIDE_VALUES_KEY = "financas_web_hide_values";

export function UiPreferencesProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<ThemePreference>(() => {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "light" || saved === "dark" || saved === "system") return saved;
    return "system";
  });

  const [hideValues, setHideValues] = useState<boolean>(
    () => localStorage.getItem(HIDE_VALUES_KEY) === "true",
  );

  useEffect(() => {
    localStorage.setItem(THEME_KEY, theme);
    const root = document.documentElement;
    const prefersDark =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches;
    const shouldBeDark = theme === "dark" || (theme === "system" && prefersDark);
    root.classList.toggle("dark", shouldBeDark);
  }, [theme]);

  const setTheme = (next: ThemePreference) => setThemeState(next);

  const toggleHideValues = () => {
    setHideValues((prev) => {
      const next = !prev;
      localStorage.setItem(HIDE_VALUES_KEY, String(next));
      return next;
    });
  };

  return (
    <UiPreferencesContext.Provider value={{ theme, setTheme, hideValues, toggleHideValues }}>
      {children}
    </UiPreferencesContext.Provider>
  );
}

export function useUiPreferences(): UiPreferencesContextValue {
  const ctx = useContext(UiPreferencesContext);
  if (!ctx) throw new Error("useUiPreferences deve ser usado dentro de UiPreferencesProvider.");
  return ctx;
}
