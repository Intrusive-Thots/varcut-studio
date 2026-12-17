import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "VarCut Studio — AI Video Variable Editor",
  description:
    "Local-first hybrid AI video variable editor with automatic entity discovery, SAM 2.1 mask tracking, Wan 2.2 / Kling O1 rendering, and integrated audio studio.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-studio-bg font-sans text-studio-text antialiased selection:bg-accent/30 selection:text-white">
        {children}
      </body>
    </html>
  );
}
