import type { Metadata } from "next";
import "../globals.css";

export const metadata: Metadata = {
  title: "gamefoundry — Project Asset Workbench & OpenGameArt Explorer",
  description:
    "Project-driven game asset tracker, OpenGameArt reference explorer, and zero-cost Prompt + Reference Pack builder.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
