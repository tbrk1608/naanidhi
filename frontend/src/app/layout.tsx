import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "VaultFlow — Private Local Personal Finance",
  description:
    "100% offline, private, self-hosted personal finance tracker for US and India accounts with budgeting, net worth, recurring bills, and local Ollama AI insights.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="antialiased selection:bg-teal-700/20 selection:text-teal-900 dark:selection:bg-teal-400/20 dark:selection:text-teal-200">
        {children}
      </body>
    </html>
  );
}
