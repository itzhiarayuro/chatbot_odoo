#!/usr/bin/env bash
#
# Despliegue de v5 a Cloud Run.
#
# Uso:
#   ./desplegar.sh              # build + deploy + verificación
#   ./desplegar.sh --verificar  # solo verifica lo que ya está desplegado
#
# OJO con env-vars.yaml: `gcloud run deploy --env-vars-file` REEMPLAZA todas
# las variables del servicio por las del archivo. El env-vars.yaml de este
# repo tiene 2 claves, y el servicio en Cloud Run tiene muchas más
# (N8N_NOTIFICAR_URL, API_TOKEN, llaves de Wompi...). Usarlo aquí borraría el
# resto. Por eso este script NO lo pasa: un deploy sin `--env-vars-file`
# conserva las variables que el servicio ya tiene. Para cambiar una puntual,
# usa `--update-env-vars CLAVE=valor` (ver el final del archivo).

set -euo pipefail

# --- completa esto ----------------------------------------------------------
PROYECTO="${PROYECTO:-}"                 # ej. dispartes-bot
SERVICIO="${SERVICIO:-chatbot-odoo-v5}"
REGION="${REGION:-us-central1}"
CUENTA_SERVICIO="${CUENTA_SERVICIO:-}"   # la que ya tiene acceso al Sheet
# ----------------------------------------------------------------------------

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGEN="gcr.io/${PROYECTO}/${SERVICIO}"

rojo()  { printf '\033[31m%s\033[0m\n' "$*"; }
verde() { printf '\033[32m%s\033[0m\n' "$*"; }
info()  { printf '\033[1m%s\033[0m\n' "$*"; }

if [[ -z "$PROYECTO" ]]; then
  rojo "Falta PROYECTO. Edita el script o expórtalo: PROYECTO=mi-proyecto ./desplegar.sh"
  exit 1
fi

gcloud config set project "$PROYECTO" >/dev/null

# --- 1. build + deploy ------------------------------------------------------

if [[ "${1:-}" != "--verificar" ]]; then
  info "==> Comprobando que la suite está en verde antes de publicar"
  ( cd "$RAIZ" && .venv/bin/python -m pytest -q ) || {
    rojo "Las pruebas fallan. No se despliega."
    exit 1
  }

  info "==> Build de la imagen desde ${RAIZ}/api"
  gcloud builds submit --tag "$IMAGEN" \
    --ignore-file="${RAIZ}/api/.gcloudignore" "${RAIZ}/api"

  info "==> Deploy a Cloud Run"
  # --max-instances 1 es obligatorio mientras el almacén sea Google Sheets:
  # cada escritor reescribe la pestaña entera y el candado vive dentro del
  # proceso. Con dos instancias se pierden pedidos (ver DESPLIEGUE.md).
  ARGS=(
    run deploy "$SERVICIO"
    --image "$IMAGEN"
    --platform managed
    --region "$REGION"
    --allow-unauthenticated
    --memory 512Mi
    --timeout 3600
    --max-instances 1
  )
  [[ -n "$CUENTA_SERVICIO" ]] && ARGS+=(--service-account "$CUENTA_SERVICIO")
  gcloud "${ARGS[@]}"
fi

# --- 2. verificación --------------------------------------------------------

URL="$(gcloud run services describe "$SERVICIO" --region "$REGION" \
        --format='value(status.url)')"
info "==> Servicio en $URL"

info "==> /health"
curl -fsS "${URL}/health" && echo

info "==> Revisión activa"
gcloud run services describe "$SERVICIO" --region "$REGION" \
  --format='value(status.latestReadyRevisionName)'

# N8N_NOTIFICAR_URL tiene que terminar en un flujo capaz de mandar
# `archivo_b64` como documento; si no, los textos salen y los PDFs no, y el
# cliente recibe "ya le envié el comprobante" sin que le llegue nada.
#
# Hay DOS entradas válidas, y conviene no confundirlas:
#   - enviar-mensaje-v5 -> flujo "02 — Enviar mensaje", el switch
#     Telegram/WhatsApp que de verdad entrega el documento.
#   - notificar-v5      -> flujo "04 — Notificador proactivo", que reempaqueta
#     el mensaje tal cual (archivo_b64 incluido) y se lo pasa al 02. Es un
#     proxy delante del 02, así que también sirve.
info "==> N8N_NOTIFICAR_URL"
NOTIFICAR="$(gcloud run services describe "$SERVICIO" --region "$REGION" \
  --format='value(spec.template.spec.containers[0].env)' \
  | tr ';,' '\n\n' | grep -i 'N8N_NOTIFICAR_URL' || true)"

if [[ -z "$NOTIFICAR" ]]; then
  rojo "N8N_NOTIFICAR_URL NO está configurada: los comprobantes y links de pago no van a salir."
elif [[ "$NOTIFICAR" == *"enviar-mensaje-v5"* ]]; then
  verde "OK — entra directo al flujo 02: $NOTIFICAR"
elif [[ "$NOTIFICAR" == *"notificar-v5"* ]]; then
  verde "OK — entra por el flujo 04, que reenvía al 02: $NOTIFICAR"
  echo "     (si los PDFs no llegan, revisa en n8n que el nodo 'Llamar flujo 02'"
  echo "      del flujo 04 apunte al MISMO tenant de n8n que este webhook)"
else
  rojo "URL desconocida: $NOTIFICAR"
  rojo "Debe terminar en /webhook/enviar-mensaje-v5 (flujo 02) o /webhook/notificar-v5 (flujo 04)."
fi

info "==> Listo. Prueba el cierre de pedido de punta a punta desde el chat real:"
cat <<'PRUEBA'
  1. "quiero 10 mofles"        -> el bot arma el carrito
  2. deja que llegue el resumen -> debe traer "Entrega a: <dirección de la ficha>"
                                   y terminar en "¿Se lo dejo listo?"
  3. responde "listo"           -> tiene que llegar el comprobante en PDF
  4. responde "listo" otra vez  -> NO puede crear un segundo pedido
PRUEBA
