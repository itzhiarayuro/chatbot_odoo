"use client";

import { useEffect, useState } from "react";
import { useConexion } from "./conexion";
import { ErrorApi } from "./api";

/** Trae datos de la API con el apiUrl/token actuales. Vuelve a pedir cuando
 * cambia la conexión o cualquiera de las `deps` (ej. el rango de fechas). */
export function useDatos<T>(
  cargar: (apiUrl: string, token: string) => Promise<T>,
  deps: unknown[] = []
) {
  const { apiUrl, token, listo } = useConexion();
  const [datos, setDatos] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(true);

  useEffect(() => {
    if (!listo) return;
    if (!apiUrl || !token) {
      // Sincroniza el estado de carga con la conexión configurada (externa a
      // este componente, viene de localStorage vía useConexion) — no es
      // estado derivado de props/estado de React.
      // eslint-disable-next-line react-hooks/set-state-in-effect -- sincroniza con la conexión, no con estado de React
      setCargando(false);
      setError("Configura la URL de la API y el token arriba para ver datos.");
      return;
    }
    let vivo = true;
    setCargando(true);
    setError(null);
    cargar(apiUrl, token)
      .then((d) => {
        if (vivo) setDatos(d);
      })
      .catch((e) => {
        if (vivo) setError(e instanceof ErrorApi ? e.message : String(e));
      })
      .finally(() => {
        if (vivo) setCargando(false);
      });
    return () => {
      vivo = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [apiUrl, token, listo, ...deps]);

  return { datos, error, cargando };
}
