import type { Metadata } from "next";
import { headers } from "next/headers";
import type { ReactNode } from "react";

import { CompareBar } from "@/features/catalog/compare";
import { StoreProvider } from "@/features/store/store-context";
import { brandStyle, lookOf } from "@/lib/branding";
import { getBootstrap } from "@/lib/server-api";

import { Providers } from "./providers";
import "./globals.css";

async function requestHost(): Promise<string> {
  const h = await headers();
  return h.get("host") ?? "";
}

export async function generateMetadata(): Promise<Metadata> {
  const { data } = await getBootstrap(await requestHost());
  const name = data?.branding.store_name ?? "Store";
  return { title: { default: name, template: `%s · ${name}` } };
}

export default async function RootLayout({ children }: { children: ReactNode }) {
  const { status, data } = await getBootstrap(await requestHost());

  if (!data) {
    const message =
      status === 403
        ? "This store is currently unavailable."
        : status === 404
          ? "No store is configured for this address."
          : "The store could not be loaded. Please try again shortly.";
    return (
      <html lang="en">
        <body className="flex min-h-screen items-center justify-center p-8 text-center">
          <p className="text-lg">{message}</p>
        </body>
      </html>
    );
  }

  const look = lookOf(data.branding);
  return (
    <html lang={data.tenant.locale ?? "en"} style={brandStyle(data.branding)} data-cp-look={look.name}>
      <body className="min-h-screen antialiased">
        {look.fonts ? <link rel="stylesheet" href={look.fonts} precedence="default" /> : null}
        <Providers>
          <StoreProvider value={data}>
            {children}
            <CompareBar />
          </StoreProvider>
        </Providers>
      </body>
    </html>
  );
}
