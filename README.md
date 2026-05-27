# SOPHIA-IoT — Telemetría de Entrenamiento LLM

Sistema IoT de monitoreo en tiempo real del entrenamiento de Sophia (LLM from-scratch con PyTorch).

## Stack
- **EMQX 5.4** — Broker MQTT
- **InfluxDB 2.7** — Series de tiempo
- **Telegraf 1.30** — Pipeline MQTT → InfluxDB
- **Grafana 10.4** — Dashboards
- **FastAPI** — API Gateway y control bidireccional

---

## Inicio rápido (5 minutos)

### 1. Prerequisitos
- Docker Desktop corriendo
- Python 3.9+

### 2. Clonar y configurar
```bash
git clone [URL_REPO]
cd sophia-iot

# Windows PowerShell:
copy .env.example .env

# macOS/Linux:
cp .env.example .env
```

### 3. Levantar la infraestructura
```bash
docker compose up --build -d
```

Espera ~2 minutos y verifica:
```bash
docker compose ps
```

### 4. Simular dispositivos (en otra terminal)
```bash
pip install paho-mqtt
python devices/simulator.py
```

### 5. Verificar
| Servicio | URL | Credenciales |
|----------|-----|--------------|
| Grafana  | http://localhost:3000  | admin / admin |
| EMQX     | http://localhost:18083 | admin / public |
| API docs | http://localhost:8090/docs | — |
| InfluxDB | http://localhost:8086  | admin / admin1234 |

---

## Probar el control bidireccional (retroceso)

### Con cURL
```bash
# Health check
curl http://localhost:8090/health

# Ver dispositivos
curl http://localhost:8090/api/devices

# Pausar entrenamiento (requiere API Key)
curl -X POST http://localhost:8090/api/ctrl/train/pause \
     -H "X-API-Key: sophia-api-key-2025"

# Reanudar
curl -X POST http://localhost:8090/api/ctrl/train/resume \
     -H "X-API-Key: sophia-api-key-2025"

# Cambiar frecuencia de un sensor
curl -X POST http://localhost:8090/api/ctrl/device/gpu-0/freq \
     -H "X-API-Key: sophia-api-key-2025" \
     -H "Content-Type: application/json" \
     -d '{"freq_seconds": 5}'

# Apagar un sensor
curl -X POST http://localhost:8090/api/ctrl/device/dht22-room/enable \
     -H "X-API-Key: sophia-api-key-2025" \
     -H "Content-Type: application/json" \
     -d '{"enabled": false}'

# Generar reporte
curl -X POST http://localhost:8090/api/reports/generate \
     -H "X-API-Key: sophia-api-key-2025"

# Ver telemetría reciente
curl http://localhost:8090/api/telemetry/latest
```

### Con Postman / Insomnia
Importar la colección en `docs/sophia-iot.postman_collection.json`

---

## Test del Mono (fallos controlados)

### Simular caída del API Gateway
```bash
docker compose stop iot-api
# El pipeline MQTT→InfluxDB sigue funcionando
# Solo el control bidireccional queda inaccesible
curl http://localhost:8090/health  # → Connection refused

docker compose start iot-api       # recuperar
```

### Simular caída de InfluxDB
```bash
docker compose stop influxdb
# Telegraf acumula en buffer y reintenta
docker compose logs telegraf       # ver reintentos

docker compose start influxdb      # Telegraf vacía el buffer automáticamente
```

---

## Detener la solución
```bash
docker compose down          # detiene y elimina contenedores
docker compose down -v       # también elimina los volúmenes (borra datos)
```

---

## Estructura del proyecto
```
sophia-iot/
├── docker-compose.yml
├── .env / .env.example
├── api/                    # FastAPI — API Gateway
│   ├── Dockerfile
│   ├── requirements.txt
│   └── app/main.py
├── devices/
│   └── simulator.py        # Simula los 10 dispositivos
├── infra/
│   ├── telegraf/telegraf.conf
│   └── grafana/provisioning/
└── docs/
```
