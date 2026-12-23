"use client";

import { ThemeProvider as NextThemesProvider } from "next-themes";

// Follows the system's light/dark setting. next-themes sets the `dark` class
// on <html> from an inline script before first paint, so there is no flash
// of the wrong theme. A manual switch comes with the new sidebar.
export function ThemeProvider({ children }: { children: React.ReactNode }) {
  return (
    <NextThemesProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      {children}
    </NextThemesProvider>
  );
}
