import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { ConexionProvider } from "@/lib/conexion";
import { Nav } from "@/components/Nav";

export const metadata: Metadata = {
  title: "Canal IA — La Tienda Del Repuesto",
  description: "De dónde vino cada venta del canal comercial IA",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="es" className="h-full antialiased">
      <body className="min-h-full flex flex-col">
        <ConexionProvider>
          <Nav />
          {children}
        </ConexionProvider>
      </body>
    </html>
  );
}
