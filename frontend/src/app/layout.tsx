import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Dellivery NDR Rescue — Ops Console & Chat Simulator",
  description: "Multilingual AI rescue platform for failed COD shipments with deterministic safety guards and idempotent TMS write-backs.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable}`}>
      <body className="min-h-[100dvh] bg-[#F7F8F7] text-[#11181C] font-sans antialiased">
        {children}
      </body>
    </html>
  );
}
