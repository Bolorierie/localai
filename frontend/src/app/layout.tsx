import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Local AI",
  description: "Local AI assistant powered by Ollama",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="h-full">{children}</body>
    </html>
  );
}
