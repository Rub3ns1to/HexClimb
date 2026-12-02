# HexClimb — Planificador Prescriptivo de Ranked con Montecarlo e IA

**HexClimb** es una aplicación web orientada a **ASIR + Máster en IA y Big Data** que transforma el historial de *League of Legends* en un **plan de ascenso prescriptivo**. A diferencia de portales descriptivos como OP.GG, combina estadísticas de las últimas 20 partidas de Ranked Solo/Duo (`queue=420`), una **simulación de Montecarlo (1.000 trayectorias en NumPy)**, **benchmarks por rango y rol** y un **Coach IA vía OpenRouter**.

---

## Arquitectura del sistema

```mermaid
flowchart LR
    UI["Frontend SPA (HTML + Tailwind + Chart.js)"] -->|REST JSON| API["FastAPI (puerto 8001)"]
    API --> Cache["Caché SQLite (WAL) + Rate Limiter"]
    API -->|ACCOUNT-V1 / SUMMONER-V4 / LEAGUE-V4 / MATCH-V5| Riot["Riot Games API"]
    API -->|Últimas 20 partidas vs Benchmarks| Metrics["Motor de Métricas y Brechas"]
    API -->|1.000 simulaciones + escenario +3% WR| MC["Simulador Montecarlo (NumPy)"]
    Metrics --> Coach["AI Coach (OpenRouter API + Fallback)"]
    MC --> Coach
```

### Flujo de usuario (3 pantallas)
1. **Búsqueda inicial**: consulta por `Riot ID`, `#TAG` y `Región` (EUW, NA, KR, LAN, LAS, etc.) o acceso inmediato al **Modo Demo** con datos reales preguardados (`KairoEUW#EUW`, Oro II) para probar sin clave de Riot.
2. **Definición de objetivo**: muestra el rango actual en Solo/Duo, el rol principal autodetectado (editable manualmente), los campeones recientes más jugados y permite elegir rango objetivo (solo superiores al actual), plazo en semanas/meses y ajuste opcional de `+LP / -LP`.
3. **Dashboard prescriptivo**:
   - **Simulación de Montecarlo**: percentiles `P25 / P50 / P75` de partidas totales y partidas/día necesarias, tasa de éxito y comparativa con mejorar **+3 % de Winrate** (incluyendo partidas ahorradas y winrate mínimo recomendado).
   - **Radar comparativo**: `CS/min`, `Muertes/partida` (polaridad invertida: menos muertes = mejor puntuación), `Puntuación de visión`, `Participación en kills` y `Daño/min` frente a la media del rango objetivo en el mismo rol.
   - **Plan de acción del Coach IA**: diagnóstico de las 2–3 brechas principales, ejercicios concretos in-game, consejos por campeón y foco semanal.

---

## Estructura del proyecto

```text
lol-climb-coach/
├── backend/
│   ├── main.py                  # FastAPI + StaticFiles + lifespan SQLite
│   ├── config.py                # Configuración tipada con pydantic-settings (.env)
│   ├── schemas.py               # Contratos Pydantic v2
│   ├── api/routes.py            # Endpoints /api/health, /api/metadata, /api/demo, /api/player/lookup, /api/analyze
│   ├── services/
│   │   ├── cache_db.py          # Caché SQLite (partidas inmutables + perfiles con TTL)
│   │   ├── riot_client.py       # Cliente async Riot Games + rate limiter (20/s y 100/2m)
│   │   ├── metrics_engine.py    # Filtro remakes, rol principal, ladder LP y brechas
│   │   ├── montecarlo.py        # 1.000 simulaciones NumPy + comparativa +3% WR
│   │   └── ai_coach.py          # OpenRouter JSON estructurado + fallback determinista
│   └── data/
│       ├── benchmarks.json      # Benchmarks Hierro -> Challenger x 5 roles
│       └── demo_player.json     # Jugador de ejemplo con 20 partidas Solo/Duo
├── frontend/
│   ├── index.html
│   └── static/
│       ├── css/styles.css
│       └── js/{api,state,charts,ui,app}.js
├── tests/                       # Suite pytest (Montecarlo, métricas, caché y API)
├── Dockerfile                   # Imagen slim con usuario no-root y HEALTHCHECK
├── docker-compose.yml           # Arranque en 1 comando en el puerto 8001
├── .env.example                 # Plantilla de variables de entorno
└── requirements.txt
```

---

## Puesta en marcha

> **Puerto por defecto:** la aplicación escucha en el puerto **`8001`** (`APP_PORT=8001`) para evitar colisiones con proyectos previos en el puerto `8000`.

### 1. Configurar `.env`
El proyecto incluye `.env.example` y un `.env` listo para pegar tus claves:

```env
RIOT_API_KEY=
COACH_MODE=expert
OPENROUTER_API_KEY=
OPENROUTER_MODEL=openrouter/free
APP_HOST=0.0.0.0
APP_PORT=8001
SQLITE_DB_PATH=data/cache/lol_cache.db
CACHE_TTL_MINUTES=20
DEMO_USE_LIVE_AI=false
```

- **Motor ML + Sistema Experto (`COACH_MODE=expert`, por defecto, 0 €):** ejecuta los modelos locales `scikit-learn` (`win_predictor.joblib` y `elo_estimator.joblib`) junto con el Sistema Experto basado en arquetipos de Data Dragon, telemetría de mapa/objetivos y análisis de *tilt* sin coste por petición.
- **OpenRouter (`COACH_MODE=openrouter`, opcional):** añade redacción en prosa generativa sobre el análisis del modelo ML cuando configuras `OPENROUTER_API_KEY`.
- **Riot API Key:** con una *Personal API Key* no caduca cada 24h; si no hay clave configurada, el **Modo Demo** permite probar toda la aplicación al instante.

### 2. Pipeline ETL real y reentrenamiento ML (Opcional / Big Data)

```bash
# 1. Sincronizar catálogo oficial de campeones y arquetipos (Data Dragon, sin API key)
python -m ml.sync_ddragon

# 2. Recolectar partidas reales (10 filas por llamada a MATCH-V5, respetando rate limits)
python -m ml.collect_dataset --region EUW1 --matches-per-tier 40 --output data/ml_dataset.csv

# 3. Reentrenar modelos ML y actualizar benchmarks.json empíricos del parche actual
python -m ml.train_model --dataset data/ml_dataset.csv
```

### 2. Opción A — Arrancar con Docker (1 comando)

```bash
docker compose up --build
```

Abre `http://localhost:8001` en el navegador. La base de datos SQLite se persiste en `./data/cache`.

### 3. Opción B — Arrancar en local (Python)

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8001
```

Abre `http://localhost:8001`.

---

## Tests

```bash
pytest -v
```

La suite cubre:
- Simulador de Montecarlo (`tests/test_montecarlo.py`): percentiles ordenados, ahorro del escenario `+3% WR` y manejo limpio de winrates no convergentes.
- Motor de métricas (`tests/test_metrics.py`): filtrado de *remakes* (`< 300s`), autodetección de rol, polaridad invertida de muertes en el radar y reglas específicas de `Support (UTILITY)`.
- Caché SQLite (`tests/test_cache.py`): persistencia permanente de partidas y expiración por TTL.
- Endpoints FastAPI (`tests/test_api.py`): flujo completo de `/api/demo`, `/api/analyze`, validación de rango objetivo y error `401 RIOT_KEY_INVALID` sin clave configurada.

---

## Endpoints REST principales

| Método | Ruta | Descripción |
| --- | --- | --- |
| `GET` | `/api/health` | Estado del servicio, puerto, claves configuradas (booleanos) y conteo de caché SQLite |
| `GET` | `/api/metadata` | Regiones soportadas, roles y escalera de rangos |
| `GET` | `/api/demo` | Carga del perfil de demostración con 20 partidas Solo/Duo |
| `POST` | `/api/player/lookup` | Consulta cuenta en Riot API (o caché SQLite) y devuelve perfil + rangos objetivo |
| `POST` | `/api/analyze` | Ejecuta comparativa contra benchmarks, 1.000 simulaciones Montecarlo y Coach IA |
