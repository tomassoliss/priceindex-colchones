import os
import re
import requests
import pandas as pd
from datetime import datetime
from playwright.sync_api import sync_playwright

FECHA_HOY = datetime.now().strftime("%Y-%m-%d %H:%M")
ARCHIVO_CSV = "historico_colchones.csv"
datos = []

def limpiar_precio(texto):
    if not texto:
        return 0
    numeros = re.sub(r"[^\d]", "", texto)
    return int(numeros) if numeros else 0

# 1. FABRICS (Vía Shopify JSON - rápido y exacto)
def scrape_fabrics():
    try:
        url = "https://fabrics.cl/collections/camas-y-colchones-colchones/products.json?limit=250"
        res = requests.get(url, timeout=15).json()
        for prod in res.get("products", []):
            for var in prod.get("variants", []):
                p_oferta = int(float(var["price"]))
                p_normal = int(float(var["compare_at_price"])) if var.get("compare_at_price") else p_oferta
                dcto = round((1 - (p_oferta / p_normal)) * 100, 1) if p_normal > 0 else 0
                datos.append({
                    "Fecha": FECHA_HOY,
                    "Marca": "Fabrics",
                    "Producto": prod["title"],
                    "Variante": var["title"],
                    "Precio_Oferta": p_oferta,
                    "Precio_Normal": p_normal,
                    "Descuento_%": dcto,
                    "Disponible": var.get("available", True)
                })
        print(f"Fabrics listo: {len(datos)} registros.")
    except Exception as e:
        print(f"Error en Fabrics: {e}")

# 2. ROSEN, CANNON HOME y CIC (Vía Playwright)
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

                # Scroll suave para cargar productos lazy-load
                page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
                page.wait_for_timeout(2000)

                cards = page.locator(t["card"]).all()
                conteo = 0
                for card in cards:
                    nombre = card.locator(t["nombre"]).first.inner_text().strip() if card.locator(t["nombre"]).count() else ""
                    if not nombre:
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

if __name__ == "__main__":
    scrape_fabrics()
    scrape_con_navegador()

    if datos:
        df = pd.DataFrame(datos)
        existe = os.path.exists(ARCHIVO_CSV)
        df.to_csv(ARCHIVO_CSV, mode="a", index=False, header=not existe, encoding="utf-8-sig")
        print(f"Guardado exitoso: {len(df)} filas agregadas a {ARCHIVO_CSV}.")
    else:
        print("No se capturaron datos en esta ejecución.")
