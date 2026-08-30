"""Generador de PDF sin dependencias.

Escribe PDF 1.4 a mano (Helvetica + WinAnsiEncoding, A4). Ninguna librería
externa, ningún servicio, ninguna credencial: el mismo motor produce la
cotización, el comprobante de pedido y la factura, y solo cambia el
encabezado.

Si mañana el cliente conecta su propio servicio de facturación
(`FACTURACION=externo`), la factura la trae ese servicio y este módulo sigue
haciendo los otros dos documentos.
"""

from __future__ import annotations

from dataclasses import dataclass, field

ANCHO, ALTO = 595, 842  # A4 en puntos
MARGEN = 50
LINEAS_POR_PAGINA = 32


def _esc(texto: object) -> str:
    """A latin-1 (WinAnsi cubre el español) y escapando lo que rompe el PDF."""
    crudo = str(texto).encode("latin-1", "replace").decode("latin-1")
    return crudo.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


class _Lienzo:
    """Acumula operadores de dibujo de una página."""

    def __init__(self) -> None:
        self.ops: list[str] = []
        self.y = ALTO - 60

    def texto(self, x: float, tamano: int, fuente: str, contenido: object,
              y: float | None = None) -> None:
        alto = self.y if y is None else y
        self.ops.append(
            f"BT /{fuente} {tamano} Tf {x} {alto} Td ({_esc(contenido)}) Tj ET"
        )

    def regla(self, y: float | None = None) -> None:
        alto = self.y if y is None else y
        self.ops.append(f"0.6 w {MARGEN} {alto} m {ANCHO - MARGEN} {alto} l S")

    def bajar(self, cuanto: float) -> None:
        self.y -= cuanto

    def a_bytes(self) -> bytes:
        return "\n".join(self.ops).encode("latin-1", "replace")


class _Documento:
    """Ensambla objetos PDF y calcula la tabla xref."""

    def __init__(self) -> None:
        self._cuerpos: list[bytes] = []

    def agregar(self, cuerpo: bytes) -> int:
        self._cuerpos.append(cuerpo)
        return len(self._cuerpos)  # los objetos se numeran desde 1

    def serializar(self) -> bytes:
        partes: list[bytes] = [b"%PDF-1.4\n"]
        desplazamiento = len(partes[0])
        posiciones: list[int] = []

        for numero, cuerpo in enumerate(self._cuerpos, start=1):
            posiciones.append(desplazamiento)
            bloque = f"{numero} 0 obj\n".encode("latin-1") + cuerpo + b"\nendobj\n"
            partes.append(bloque)
            desplazamiento += len(bloque)

        inicio_xref = desplazamiento
        total = len(self._cuerpos) + 1
        xref = [f"xref\n0 {total}\n".encode("latin-1"), b"0000000000 65535 f \n"]
        for posicion in posiciones:
            xref.append(f"{posicion:010d} 00000 n \n".encode("latin-1"))
        partes.extend(xref)
        partes.append(
            f"trailer\n<< /Size {total} /Root 1 0 R >>\nstartxref\n{inicio_xref}\n%%EOF\n".encode(
                "latin-1"
            )
        )
        return b"".join(partes)


@dataclass
class LineaDocumento:
    referencia: str
    descripcion: str
    cantidad: int
    precio: float
    subtotal: float


@dataclass
class DatosDocumento:
    titulo: str
    numero: str
    fecha: str
    negocio: str
    negocio_nit: str = ""
    negocio_direccion: str = ""
    cliente: str = "Cliente"
    contacto: str = ""
    direccion_entrega: str = ""
    lineas: list[LineaDocumento] = field(default_factory=list)
    moneda: str = "$"
    iva_pct: float = 0.0
    notas: list[str] = field(default_factory=list)
    pie: str = ""


def _cabecera(lienzo: _Lienzo, datos: DatosDocumento) -> None:
    lienzo.texto(MARGEN, 20, "F2", f"{datos.titulo} {datos.numero}")
    lienzo.bajar(26)
    lienzo.texto(MARGEN, 10, "F2", datos.negocio)
    lienzo.bajar(13)
    if datos.negocio_nit:
        lienzo.texto(MARGEN, 9, "F1", f"NIT {datos.negocio_nit}")
        lienzo.bajar(12)
    if datos.negocio_direccion:
        lienzo.texto(MARGEN, 9, "F1", datos.negocio_direccion)
        lienzo.bajar(12)
    lienzo.bajar(6)
    lienzo.texto(MARGEN, 10, "F1", f"Fecha: {datos.fecha}")
    lienzo.bajar(13)
    lienzo.texto(MARGEN, 10, "F1", f"Cliente: {datos.cliente}")
    lienzo.bajar(13)
    if datos.contacto:
        lienzo.texto(MARGEN, 10, "F1", f"Contacto: {datos.contacto}")
        lienzo.bajar(13)
    if datos.direccion_entrega:
        lienzo.texto(MARGEN, 10, "F1", f"Entrega en: {datos.direccion_entrega}")
        lienzo.bajar(13)
    lienzo.bajar(8)


def _encabezado_tabla(lienzo: _Lienzo) -> None:
    lienzo.regla()
    lienzo.bajar(15)
    lienzo.texto(MARGEN, 9, "F2", "Ref")
    lienzo.texto(140, 9, "F2", "Producto", y=lienzo.y)
    lienzo.texto(370, 9, "F2", "Cant", y=lienzo.y)
    lienzo.texto(420, 9, "F2", "P. Unit", y=lienzo.y)
    lienzo.texto(495, 9, "F2", "Subtotal", y=lienzo.y)
    lienzo.bajar(6)
    lienzo.regla()
    lienzo.bajar(16)


def generar(datos: DatosDocumento) -> bytes:
    """Devuelve el PDF completo en bytes."""
    paginas: list[_Lienzo] = []
    lienzo = _Lienzo()
    _cabecera(lienzo, datos)
    _encabezado_tabla(lienzo)

    en_pagina = 0
    for linea in datos.lineas:
        if en_pagina >= LINEAS_POR_PAGINA or lienzo.y < 140:
            paginas.append(lienzo)
            lienzo = _Lienzo()
            _encabezado_tabla(lienzo)
            en_pagina = 0
        lienzo.texto(MARGEN, 9, "F1", linea.referencia)
        lienzo.texto(140, 9, "F1", str(linea.descripcion)[:34], y=lienzo.y)
        lienzo.texto(370, 9, "F1", linea.cantidad, y=lienzo.y)
        lienzo.texto(420, 9, "F1", f"{datos.moneda}{linea.precio:,.0f}", y=lienzo.y)
        lienzo.texto(495, 9, "F1", f"{datos.moneda}{linea.subtotal:,.0f}", y=lienzo.y)
        lienzo.bajar(15)
        en_pagina += 1

    subtotal = round(sum(l.subtotal for l in datos.lineas), 2)
    lienzo.bajar(4)
    lienzo.regla()
    lienzo.bajar(18)

    if datos.iva_pct:
        iva = round(subtotal * datos.iva_pct / 100, 2)
        lienzo.texto(370, 10, "F1", f"Subtotal: {datos.moneda}{subtotal:,.0f}")
        lienzo.bajar(14)
        lienzo.texto(370, 10, "F1", f"IVA {datos.iva_pct:g}%: {datos.moneda}{iva:,.0f}")
        lienzo.bajar(16)
        total = round(subtotal + iva, 2)
    else:
        total = subtotal

    lienzo.texto(370, 13, "F2", f"TOTAL: {datos.moneda}{total:,.0f}")
    lienzo.bajar(26)

    for nota in datos.notas:
        lienzo.texto(MARGEN, 9, "F1", nota)
        lienzo.bajar(12)

    if datos.pie:
        lienzo.bajar(6)
        lienzo.texto(MARGEN, 8, "F1", datos.pie)

    paginas.append(lienzo)

    # --- ensamblado ---------------------------------------------------------
    doc = _Documento()
    doc.agregar(b"")  # 1: catálogo, se rellena al final
    doc.agregar(b"")  # 2: árbol de páginas
    fuente_normal = doc.agregar(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    fuente_negrita = doc.agregar(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )

    numeros_pagina: list[int] = []
    for pagina in paginas:
        flujo = pagina.a_bytes()
        num_contenido = doc.agregar(
            f"<< /Length {len(flujo)} >>\nstream\n".encode("latin-1")
            + flujo
            + b"\nendstream"
        )
        num_pagina = doc.agregar(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {ANCHO} {ALTO}] "
                f"/Resources << /Font << /F1 {fuente_normal} 0 R /F2 {fuente_negrita} 0 R >> >> "
                f"/Contents {num_contenido} 0 R >>"
            ).encode("latin-1")
        )
        numeros_pagina.append(num_pagina)

    hijos = " ".join(f"{n} 0 R" for n in numeros_pagina)
    doc._cuerpos[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    doc._cuerpos[1] = (
        f"<< /Type /Pages /Kids [{hijos}] /Count {len(numeros_pagina)} >>".encode("latin-1")
    )
    return doc.serializar()
