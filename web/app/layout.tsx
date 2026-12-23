import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";
import { DemoBanner } from "@/components/demo-banner";
import { PublicDemoProvider } from "@/components/public-demo";
import { ThemeProvider } from "@/components/theme-provider";

// Self-hosted so the production build never reaches out to Google Fonts,
// which hangs in network-restricted build environments. Latin subsets from
// Fontsource: @fontsource-variable/hanken-grotesk 5.3.1 (variable weight) and
// @fontsource/source-serif-4 5.3.2 (400 only). OFL texts sit beside them.
// Code terms use the system monospace stack (--font-mono in globals.css).
const hankenGrotesk = localFont({
  src: "./fonts/HankenGrotesk-latin.woff2",
  variable: "--font-sans",
  weight: "400 700",
  display: "swap",
});

const sourceSerif = localFont({
  src: "./fonts/SourceSerif4-latin-400.woff2",
  variable: "--font-serif",
  weight: "400",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Stepwise",
  description: "Turn tutorial videos and screenshots into structured, queryable knowledge",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${hankenGrotesk.variable} ${sourceSerif.variable} h-full`} suppressHydrationWarning>
      <body className="h-full flex flex-col bg-background text-foreground font-sans antialiased">
        <ThemeProvider>
          <DemoBanner />
          <PublicDemoProvider>
            <main className="flex-1 min-h-0">{children}</main>
          </PublicDemoProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
