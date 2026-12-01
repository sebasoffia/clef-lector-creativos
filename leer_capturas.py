#!/usr/bin/env python3
"""Lee capturas de un aviso o una landing con Clef y las guarda en un CSV.

Ejemplo didáctico para el artículo de cómo armamos el estudio de Black Friday.
No es el pipeline del estudio: las preguntas son un recorte de tres, pensadas
para que veas el formato, no las preguntas fijas que usamos a escala.

Clef es el modelo de decisión de Cloudflare (@cf/cloudflare/clef), que corre
en Workers AI. Recibe un estado, hasta cuatro imágenes embebidas y hasta 64
preguntas tipadas (noul, choice o score), y devuelve una probabilidad por
cada opción. No escribe texto libre.

Formato de la API, verificado el 1 de diciembre de 2026 en:
  https://developers.cloudflare.com/workers-ai/models/clef/
  https://developers.cloudflare.com/workers-ai/models/clef/schema-input.json
  https://developers.cloudflare.com/workers-ai/models/clef/schema-output.json
  https://developers.cloudflare.com/workers-ai/get-started/rest-api/
  https://blog.cloudflare.com/clef-decision-models/

Clef no acepta URLs remotas de imágenes. Si pasas una URL http(s), este
script la descarga y la embebe en base64; eso lo hace el script, no Clef.
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

# Documentado en la ficha del modelo: Model ID @cf/cloudflare/clef
# El cuerpo, además, pide "model": "clef" (o "clef-flash").
MODEL_ID = "@cf/cloudflare/clef"
MODEL_SELECTOR = "clef"
API_URL = (
    "https://api.cloudflare.com/client/v4/accounts/{account_id}"
    "/ai/run/@cf/cloudflare/clef"
)

# Tipos que acepta el campo images, según schema-input.json.
CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

# Límite documentado: 4 MiB por imagen embebida (antes de base64).
MAX_BYTES = 4 * 1024 * 1024

# Tres preguntas de ejemplo. No son las del estudio.
# noul = sí/no, devuelve la probabilidad de que la respuesta sea sí.
# choice = una opción de una lista cerrada, con probabilidad por opción
# y un valor de confidence (eso lo documenta Cloudflare: sale de la forma
# de la distribución, no es una verificación independiente).
PREGUNTAS = {
    "descuento_arriba": {
        "type": "noul",
        "instructions": (
            "¿Se ve un descuento (porcentaje u oferta) en la parte de arriba "
            "de la imagen, sin necesidad de bajar?"
        ),
        "criteria": {
            "true": "Hay un descuento visible en la parte superior (el hero).",
            "false": "No se ve un descuento en la parte de arriba.",
        },
    },
    "cuenta_regresiva": {
        "type": "noul",
        "instructions": "¿Hay una cuenta regresiva visible en la imagen?",
        "criteria": {
            "true": "Se ve un contador o un reloj de cuenta regresiva.",
            "false": "No hay cuenta regresiva visible.",
        },
    },
    "destino_boton": {
        "type": "choice",
        "instructions": (
            "Si hay un botón o un llamado a la acción visible, ¿a dónde "
            "parece llevar el clic?"
        ),
        "criteria": {
            "producto": "A la ficha de un producto.",
            "campana": "A una página de campaña (por ejemplo Black Friday).",
            "categoria": "A una categoría o a un listado de productos.",
            "no_se_ve": "No se ve a dónde lleva el clic.",
        },
    },
}

STATE = (
    "Evalúa la imagen adjunta. Es la captura de un aviso o del hero de una "
    "landing, tal como se ve sin bajar. Responde solo con lo que se ve."
)

# Convención nuestra, no de Cloudflare: Clef no corta el noul en sí/no,
# devuelve la probabilidad de que la respuesta sea sí (0 a 1). Nosotros
# anotamos "si" si esa probabilidad es >= 0.5, y "no" si es menor.
NOUL_UMBRAL = 0.5

HERE = Path(__file__).resolve().parent
FIXTURE_RESPUESTA = HERE / "fixtures" / "respuesta-ejemplo.json"


def content_type_de(ruta: Path) -> str:
    ext = ruta.suffix.lower()
    if ext not in CONTENT_TYPES:
        raise SystemExit(
            f"Clef solo acepta PNG, JPEG o WebP. No puedo usar {ruta.name}."
        )
    return CONTENT_TYPES[ext]


def leer_bytes(origen: str) -> tuple[bytes, str, str]:
    """Devuelve (bytes, content_type, etiqueta) desde un archivo o una URL."""
    if origen.startswith("http://") or origen.startswith("https://"):
        # Clef no acepta URLs remotas. Las bajamos nosotros y las embebe.
        req = urllib.request.Request(
            origen,
            headers={"User-Agent": "ejemplo-clef-cacerola/1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
                ctype = (resp.headers.get_content_type() or "").lower()
        except urllib.error.URLError as exc:
            raise SystemExit(f"No pude descargar {origen}: {exc}") from exc
        if ctype not in {"image/png", "image/jpeg", "image/webp"}:
            # Si el servidor no manda bien el tipo, lo adivinamos por la URL.
            from urllib.parse import urlparse

            ext = Path(urlparse(origen).path).suffix.lower()
            if ext in CONTENT_TYPES:
                ctype = CONTENT_TYPES[ext]
            else:
                raise SystemExit(
                    f"La URL no devolvió PNG, JPEG ni WebP (content-type: {ctype})."
                )
        if len(data) > MAX_BYTES:
            raise SystemExit(f"La imagen de {origen} pesa más de 4 MiB, el tope de Clef.")
        return data, ctype, origen

    ruta = Path(origen)
    if not ruta.is_file():
        raise SystemExit(f"No encuentro el archivo: {origen}")
    data = ruta.read_bytes()
    if len(data) > MAX_BYTES:
        raise SystemExit(f"{ruta.name} pesa más de 4 MiB, el tope de Clef.")
    return data, content_type_de(ruta), str(ruta)


def imagen_embebida(data: bytes, content_type: str) -> dict:
    # Formato documentado en schema-input.json: objeto con content_type y base64.
    # La alternativa es un data URL (data:image/png;base64,...). Usamos el objeto.
    return {
        "content_type": content_type,
        "base64": base64.b64encode(data).decode("ascii"),
    }


def credenciales() -> tuple[str, str]:
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    # La guía REST de Workers AI habla de un API token.
    # El ejemplo en Python de la ficha de Clef usa CLOUDFLARE_AUTH_TOKEN.
    # Aceptamos los dos nombres, con preferencia por CLOUDFLARE_API_TOKEN.
    token = (
        os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
        or os.environ.get("CLOUDFLARE_AUTH_TOKEN", "").strip()
    )
    if not account or not token:
        raise SystemExit(
            "Faltan las variables de entorno CLOUDFLARE_ACCOUNT_ID y "
            "CLOUDFLARE_API_TOKEN (o CLOUDFLARE_AUTH_TOKEN, el nombre que "
            "usa el ejemplo oficial de la ficha de Clef).\n"
            "Créalas en el dashboard de Cloudflare, en Workers AI > Use REST API, "
            "con permiso de Workers AI. No las pongas en el código."
        )
    return account, token


def llamar_clef(imagen: dict, account_id: str, token: str) -> dict:
    cuerpo = {
        "model": MODEL_SELECTOR,
        "state": STATE,
        "images": [imagen],
        "questions": PREGUNTAS,
    }
    url = API_URL.format(account_id=account_id)
    data = json.dumps(cuerpo).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"Clef respondió {exc.code}. {detalle[:500]}") from exc

    # La guía REST de Workers AI envuelve la salida del modelo así:
    # { "result": {...}, "success": true, "errors": [], "messages": [] }
    if isinstance(payload, dict) and "success" in payload:
        if not payload.get("success"):
            raise SystemExit(f"Workers AI devolvió error: {payload.get('errors')}")
        return payload.get("result") or {}
    # Por si en algún cliente la salida del modelo llega sin envoltura.
    return payload


def fila_desde_answers(etiqueta: str, answers: dict) -> dict:
    """Pasa la salida documentada de Clef a una fila de planilla.

    noul: answers[id].noul es la probabilidad de que la respuesta sea sí.
    choice: answers[id].choice es la opción de mayor probabilidad;
            answers[id].probabilities[opción] es esa probabilidad;
            answers[id].confidence viene en choice y en score.
    """
    fila = {"archivo": etiqueta}
    for qid, pregunta in PREGUNTAS.items():
        ans = answers.get(qid)
        if not isinstance(ans, dict):
            fila[qid] = ""
            fila[f"{qid}_prob"] = ""
            continue
        tipo = ans.get("type") or pregunta["type"]
        if tipo == "noul":
            if "noul" not in ans:
                raise SystemExit(f"La respuesta de {qid} no trae el campo noul.")
            p_si = float(ans["noul"])
            if p_si >= NOUL_UMBRAL:
                fila[qid] = "si"
                fila[f"{qid}_prob"] = f"{p_si:.4f}"
            else:
                fila[qid] = "no"
                fila[f"{qid}_prob"] = f"{(1.0 - p_si):.4f}"
            # Campo crudo de la API, para no perder el número original.
            fila[f"{qid}_noul"] = f"{p_si:.4f}"
        elif tipo == "choice":
            opcion = ans.get("choice", "")
            probs = ans.get("probabilities") or {}
            p = float(probs.get(opcion, 0.0)) if opcion else 0.0
            fila[qid] = opcion
            fila[f"{qid}_prob"] = f"{p:.4f}"
            if "confidence" in ans:
                fila[f"{qid}_confianza"] = f"{float(ans['confidence']):.4f}"
        else:
            # El ejemplo no usa score. Si aparece, lo dejamos anotado.
            fila[qid] = json.dumps(ans, ensure_ascii=False)
            fila[f"{qid}_prob"] = ""
    return fila


def columnas() -> list[str]:
    cols = ["archivo"]
    for qid, pregunta in PREGUNTAS.items():
        cols.append(qid)
        cols.append(f"{qid}_prob")
        if pregunta["type"] == "noul":
            cols.append(f"{qid}_noul")
        if pregunta["type"] == "choice":
            cols.append(f"{qid}_confianza")
    return cols


def escribir_csv(filas: list[dict], salida: Path) -> None:
    salida.parent.mkdir(parents=True, exist_ok=True)
    with salida.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columnas(), extrasaction="ignore")
        w.writeheader()
        for fila in filas:
            w.writerow(fila)


def cargar_respuesta_ejemplo() -> dict:
    if not FIXTURE_RESPUESTA.is_file():
        raise SystemExit(f"No encuentro la respuesta de ejemplo: {FIXTURE_RESPUESTA}")
    data = json.loads(FIXTURE_RESPUESTA.read_text(encoding="utf-8"))
    return data.get("result", data)


def self_test() -> int:
    """Comprueba el parseo con la respuesta de ejemplo, sin red ni credenciales."""
    result = cargar_respuesta_ejemplo()
    if "answers" not in result:
        print("La fixture no trae answers.", file=sys.stderr)
        return 1
    fila = fila_desde_answers("fixtures/ejemplo-landing.png", result["answers"])
    esperados = {
        "descuento_arriba": "si",
        "cuenta_regresiva": "si",
        "destino_boton": "campana",
    }
    for clave, valor in esperados.items():
        if fila.get(clave) != valor:
            print(f"Esperaba {clave}={valor}, llegó {fila.get(clave)}", file=sys.stderr)
            return 1
    # noul de cuenta_regresiva en la fixture es 0.81, así que "si" y _noul=0.8100
    if fila.get("cuenta_regresiva_noul") != "0.8100":
        print("No conservé el noul crudo.", file=sys.stderr)
        return 1
    print("self-test ok")
    print(json.dumps(fila, ensure_ascii=False, indent=2))
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=(
            "Envía una o más capturas a Clef (Workers AI) y guarda un CSV "
            "con la opción ganadora y su probabilidad. Ejemplo didáctico, "
            "no es el pipeline del estudio de Black Friday."
        )
    )
    p.add_argument(
        "imagenes",
        nargs="*",
        help="Archivos locales (PNG, JPEG o WebP) o URLs http(s) que el script descarga.",
    )
    p.add_argument(
        "--salida",
        default="salida.csv",
        help="Ruta del CSV de salida (por defecto, salida.csv).",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "No llama a Clef. Usa fixtures/respuesta-ejemplo.json, que es una "
            "salida ilustrativa, no una respuesta real del modelo."
        ),
    )
    p.add_argument(
        "--self-test",
        action="store_true",
        help="Prueba el parseo de la respuesta de ejemplo y sale. No necesita credenciales.",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        return self_test()

    imagenes = args.imagenes
    if not imagenes:
        ejemplo = HERE / "fixtures" / "ejemplo-landing.png"
        if args.dry_run and ejemplo.is_file():
            imagenes = [str(ejemplo)]
        else:
            print("Pasa al menos una imagen, o usa --dry-run o --help.", file=sys.stderr)
            return 2

    filas = []
    token = account = None
    if not args.dry_run:
        account, token = credenciales()

    for origen in imagenes:
        if args.dry_run:
            etiqueta = origen
            result = cargar_respuesta_ejemplo()
        else:
            data, ctype, etiqueta = leer_bytes(origen)
            result = llamar_clef(imagen_embebida(data, ctype), account, token)

        answers = result.get("answers")
        if not isinstance(answers, dict):
            raise SystemExit(f"La respuesta de Clef no trajo answers para {origen}.")
        filas.append(fila_desde_answers(etiqueta, answers))

    salida = Path(args.salida)
    escribir_csv(filas, salida)
    print(f"Escribí {len(filas)} fila(s) en {salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
