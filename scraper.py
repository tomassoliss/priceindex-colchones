import os
import re
import requests
import pandas as pd
from datetime import datetime
from playwright.sync_api import sync_playwright

FECHA_HOY = datetime.now().strftime("%Y-%m-%d %H:%M")
ARCHIVO_CSV = "historico_colchones.csv"
datos = []
MAX_PAGINAS = 12  # tope de seguridad por tienda

PALABRAS_EXCLUIDAS = [
    "cubrecolchón", "cubrecolchon", "cubre colchón", "cubre colchon",
    "protector", "sábana", "sabana", "almohada", "funda", "plumón",
    "plumon", "respaldo", "base cama", "box spring", "velador", "ropa de cama"
]

def limpiar_precio(texto):
    if not texto:
        return 0
    numeros = re.sub(r"[^\d]", "", str(texto))
    return int(numeros) if numeros else 0

# CORRECCIÓN 1: se busca cada medida como palabra completa (\b).
# Antes "sk" calzaba dentro de "Sky" y los Autonomy Sky de Rosen quedaban como Super King.
# El orden importa: "1,5 plazas" se revisa antes que "2 plazas" y "1 plaza".
PATRONES_PLAZA = [
    ("Super King", r"\bs[uú]per\s*king\b|\b200\s*x\s*200\b|\bsk\b"),
    ("King",       r"\bking\b|\b180\s*x\s*20[0]\b"),
    ("1.5 Plazas", r"\b1[.,]5\s*(plazas?|p)\b|plaza y media|\b105\s*x\s*(190|200)\b"),
    ("2 Plazas",   r"\b2\s*plazas\b|\b2p\b|dos plazas|\b150\s*x\s*(190|200)\b"),
    ("Full",       r"\bfull\b|\b135\s*x\s*(190|200)\b"),
    ("1 Plaza",    r"\b1\s*plaza\b|\b1p\b|una plaza|\b90\s*x\s*(190|200)\b"),
]

def detectar_plaza(texto):
    t = str(texto).lower()
    for plaza, patron in PATRONES_PLAZA:
        if re.search(patron, t):
            return plaza
    return "Otra"

def detectar_tipo(texto, default="Otro"):
    t = str(texto).lower()
    if any(k in t for k in ["híbrido", "hibrido", "hybrid", "pocket", "ensacado", "independiente", "firmzone", "precision zone"]):
        return "Pocket / Híbrido"
    if any(k in t for k in ["bonnell", "bonell", "resorte continuo", "resortes en red"]):
        return "Resortes Bonnell"
    if any(k in t for k in ["espuma", "foam", "memory", "visco", "látex", "latex"]):
        return "Espuma / Visco"
    return default

def es_accesorio(texto):
    t = str(texto).lower()
    if "colchón" in t or "colchon" in t:
        if any(k in t for k in ["cubrecolchón", "cubrecolchon", "cubre colchón", "cubre colchon", "protector"]):
            return True
        return False
    return any(k in t for k in PALABRAS_EXCLUIDAS)

# 1. TIENDAS SHOPIFY (Hypnos y Fabrics)
def scrape_shopify(marca, url, tipo_default="Otro"):
    try:
        res = requests.get(url, timeout=20).json()
        conteo = 0
        for prod in res.get("products", []):
            titulo = prod.get("title", "")
            cuerpo = prod.get("body_html", "") or ""
            tags = " ".join(prod.get("tags", [])) if isinstance(prod.get("tags"), list) else str(prod.get("tags", ""))
            texto_completo = f"{titulo} {tags} {cuerpo}"

            for var in prod.get("variants", []):
                variante = var.get("title", "")
                if es_accesorio(f"{titulo} {variante}"):
                    continue

                p_oferta = int(float(var.get("price") or 0))
                p_normal = int(float(var.get("compare_at_price"))) if var.get("compare_at_price") else p_oferta
                dcto = round((1 - (p_oferta / p_normal)) * 100, 1) if p_normal > 0 else 0

                if p_oferta > 0:
                    datos.append({
                        "Fecha": FECHA_HOY,
                        "Marca": marca,
                        "Producto": titulo,
                        "Variante": variante,
                        "Plaza": detectar_plaza(f"{titulo} {variante}"),
                        "Tipo": detectar_tipo(texto_completo, default=tipo_default),
                        "Precio_Oferta": p_oferta,
                        "Precio_Normal": p_normal,
                        "Descuento_%": dcto,
                        "Disponible": var.get("available", True)
                    })
                    conteo += 1
        print(f"{marca} listo: {conteo} registros.")
    except Exception as e:
        print(f"Error en {marca}: {e}")

# 2. ROSEN, CANNON HOME y CIC (Playwright)
def scrape_con_navegador():
    tiendas = [
        {
            "marca": "Rosen",
            "url": "https://www.rosen.cl/camas-y-colchones/colchones.html",
            "paginar": "?p=",
            "card": "li.product-item",
            "nombre": "a.product-item-link",
            "oferta": "[data-price-type='finalPrice'] .price",
            "normal": "[data-price-type='oldPrice'] .price"
        },
        {
            "marca": "Cannon Home",
            "url": "https://www.cannonhome.cl/dormitorio/colchones",
            "paginar": "?p=",
            "card": "li.product-item",
            "nombre": "a.product-item-link",
            "oferta": "[data-price-type='finalPrice'] .price",
            "normal": "[data-price-type='oldPrice'] .price"
        },
        {
            "marca": "CIC",
            "url": "https://www.cic.cl/colchones/",
            "paginar": "?page=",
            "card": ".product-tile, .product-item",
            "nombre": ".pdp-link a, .product-name a",
            "oferta": ".sales .value, .price-sales",
            "normal": ".strike-through .value, .price-standard"
        }
    ]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")

        for t in tiendas:
            try:
                print(f"Revisando {t['marca']}...")
                # CORRECCIÓN 2: se recorren todas las páginas de la categoría.
                # Antes se leía solo la primera (unos 28 productos de 185 en Rosen y 27 de 158 en CIC).
                vistos = set()
                conteo = 0
                for n in range(1, MAX_PAGINAS + 1):
                    url = f"{t['url']}{t['paginar']}{n}"
                    page.goto(url, timeout=60000, wait_until="domcontentloaded")
                    page.wait_for_timeout(4000)
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(1500)

                    cards = page.locator(t["card"]).all()
                    nuevos = 0
                    for card in cards:
                        nombre = card.locator(t["nombre"]).first.inner_text().strip() if card.locator(t["nombre"]).count() else ""
                        # CORRECCIÓN 3: solo la primera línea del nombre (Rosen agrega textos como "Renovar").
                        nombre = nombre.splitlines()[0].strip() if nombre else ""
                        if not nombre or nombre in vistos:
                            continue
                        vistos.add(nombre)
                        nuevos += 1
                        if es_accesorio(nombre):
                            continue

                        txt_oferta = card.locator(t["oferta"]).first.inner_text() if card.locator(t["oferta"]).count() else ""
                        txt_normal = card.locator(t["normal"]).first.inner_text() if card.locator(t["normal"]).count() else ""

                        p_oferta = limpiar_precio(txt_oferta)
                        p_normal = limpiar_precio(txt_normal) or p_oferta
                        dcto = round((1 - (p_oferta / p_normal)) * 100, 1) if p_normal > 0 else 0

                        if p_oferta > 0:
                            datos.append({
                                "Fecha": FECHA_HOY,
                                "Marca": t["marca"],
                                "Producto": nombre,
                                "Variante": "Ver título",
                                "Plaza": detectar_plaza(nombre),
                                "Tipo": detectar_tipo(nombre),
                                "Precio_Oferta": p_oferta,
                                "Precio_Normal": p_normal,
                                "Descuento_%": dcto,
                                "Disponible": True
                            })
                            conteo += 1
                    # Si la página no trae productos nuevos, se llegó al final del catálogo.
                    if nuevos == 0:
                        break
                print(f"{t['marca']} listo: {conteo} productos en {n} páginas.")
            except Exception as e:
                print(f"Error en {t['marca']}: {e}")

        browser.close()

# 3. ALERTAS A SLACK
def enviar_alerta_slack(df_anterior, df_nuevo):
    webhook_url = os.environ.get("SLACK_WEBHOOK_URL")
    if not webhook_url:
        print("SLACK_WEBHOOK_URL no configurado. Saltando notificación.")
        return

    cambios = []
    if df_anterior is not None and not df_anterior.empty:
        ultima_fecha_ant = df_anterior["Fecha"].max()
        prev = df_anterior[df_anterior["Fecha"] == ultima_fecha_ant]

        mapa_prev = {
            (row["Marca"], row["Producto"], str(row["Variante"])): int(row["Precio_Oferta"])
            for _, row in prev.iterrows()
        }

        for _, row in df_nuevo.iterrows():
            clave = (row["Marca"], row["Producto"], str(row["Variante"]))
            precio_hoy = int(row["Precio_Oferta"])
            if clave in mapa_prev:
                precio_ant = mapa_prev[clave]
                if precio_hoy != precio_ant and precio_ant > 0:
                    diff = precio_hoy - precio_ant
                    pct = round((diff / precio_ant) * 100, 1)
                    signo = "+" if diff > 0 else ""
                    cambios.append(
                        f"• *{row['Marca']}* — {row['Producto']} ({row['Plaza']}): "
                        f"${precio_ant:,} → *${precio_hoy:,}* ({signo}{pct}%)"
                    )

    if cambios:
        resumen = "\n".join(cambios[:20])
        extra = f"\n_...y {len(cambios) - 20} cambios más._" if len(cambios) > 20 else ""
        mensaje = (
            f"*Price Index Hypnos — {len(cambios)} cambios de precio detectados*\n\n"
            f"{resumen}{extra}\n\n"
            f"Ver tablero completo: https://tomassoliss.github.io/priceindex-colchones/"
        )
    else:
        # CORRECCIÓN 4: con el robot corriendo cada hora, el aviso "sin cambios" llenaría el canal.
        print("Sin cambios de precio. No se envía aviso a Slack.")
        return

    try:
        res = requests.post(webhook_url, json={"text": mensaje}, timeout=15)
        print(f"Alerta Slack enviada (status {res.status_code}).")
    except Exception as e:
        print(f"Error enviando alerta a Slack: {e}")

if __name__ == "__main__":
    scrape_shopify("Hypnos", "https://www.hypnoschile.com/collections/colchones/products.json?limit=250", tipo_default="Pocket / Híbrido")
    scrape_shopify("Fabrics", "https://fabrics.cl/collections/camas-y-colchones-colchones/products.json?limit=250")
    scrape_con_navegador()

    if datos:
        df_nuevo = pd.DataFrame(datos)
        df_anterior = pd.read_csv(ARCHIVO_CSV) if os.path.exists(ARCHIVO_CSV) else None

        enviar_alerta_slack(df_anterior, df_nuevo)

        df_final = pd.concat([df_anterior, df_nuevo], ignore_index=True) if df_anterior is not None else df_nuevo
        df_final.to_csv(ARCHIVO_CSV, index=False, encoding="utf-8-sig")
        print(f"Guardado exitoso: {len(df_nuevo)} filas agregadas a {ARCHIVO_CSV}.")
    else:
        print("No se capturaron datos en esta ejecución.")
