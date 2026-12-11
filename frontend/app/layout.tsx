import type { Metadata } from "next";
import localFont from "next/font/local";
import { headers } from "next/headers";
import "./globals.css";
import { PRODUCT_NAME } from "@/lib/product";

const inter = localFont({
  src: "./fonts/inter.woff2",
  variable: "--font-inter",
  display: "swap",
});
import { TooltipProvider } from "@/components/ui/tooltip";
import { ThemeProvider } from "@/components/theme-provider";
import { AuthProvider } from "@/context/auth-context";
import { BrandProvider } from "@/context/brand-context";
import { SettingsProvider } from "@/context/settings-context";
import { Providers } from "@/components/providers";

export const metadata: Metadata = {
  title: PRODUCT_NAME,
  description: `${PRODUCT_NAME}: everything your organisation needs, complete.`,
};

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  // React 19 propagates the nonce from <html> to every inline <script> and
  // <style> React generates during server rendering, which covers Next.js RSC
  // payload scripts. The nonce value is injected per-request by proxy.ts.
  const nonce = (await headers()).get("x-nonce") ?? undefined;

  return (
    <html lang="en" suppressHydrationWarning nonce={nonce}>
      <body className={inter.className}>
        <ThemeProvider
          attribute="class"
          defaultTheme="light"
          enableSystem={false}
          disableTransitionOnChange
        >
          <AuthProvider>
            <Providers>
              <BrandProvider>
                <SettingsProvider>
                  <TooltipProvider delayDuration={300}>{children}</TooltipProvider>
                </SettingsProvider>
              </BrandProvider>
            </Providers>
          </AuthProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
