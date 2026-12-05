# Gastro Intelligence · Sarrià–Sant Gervasi–Santaló–Galvany

## GitHub Pages (solo consulta)

GitHub Pages no ejecuta `server.py` ni SQLite. Para publicar la interfaz como catálogo de consulta:

1. Con el servidor local y su base actualizados, ejecuta `python3 export_pages.py`.
2. Sube `data.json`, `app.js`, `styles.css`, `index.html` y `.github/workflows/pages.yml` a la rama `main` de tu repositorio.
3. En GitHub, abre **Settings → Pages**, elige **GitHub Actions** como fuente y ejecuta el workflow **Deploy Gastro Intelligence to GitHub Pages**.

La web publicada es de solo lectura y muestra el último `data.json` subido. Las altas, cambios y recolección de cartas requieren el servidor Python; Pages no los ejecuta. Para actualización automática, hace falta alojar ese backend en un servicio compatible o crear un workflow programado que recolecte y vuelva a publicar el JSON.

Aplicación web y API REST en Python + SQLite para inteligencia de mercado de restauración y locales comerciales en la zona alta de Barcelona (**Sarrià, Sant Gervasi, Santaló y Galvany**).

## Qué incluye

- **Obtención automática de todos los locales y restaurantes** desde fuentes oficiales sin necesidad de API keys:
  - **Ajuntament de Barcelona · Equipaments Restaurants** (directorio oficial geolocalizado, teléfonos y horarios).
  - **Ajuntament de Barcelona · Cens Comercial 2024** (locales en planta baja: restaurantes, bares, cafeterías, take away, ocio nocturno y panaderías/degustación).
  - **OpenStreetMap Overpass API** (proveedor secundario opcional).
- **API REST completa** en JSON y CSV (`/api/locals`, `/api/restaurants`, `/api/locals/fetch`, `/api/locals/live`, `/api/stats`, `/api/observations`, `/api/docs`).
- **Frontend interactivo**: resumen de mercado, mapa geolocalizado con filtros por barrio/tipo/categoría, ficha de detalle por local, comparables de precios con trazabilidad, oportunidades por densidad y asesor local sobre datos SQLite.

## Ejecutar

Desde esta carpeta:

```bash
python3 server.py
```

Abre `http://localhost:4173`. (Opcionalmente define `PORT=8080 python3 server.py`).

## Endpoints principales de la API

- `GET /api/docs` — Catálogo JSON de todos los endpoints y parámetros.
- `GET /api/health` — Estado del servidor, conteo en SQLite y última sincronización.
- `GET /api/locals` — Lista y filtra todos los locales y restaurantes (`type`, `neighborhood`, `official_neighborhood`, `category`, `price`, `source`, `q`, `has_coords`, `has_tasting`, `is_nightlife`, `verified`, `include_observations=1`, `sort`, `limit`, `offset`, `format=json|csv`).
- `GET /api/restaurants` — Lista y filtra restaurantes (`venue_type=restaurant` por defecto; mismos parámetros que `/api/locals`).
- `GET /api/locals/<id>` y `GET /api/restaurants/<id>` — Ficha completa de un local con sus observaciones de precio.
- `GET /api/locals/live` — Consulta directa a Barcelona Open Data / Overpass (añade `&save=1` para persistir en SQLite).
- `POST /api/locals/fetch` — Sincroniza e inserta/enriquece en SQLite todos los locales y restaurantes del distrito (`{"provider": "bcn_all", "district": "Sarrià-Sant Gervasi", "include_bakeries": true}`).
- `GET /api/stats` — Agregados por barrio, barrio oficial, tipología, categoría, fuente e historial de sincronizaciones.
- `GET /api/observations` — Lista y filtra observaciones de precio (`format=json|csv`).
- `POST /api/establishments`, `PUT /api/establishments/<id>`, `DELETE /api/establishments/<id>` — CRUD de locales.
- `POST /api/observations`, `DELETE /api/observations/<id>` — Gestión de observaciones de precios.
- `POST /api/import` — Importación masiva en JSON (`{"items": [...]}`).
- `POST /api/sync` — Extracción automática de precios JSON-LD (`MenuItem`/`Product`) en webs de restaurantes.

### Ejemplos rápidos

```bash
# Sincronizar todos los locales y restaurantes oficiales de Sarrià–Sant Gervasi
curl -s -X POST http://localhost:4173/api/locals/fetch -H 'Content-Type: application/json' -d '{"provider":"bcn_all"}'

# Obtener todos los restaurantes de Galvany en JSON
curl -s "http://localhost:4173/api/restaurants?neighborhood=Galvany"

# Exportar todos los locales a CSV
curl -s "http://localhost:4173/api/locals?format=csv" -o locals.csv
```
