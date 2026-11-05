import { useSyncExternalStore } from "react";

export type Theme = "system" | "light" | "dark";
const KEY = "reeve:theme";
const listeners = new Set<() => void>();

function current(): Theme {
  const theme = document.documentElement.dataset.theme;
  return theme === "light" || theme === "dark" ? theme : "system";
}

function show(theme: Theme) {
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  listeners.forEach((listener) => listener());
}

export function setTheme(theme: Theme) {
  try {
    if (theme === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, theme);
  } catch {
    // The choice still holds until the page is closed.
  }
  show(theme);
}

// Another tab may have changed it.
window.addEventListener("storage", (event) => {
  if (event.key === KEY)
    show(
      event.newValue === "light" || event.newValue === "dark"
        ? event.newValue
        : "system",
    );
});

export function useTheme(): Theme {
  return useSyncExternalStore((listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }, current);
}
