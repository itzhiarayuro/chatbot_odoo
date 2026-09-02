"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

type ConexionCtx = {
  apiUrl: string;
  token: string;
  setApiUrl: (v: string) => void;
  setToken: (v: string) => void;
  listo: boolean;
};

const CLAVE_URL = "panel.apiUrl";
const CLAVE_TOKEN = "panel.token";
const Ctx = createContext<ConexionCtx | null>(null);

export function ConexionProvider({ children }: { children: ReactNode }) {
  const [apiUrl, setApiUrlState] = useState("");
  const [token, setTokenState] = useState("");
  const [listo, setListo] = useState(false);

  // La URL/token viven en localStorage del navegador, nunca en el servidor:
  // es una credencial (CONFIG_ADMIN_TOKEN) y este panel no tiene backend
  // propio — cada pestaña habla directo con la API. Se lee en un efecto (no
  // en el estado inicial) a propósito: leerlo durante el render produciría
  // un mismatch de hidratación entre el HTML del servidor (sin localStorage)
  // y el del cliente.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- sincroniza con localStorage, no con estado de React
    setApiUrlState(localStorage.getItem(CLAVE_URL) || "");
    setTokenState(localStorage.getItem(CLAVE_TOKEN) || "");
    setListo(true);
  }, []);

  const setApiUrl = (v: string) => {
    setApiUrlState(v);
    localStorage.setItem(CLAVE_URL, v);
  };
  const setToken = (v: string) => {
    setTokenState(v);
    localStorage.setItem(CLAVE_TOKEN, v);
  };

  return (
    <Ctx.Provider value={{ apiUrl, token, setApiUrl, setToken, listo }}>
      {children}
    </Ctx.Provider>
  );
}

export function useConexion(): ConexionCtx {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useConexion debe usarse dentro de <ConexionProvider>");
  return ctx;
}
