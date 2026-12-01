import os
import re
import requests
import pandas as pd
from datetime import datetime
from playwright.sync_api import sync_playwright

FECHA_HOY = datetime.now().strftime("%Y-%m-%d %H:%M")
ARCHIVO_CSV = "historico_colchones.csv"
datos = []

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

def detectar_plaza(texto):
    t = str(texto).lower()
    if any(k in t for k in ["super king", "súper king", "200x200", "200 x 200", "sk"]):
        return "Super King"
    if any(k in t for k in ["king", "180x200", "180 x 200"]):
        return "King"
    if any(k in t for k in ["2 plazas", "2p", "dos plazas", "150x200", "150 x 200", "150x190"]):
        return "2 Plazas"
    if any(k in t for k in ["full", "135x190", "135x200", "135 x"]):
        return "Full"
    if any(k in t for k in ["1.5 plazas", "1,5 plazas", "1.5p", "1,5p", "plaza y media", "105x200", "105x190"]):
        return "1.5 Plazas"
    if any(k in t for k in ["1 plaza", "1p", "una plaza", "90x200", "90x190"]):
        return "1 Plaza"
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
            "card": "li.product-item",
            "nombre": "a.product-item-link",
            "oferta": "[data-price-type='finalPrice'] .price",
            "normal": "[data-price-type='oldPrice'] .price"
        },
        {
            "marca": "Cannon Home",
            "url": "https://www.cannonhome.cl/dormitorio/colchones",
            "card": "li.product-item",
            "nombre": "a.product-item-link",
            "oferta": "[data-price-type='finalPrice'] .price",
            "normal": "[data-price-type='oldPrice'] .price"
        },
        {
            "marca": "CIC",
            "url": "https://www.cic.cl/colchones/",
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
                page.goto(t["url"], timeout=60000, wait_until="domcontentloaded")
                page.wait_for_timeout(5000)

                page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
                page.wait_for_timeout(2000)

                cards = page.locator(t["card"]).all()
                conteo = 0
                for card in cards:
                    nombre = card.locator(t["nombre"]).first.inner_text().strip() if card.locator(t["nombre"]).count() else ""
                    if not nombre or es_accesorio(nombre):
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
                print(f"{t['marca']} listo: {conteo} productos.")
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
        mensaje = (
            f"*Price Index Hypnos — Monitoreo completado*\n"
            f"Sin cambios de precio respecto a la captura anterior ({len(df_nuevo)} productos revisados).\n"
            f"Tablero: https://tomassoliss.github.io/priceindex-colchones/"
        )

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
