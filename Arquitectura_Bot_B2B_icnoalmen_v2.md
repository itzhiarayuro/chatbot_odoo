

nn ARQUITECTURA CHATBOT B2B
## MAYORISTA
icnoalmen / Dispartes SAS
Versión: v2.0 (Cotización/Pedido Separados + Recupero + Trazabilidad)
Canales: Microsoft Teams + Web Chat (Entra ID)
Público FASE 1: Mayoristas Dispartes + Redpartes
Stack:  Copilot  Studio  +  Azure  Bot  Service  +  Power  Automate  +  Odoo  ERP  +  Dataverse  +  Azure  OpenAI/Claude  +
Teams + Outlook + SharePoint + Azure Key Vault
## Fecha: 23/04/2026
## Clasificación: Documentación Técnica Confidencial
## PARÁMETROVALOR
Clientes objetivoMayoristas de autopartes (Dispartes, Redpartes)
Canales primariosTeams corporativo + Web Chat
AutenticaciónMicrosoft Entra ID
ERP backendOdoo (XML-RPC)
PersistenciaDataverse + Odoo
IAAzure OpenAI / Claude Sonnet
NotificacionesTeams (logística) + Outlook (cliente)

n TABLA DE CONTENIDOS
- Lógica de Negocio Consolidada (R1–R14)
- Stack Técnico y Arquitectura
- Modelo de Datos
- Tópicos Copilot Studio (15 tópicos)
- Flows Power Automate (17 flows)
- Integración Odoo XML-RPC
- IA de Recomendaciones
- Identificación Persistente del Mayorista
- Cotización vs Pedido (Separación Formal)
- Trazabilidad Post-Venta
- Requisitos en Odoo (Prerequisitos)
- Seguridad y Cumplimiento
- Plan de Implementación (5 semanas)
- Diagrama de Secuencia – Día Típico
## 15. Resumen Ejecutivo

## 1. LÓGICA DE NEGOCIO CONSOLIDADA (R1–R14)
#RequerimientoFuente
R1Canal exclusivo mayoristas (Dispartes + Redpartes)Cliente + Gerente
R2Consulta stock tiempo real (disponibilidad, bodega, unidades)Ambos
R3Sesión multi-turno persistente intra-díaCliente
R4Carrito persistente acumulativoCliente
R5Checkout diferido (cierre a fin de día o bajo demanda)Cliente
R6Notificación automática a logística con destino + contenidoCliente
R7Consentimiento explícito de tratamiento de datosCliente
R8Re-identificación automática + recuperación de carritoCliente
R9IA de recomendaciones (recompra, cross-sell, upsell)Cliente
R10Ciclo end-to-end automatizado sin intervención humanaCliente
R11Separar COTIZAR (draft + PDF) de VENDER (confirmado)Gerente
R12Recuperar cotizaciones previas y VENCIDAS (recálculo auto)Gerente
R13Trazabilidad post-venta (stock.picking, guía, estado)Gerente
R14Tres verbos: consultar / cotizar / vender + rastrear + retomarGerente

## 2. STACK TÉCNICO Y ARQUITECTURA
Componentes principales:
- Copilot Studio: Agente conversacional con 15 tópicos, entidades, autenticación Entra ID y nodos HTTP.
- Azure Bot Service: Infraestructura de canales (Teams, Web Chat, Direct Line API).
- Power Automate: Orquestación central de todas las llamadas a Odoo, IA, notificaciones y persistencia Dataverse.
- Dataverse: Tablas para carrito persistente, sesiones, consentimientos, recomendaciones.
- Odoo ERP (v17+): XML-RPC endpoint para product, stock, sale.order, stock.picking.
- Azure OpenAI / Claude: Motor de recomendaciones con análisis de historial de compras.
- Microsoft Teams: Canal de logística con Adaptive Cards.
- Outlook: Confirmaciones y documentos al cliente.
- SharePoint: Almacenamiento de PDFs (cotizaciones, pedidos, políticas).
- Azure Key Vault: Secrets seguros (API key Odoo, tokens).
## Flujo Arquitectónico:
[Cliente Teams/Web] → [Copilot Studio (tópicos)] → [Power Automate (flows)] → [Odoo XML-RPC] +
[Dataverse] + [IA Claude/OpenAI] + [Teams/Outlook]

## 3. MODELO DE DATOS
En Odoo (fuente de verdad):
ModeloUso
res.partnerCliente mayorista (is_wholesale=True, company_id)
product.productCatálogo de autopartes
stock.quantStock disponible por bodega/almacén
product.pricelistPrecios mayorista por marca
sale.orderCotización (draft) O pedido (sale) — mismo modelo, distinto estado
sale.order.lineLíneas del pedido
stock.pickingEnvío físico (trazabilidad post-venta)
ir.actions.reportPlantillas QWeb PDF (cotización, pedido)
mail.messageChatter para auditoría
En Dataverse (estado conversacional):
TablaCampos ClavePropósito
icn_CartPartnerId, SessionDate, Status, OdooQuotationId, OdooOrderIdCarrito persistente intra-día
icn_CartLineCartId, ProductOdooId, Qty, UnitPrice, SourceDetalle líneas del carrito
icn_SessionUserId, PartnerId, ConversationId, LastSeenMapeo identidad ↔ mayorista
icn_ConsentLogPartnerId, PolicyVersion, AcceptedAt, ConsentHashRegistro legal (inmutable)
icn_RecommendationPartnerId, Type, GeneratedAt, AcceptedAudit de sugerencias IA

## 4. TÓPICOS COPILOT STUDIO (15 TÓPICOS)
#TópicoPropósitoNuevo
1tp_Greeting_ConsentSaludo + política de datos
2tp_IdentifyPartnerMatch User.Id Entra ↔ res.partner mayorista
3tp_ResumeOrOpenCartRecupera carrito abierto del día o crea uno
4tp_ResumeQuotationLista cotizaciones previas (incluso vencidas)n
5tp_MainMenuRouter con verbos: consultar/cotizar/vender/rastrear/retomar
6tp_CheckAvailabilityConsulta stock y precio (sin agregar)
7tp_AddToCartAgrega producto al carrito
8tp_ShowCartMuestra carrito actual
9tp_AIRecommendationsCross-sell / upsell / recompra
10tp_AIEquivalentsSugiere productos similares
11tp_ClearCartVacía carrito
12tp_CotizarGenera sale.order draft + PDF formaln
13tp_Checkout_VenderConfirma → sale.order sale + notif logística
14tp_TrackOrderConsulta estado envío (stock.picking)n
15tp_Fallback_HandoffEscala a humano

## 5. FLOWS POWER AUTOMATE (17 FLOWS)
#FlowDescripciónNuevo
1PA_CheckConsentVerifica consentimiento registrado
2PA_LogConsentRegistra aceptación con hash SHA-256
3PA_IdentifyPartnerMapea Entra ID a res.partner mayorista3 Ajuste
4PA_GetOpenCartRecupera carrito abierto del día
5PA_SearchProductXML-RPC search_read product + stock + precio
6PA_AddToCartUpsert Dataverse icn_Cart + icn_CartLine
7PA_GetCartSummaryDevuelve carrito formateado
8PA_GenerateRecommendationsHistorial Odoo + prompt IA + validación stock
9PA_ListQuotationsLista sale.order draft/sent últimos 90dn
10PA_ResumeQuotationCarga cotización; si vencida → recalcula preciosn
11PA_CreateQuotationsale.order draft + PDF QWeb + SharePointn
12PA_ConfirmOrderaction_confirm + PDF pedido + notificaciones3 Ajuste
13PA_NotifyLogisticsTeams Adaptive Card a logística
14PA_SendEmailConfirmationOutlook + PDF adjunto3 Ajuste
15PA_ListRecentOrderssale.order state=sale últimos 30 díasn
16PA_TrackShipmentstock.picking + carrier + número guían
17PA_CloseCartMarca cart.Status=closed

## 6. INTEGRACIÓN ODOO (XML-RPC)
## Endpoints:
- /xmlrpc/2/common → authenticate
- /xmlrpc/2/object → execute_kw para modelos
Métodos clave utilizados:
- authenticate(db, user, apikey, {}) → uid
- product.product.search_read → catálogo + precios
- stock.quant.search_read → disponibilidad por bodega
- sale.order.create → cotización (draft) o pedido (sale)
- sale.order.action_confirm → pasar de cotización a pedido
- ir.actions.report._render_qweb_pdf → generar PDFs n
- stock.picking.search_read → trazabilidad envío n
## Autenticación:
API key dedicada (NO password) guardada en Azure Key Vault con rotación trimestral. Todas las llamadas por HTTPS
obligatorio.

## 7. IA DE RECOMENDACIONES
Motor: Azure OpenAI (GPT-4o) o Anthropic Claude Sonnet 4.6/4.7
## Input:
- Últimas 20 sale.order del partner (historial de compras)
- Carrito actual (líneas acumuladas)
- Catálogo de complementos disponibles en stock
Tipos de sugerencias:
- Recompra: Si compra cada X días y ya pasó ese ciclo
- Cross-sell: Productos complementarios (ej: balatas + líquido frenos)
- Upsell: Versión premium o mejor de lo que ya lleva
## Output:
JSON con máximo 3 sugerencias, cada una con:
- type (recompra | cross_sell | upsell)
- productCode, productName, price
- message (conversacional, máx 140 caracteres)
- reason (justificación interna)
## Guardrails (restricciones):
3 NO inventar productos que no estén en catálogo
3 Validar stock antes de mostrar
3 Log de cada recomendación en icn_Recommendation para métricas
3 Sonido humano, no marketing

## 8. IDENTIFICACIÓN PERSISTENTE DEL MAYORISTA
Capa 1 — Microsoft Entra ID (Recomendada):
Si el mayorista accede desde Teams corporativo o portal con SSO, Copilot Studio expone automáticamente User.Id y
User.DisplayName desde claim 'sub' del proveedor de identidad. Se mapea a res.partner mediante icn_Session.
Capa 2 — Teléfono (Fallback futuro WhatsApp):
Para canales WhatsApp Business (futura FASE 2), el número E.164 es el identificador primario. Se hace match contra
res.partner.phone.
Capa 3 — Código Mayorista + PIN (Web anónimo):
Para mayoristas en web sin login corporativo. Se les pide Código (ej: MAY-0042) + PIN en primeros contactos, luego
se guarda sesión anónima.
Tabla puente: icn_Session (UserId ↔ PartnerId)
Filtros obligatorios en todas las capas:
3 is_wholesale = True
3 company_id IN (Dispartes, Redpartes)
Desconocido: Si no hay match → handoff automático a humano (flag 'unknown_wholesale')

## 9. COTIZACIÓN VS PEDIDO (SEPARACIÓN FORMAL)
AspectoCOTIZACIÓNPEDIDO
Estado Odoodraft o sentsale
Modelosale.order (mismo modelo)sale.order (mismo modelo)
PDFCotización Formal (plantilla QWeb)Pedido Formal (plantilla QWeb)
ArchivoSharePoint /Cotizaciones/SharePoint /Pedidos/
Validityvalidity_date (ej 15 días)Sin vigencia, es orden final
stock.pickingNO se creaAutomáticamente creado
LogísticaNO notificadaNotificada vía Teams
## Dataverse Statusquotedclosed
ReversibleSí (puede recuperarse vencida)No (es histórico)
Flujo de cotización vencida:
- Cliente recupera cotización vencida (>15 días)
- Bot recalcula precios actuales vía product.pricelist
- Bot valida stock actual (stock.quant)
- Muestra diff: "Precio antiguo $X → nuevo $Y. Stock: Igual/Cambió"
- Si cliente acepta → regenera cotización con datos nuevos (nueva sale.order draft)
- Nueva cotización con validez fresh

## 10. TRAZABILIDAD POST-VENTA
Al confirmar sale.order → Odoo crea automáticamente stock.picking
El bot consulta este picking vía XML-RPC y devuelve al cliente:
Información disponible:
- Estado humano: "En preparación" / "Stock reservado" / "Despachado" / "Entregado"
- Bodega origen + dirección destino
- Empresa transportista (delivery.carrier)
- Número de guía de seguimiento (carrier_tracking_ref)
- Fecha programada de entrega
- Fecha real de entrega (si ya fue despachado)
- Últimos mensajes del chatter del picking
## Prerequisito Odoo:
3 delivery.carrier configurado con proveedores de transporte
3 Integración con APIs de transportista (opcional, para actualizaciones en tiempo real)
Tópico: tp_TrackOrder (permite al cliente rastrear pedidos recientes en cualquier momento)

## 11. REQUISITOS EN ODOO (PREREQUISITOS — NO BOT)
Antes de salir a producción, el equipo Odoo debe entregar:
- Usuario API dedicado
- API key segura (NO password)
- Permisos mínimos: read catálogo + stock, CRUD sale.order, read stock.picking
- Campo is_wholesale en res.partner
- Booleano para identificar mayoristas
- O usar categoría de partner "Mayorista"
- Pricelists configuradas
- Pricelist específica para Dispartes
- Pricelist específica para Redpartes
- Con descuentos mayoristas aplicados
- Plantillas QWeb (CRÍTICAS)
- Cotización Formal: con logo, validez, términos, datos bancarios
- Pedido Formal confirmado: idem
- Sin estas, no hay PDFs y el bot no puede generar documentos
## 5. Transportistas (delivery.carrier)
- Configurados para que stock.picking tenga datos de guía
- Integración opcional con APIs de tracking (FedEx, DHL, etc.)
- Multi-company (si aplica)
- Dispartes y Redpartes pueden ser companies distintas en Odoo
- Asegurar separación correcta de datos

## 12. SEGURIDAD Y CUMPLIMIENTO
AspectoImplementación
ConsentimientoRegistro inmutable en icn_ConsentLog con hash SHA-256 del PDF aceptado
SecretsAzure Key Vault con rotación trimestral (API key Odoo, tokens)
ComunicaciónHTTPS obligatorio a Odoo + certificados válidos
PermisosUsuario Odoo con acceso mínimo (no contable, no RR.HH.)
DLP Power PlatformConector Odoo en grupo "Business" (separado de "No business")
Rate LimitingMax 10 req/seg por partner para evitar abuso
Audit TrailChatter Odoo + icn_Session + SharePoint versioning
Retention (Dataverse)30 días carritos cerrados · 1 año consentimientos
Retention (SharePoint)7 años PDFs (requerimiento fiscal típico)
Encriptación en reposoDataverse nativa + SharePoint nativa
MonitoringApplication Insights + Power Platform Analytics

## 13. PLAN DE IMPLEMENTACIÓN (5 SEMANAS)
SemanaEntregables
1Setup Power Platform + Dataverse schema · API key Odoo · Test XML-RPC manual · Greeting + CheckAvailability funcionales
2Carrito persistente (Add/Show/Clear) · PA_AddToCart operacional
3n tp_Cotizar + PA_CreateQuotation + plantilla QWeb en Odoo · tp_Checkout_Vender + PA_ConfirmOrder · Notificación Teams · IA recomendaciones
4n tp_ResumeQuotation + PA_ListQuotations + PA_ResumeQuotation (incluye recálculo vencidas) · Consentimiento + audit logs
5n tp_TrackOrder + PA_TrackShipment · Testing con 3 mayoristas piloto · Monitoreo Application Insights · Handover a operación

## 14. DIAGRAMA DE SECUENCIA — DÍA TÍPICO CON LOS 3 VERBOS
HoraActorAcciónEstado
09:00Mayorista"Hola, consultar balatas Nissan Versa delanteras"—
09:00BotIdentifica partner · crea carrito abierto—
09:00BotCheckAvailability: "45 uds a $320 en bodega B"—
09:05Mayorista"Agrega 6 balatas y DOT4 x12"—
09:05BotAddToCart × 2 · IA sugiere combocart.status=open
[Cliente cierra chat]
11:30Mayorista"Necesito amortiguadores Jetta traseros"—
11:30BotUser.Id conocido · recupera carrito—
11:30BotAddToCart amortiguadores × 4cart.status=open
15:00Mayorista"Cotizá lo que tengo"—
15:00BotCreateQuotation: sale.order draft + PDF QWebsale.order=draft
15:00Bot"n Cotización S00892 · PDF · válida 15d"cart.status=quoted
17:45Mayorista"Confirma el pedido S00892"—
17:45BotConfirmOrder: action_confirmsale.order=sale
17:45OdooAuto-crea stock.pickingpicking=confirmed
17:45BotNotif Teams Logística + email con PDF pedidocart.status=closed
[Día siguiente]
10:00Mayorista"Rastrear S00892"—
10:00BotTrackShipment: stock.picking state=assigned—
10:00Bot"n Stock reservado · guía ABC-123 · llega mañana"—

## 15. RESUMEN EJECUTIVO
## Objetivo:
Automatizar 100% del ciclo de venta B2B mayorista (consulta → cotización → pedido → despacho) para los clientes
mayoristas de las marcas Dispartes y Redpartes de la empresa icnoalmen/Dispartes SAS.
Alcance FASE 1:
- Canales: Microsoft Teams (corporativo con Entra ID) + Web Chat (portal B2B)
- Público: Mayoristas de autopartes (Dispartes + Redpartes)
- Funcionalidades: consulta + carrito persistente + cotización + pedido + trazabilidad + IA
Impacto esperado:
3 Reducción del 80% en tiempo de procesamiento de pedidos
3 Disponibilidad 24/7 (no depende de horario comercial)
3 Mejora en la experiencia del cliente mayorista
3 Datos en tiempo real desde Odoo (stock, precios, historial)
3 Historial auditable completo (consentimiento, transacciones, recomendaciones)
Cambios respecto a v1:
3 Separación formal cotización (draft + PDF) vs pedido (sale + picking)
3 Recuperación de cotizaciones vencidas con recálculo automático de precios
3 Trazabilidad post-venta vía stock.picking
3 3 tópicos nuevos (tp_ResumeQuotation, tp_Cotizar, tp_TrackOrder)
3    5    flows    nuevos    (PA_ListQuotations,    PA_ResumeQuotation,    PA_CreateQuotation,    PA_ListRecentOrders,
PA_TrackShipment)
Duración: 5 semanas (incluyendo testing piloto)
Prerequisitos de Odoo:
- Usuario API + pricelist mayorista
- Plantillas QWeb cotización + pedido formal
- Transportistas configurados
- Multi-company bien separado
Stack confirmado:
Copilot Studio + Azure Bot Service + Power Automate + Dataverse + Odoo v17+ (XML-RPC) + Azure OpenAI/Claude +
Teams + Outlook + SharePoint + Key Vault

## APÉNDICE A — REFERENCIA RÁPIDA DE PROMPTS IA
Sistema (el bot debe usar este prompt base):
"Eres el asistente comercial de icnoalmen, distribuidor mayorista de autopartes. Tu tarea: generar 1 a 3
recomendaciones personalizadas y creíbles para un cliente mayorista basándote EXCLUSIVAMENTE en los datos
proporcionados.
## REGLAS ESTRICTAS:
- NO inventes productos fuera del catálogo.
- Prioriza: RECOMPRA (ciclo) → CROSS-SELL (técnico) → UPSELL (premium).
- Mensaje sonido humano, no marketing.
- Usa datos reales ('hace 3 meses compraste...').
- SOLO responde en JSON válido, sin preamble.
## FORMATO OUTPUT:
## {
## "items": [
## {
## "type": "recompra|cross_sell|upsell",
"productCode": "...",
"productName": "...",
"message": "frase ≤140 caracteres",
"reason": "justificación interna"
## }
## ]
## }"
Ejemplo de input real:
Cliente "Refacciones El Tornillo" acaba de agregar 4 balatas delanteras (BAL-NV-01). En los últimos 5
meses, compró EXACTAMENTE el mismo producto 2 veces (05-mayo y 10-agosto), cada vez comprándolo junto con
DOT4-1L (líquido frenos). Esta vez NO agregó líquido. Tenemos 80 unidades en stock a $95.
Output esperado:
## {
## "items": [{
## "type": "cross_sell",
"productCode": "DOT4-1L",
"productName": "Líquido frenos DOT 4 1L",
"message": "Cada vez que compras balatas llevas DOT4. ¿Te mando 10L como siempre?",
"reason": "Combo detectado en 2/2 compras históricas de balatas"
## }]
## }

## APÉNDICE B — CHECKLIST PRE-PRODUCCIÓN
n Infraestructura Azure:
n Power Platform environment creado
n Dataverse provisioned + tablas icn_* creadas
n Copilot Studio agent creado
n Azure Bot Service registrado
n Azure Key Vault con API key Odoo
n SharePoint site para PDFs
n Application Insights habilitado
n Configuración Odoo:
n Usuario API creado con API key
n Campo is_wholesale en res.partner
n Pricelist Dispartes + Redpartes configuradas
n Plantilla QWeb cotización formal
n Plantilla QWeb pedido formal
n Delivery carriers configurados
n Multi-company separado (si aplica)
n Test XML-RPC manual exitoso
n Power Automate:
n Todos los 17 flows creados
n HTTP calls a Odoo probadas
n Dataverse connectors funcionando
n Teams channel connector habilitado
n Outlook connector habilitado
n SharePoint connector habilitado
n Key Vault connectors seguros
n Error handling en todos los flows
n Copilot Studio:
n 15 tópicos creados y probados
n Entities ProductName y MenuActionEntity definidas
n Autenticación Entra ID configurada
n HTTP nodes probados
n Power Automate flow calls operacionales
n Message handling correcto
n Fallback paths implementados
n IA:
n Azure OpenAI ou Claude API conectado
n Prompt base probado
n JSON parsing correcto
n Token usage monitoreado
n Seguridad:
n Consentimiento + hash SHA-256 funcionando
n HTTPS validado a Odoo
n Permisos mínimos en usuario Odoo
n DLP policies aplicadas
n Rate limiting configurado
n Audit logging activado

n Testing:
n 3 mayoristas piloto en accept testing
n Workflows end-to-end probados
n Performance test (latencia < 3seg)
n Security test (OWASP top 10)
n Carga test (mínimo 100 req/min simultáneos)
n Documentación:
n Runbook de operación
n Guía de troubleshooting
n Documentación de flows
n Video tutorial para mayoristas

## INFORMACIÓN DE CONTACTO Y SOPORTE
Documentación  técnica:  Esta  arquitectura  v2  incorpora  separación  formal  cotización/pedido,  recuperación  de
cotizaciones vencidas con recálculo de precios automático, y trazabilidad post-venta vía stock.picking.
Contacto para dudas de implementación:
Este documento debe ser compartido con:
- Equipo de Power Platform (Azure, Copilot Studio, Power Automate)
- Equipo Odoo ERP (integración, reportes QWeb, pricelist)
- Equipo de Seguridad (Data Loss Prevention, Key Vault, auditoría)
## • Product Owner (mayoristas Dispartes + Redpartes)
Entregables esperados al cierre:
3 Bot funcional en Teams + Web Chat
3 3 mayoristas piloto activos
3 Documentación operativa
3 Métricas basales (latencia, adopción, precisión IA)
3 Roadmap FASE 2 (WhatsApp, facturación auto, integraciones adicionales)