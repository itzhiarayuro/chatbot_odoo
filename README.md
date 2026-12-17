# Chatbot Odoo

Bot conversacional para ventas de repuestos, con integraciones para catálogo,
carrito, pedidos, pagos y logística. El repositorio conserva dos versiones:

- `v4/`: versión anterior.
- `v5/`: evolución independiente; consulta [`v5/README.md`](v5/README.md)
  para arquitectura, configuración y uso.

## Desarrollo

Consulta [`v5/README.md`](v5/README.md) antes de ejecutar el servicio. Las
pruebas de la API están en `v5/api/tests/`; ejecuta el workflow de GitHub
Actions o usa `pytest` en el entorno configurado para v5.

## Despliegue

Las guías están en `v5/DESPLIEGUE.md`. Los nombres de proyecto, IDs de hojas y
cuentas de servicio se representan con marcadores: configura los valores reales
en tu entorno y no los agregues al repositorio. Mantén las credenciales en el
gestor de secretos del despliegue o en archivos locales ignorados por Git.
