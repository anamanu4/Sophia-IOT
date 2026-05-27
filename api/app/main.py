"""
SOPHIA-IoT — API Gateway (FastAPI)
Punto de entrada único al sistema. Gestiona control bidireccional vía MQTT
y consultas a InfluxDB para reportes.
"""
import os
import json
import time
import logging
from datetime import datetime, timezone
from typing import Optional

import paho.mqtt.client as mqtt
from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from influxdb_client import InfluxDBClient
from influxdb_client.client.exceptions import InfluxDBError
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("sophia-api")

# ── Config ────────────────────────────────────────────────────
INFLUXDB_URL    = os.getenv("INFLUXDB_URL", "http://localhost:8086")
INFLUXDB_TOKEN  = os.getenv("INFLUXDB_TOKEN", "sophia-super-secret-token-2025")
INFLUXDB_ORG    = os.getenv("INFLUXDB_ORG", "sophia")
INFLUXDB_BUCKET = os.getenv("INFLUXDB_BUCKET", "sophia_iot")
MQTT_HOST       = os.getenv("MQTT_HOST", "localhost")
MQTT_PORT       = int(os.getenv("MQTT_PORT", "1883"))
API_KEY         = os.getenv("API_KEY", "sophia-api-key-2025")

# Estado interno del sistema (en memoria — suficiente para demo)
system_state = {
    "training_paused": False,
    "devices": {
        "gpu-0":          {"enabled": True, "freq": 2,  "type": "real",    "last_seen": None},
        "host-pc":        {"enabled": True, "freq": 5,  "type": "real",    "last_seen": None},
        "train-main":     {"enabled": True, "freq": 1,  "type": "real",    "last_seen": None},
        "dht22-room":     {"enabled": True, "freq": 30, "type": "real",    "last_seen": None},
        "atlas-weather":  {"enabled": True, "freq": 600,"type": "api",     "last_seen": None},
        "atlas-airq":     {"enabled": True, "freq": 1800,"type":"api",     "last_seen": None},
        "network-health": {"enabled": True, "freq": 60, "type": "api",     "last_seen": None},
        "gpu-twin":       {"enabled": True, "freq": 2,  "type": "twin",    "last_seen": None},
        "train-twin":     {"enabled": True, "freq": 1,  "type": "twin",    "last_seen": None},
        "nanogpt-baseline":{"enabled":True, "freq": 5,  "type": "dataset", "last_seen": None},
    },
    "alerts": {"gpu_temp_threshold": 85.0},
    "reports": []
}

# ── MQTT Client ───────────────────────────────────────────────
mqtt_client = mqtt.Client(client_id="sophia-gateway")

def on_connect(client, userdata, flags, rc):
    if rc == 0:
        logger.info("MQTT conectado al broker EMQX")
        client.subscribe("sophia/sophia01/#")
    else:
        logger.warning(f"MQTT conexión fallida, rc={rc}")

def on_message(client, userdata, msg):
    try:
        topic_parts = msg.topic.split("/")
        if len(topic_parts) >= 4:
            device_id_hint = topic_parts[3]
            for dev_id in system_state["devices"]:
                if dev_id in msg.topic:
                    system_state["devices"][dev_id]["last_seen"] = datetime.now(timezone.utc).isoformat()
    except Exception:
        pass

mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message

def connect_mqtt():
    try:
        mqtt_client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
        mqtt_client.loop_start()
        logger.info(f"Conectando a MQTT {MQTT_HOST}:{MQTT_PORT}")
    except Exception as e:
        logger.warning(f"No se pudo conectar a MQTT: {e}")

def publish_command(topic: str, payload: dict):
    msg = json.dumps(payload)
    result = mqtt_client.publish(topic, msg, qos=1)
    return result.rc == 0

# ── InfluxDB Client ───────────────────────────────────────────
def get_influx():
    return InfluxDBClient(url=INFLUXDB_URL, token=INFLUXDB_TOKEN, org=INFLUXDB_ORG)

# ── FastAPI App ───────────────────────────────────────────────
app = FastAPI(
    title="SOPHIA-IoT API Gateway",
    description="Control bidireccional y consultas del sistema de monitoreo LLM",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def startup():
    connect_mqtt()

@app.on_event("shutdown")
async def shutdown():
    mqtt_client.loop_stop()
    mqtt_client.disconnect()

# ── Auth ──────────────────────────────────────────────────────
def verify_api_key(x_api_key: Optional[str] = Header(None)):
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="API Key inválida o ausente")
    return x_api_key

# ── Schemas ───────────────────────────────────────────────────
class FreqRequest(BaseModel):
    freq_seconds: int

class EnableRequest(BaseModel):
    enabled: bool

class ThresholdRequest(BaseModel):
    threshold_c: float

# ══════════════════════════════════════════════════════════════
# ENDPOINTS
# ══════════════════════════════════════════════════════════════

@app.get("/health", tags=["Sistema"])
def health():
    """Health check del gateway — no requiere autenticación."""
    return {
        "status": "ok",
        "service": "sophia-iot-api",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "training_paused": system_state["training_paused"],
        "mqtt_connected": mqtt_client.is_connected(),
    }

# ── Dispositivos ──────────────────────────────────────────────
@app.get("/api/devices", tags=["Dispositivos"])
def list_devices():
    """Lista todos los dispositivos registrados con su estado actual."""
    return {
        "count": len(system_state["devices"]),
        "devices": system_state["devices"]
    }

@app.get("/api/devices/{device_id}", tags=["Dispositivos"])
def get_device(device_id: str):
    """Obtiene el estado de un dispositivo específico."""
    if device_id not in system_state["devices"]:
        raise HTTPException(status_code=404, detail=f"Dispositivo '{device_id}' no encontrado")
    return {"device_id": device_id, **system_state["devices"][device_id]}

# ── Control de Entrenamiento ──────────────────────────────────
@app.post("/api/ctrl/train/pause", tags=["Control"])
def pause_training(api_key: str = Depends(verify_api_key)):
    """Pausa el training loop de Sophia vía MQTT."""
    topic = "sophia/sophia01/cmd/train/pause"
    payload = {"action": "pause", "ts": int(time.time() * 1000)}
    success = publish_command(topic, payload)
    system_state["training_paused"] = True
    logger.info("Comando PAUSE enviado")
    return {
        "status": "ok" if success else "mqtt_unavailable",
        "action": "pause",
        "topic": topic,
        "training_paused": True
    }

@app.post("/api/ctrl/train/resume", tags=["Control"])
def resume_training(api_key: str = Depends(verify_api_key)):
    """Reanuda el training loop de Sophia vía MQTT."""
    topic = "sophia/sophia01/cmd/train/resume"
    payload = {"action": "resume", "ts": int(time.time() * 1000)}
    success = publish_command(topic, payload)
    system_state["training_paused"] = False
    logger.info("Comando RESUME enviado")
    return {
        "status": "ok" if success else "mqtt_unavailable",
        "action": "resume",
        "topic": topic,
        "training_paused": False
    }

# ── Control de Sensores ───────────────────────────────────────
@app.post("/api/ctrl/device/{device_id}/freq", tags=["Control"])
def set_frequency(device_id: str, req: FreqRequest, api_key: str = Depends(verify_api_key)):
    """Cambia la frecuencia de muestreo de un dispositivo (1–3600 segundos)."""
    if device_id not in system_state["devices"]:
        raise HTTPException(status_code=404, detail="Dispositivo no encontrado")
    if not (1 <= req.freq_seconds <= 3600):
        raise HTTPException(status_code=400, detail="freq_seconds debe estar entre 1 y 3600")

    topic = f"sophia/sophia01/cmd/{device_id}/freq"
    payload = {"freq_seconds": req.freq_seconds, "ts": int(time.time() * 1000)}
    publish_command(topic, payload)
    system_state["devices"][device_id]["freq"] = req.freq_seconds
    return {"device_id": device_id, "new_freq_seconds": req.freq_seconds}

@app.post("/api/ctrl/device/{device_id}/enable", tags=["Control"])
def enable_device(device_id: str, req: EnableRequest, api_key: str = Depends(verify_api_key)):
    """Activa o desactiva un dispositivo remotamente."""
    if device_id not in system_state["devices"]:
        raise HTTPException(status_code=404, detail="Dispositivo no encontrado")

    topic = f"sophia/sophia01/cmd/{device_id}/enable"
    payload = {"enabled": req.enabled, "ts": int(time.time() * 1000)}
    publish_command(topic, payload)
    system_state["devices"][device_id]["enabled"] = req.enabled
    return {"device_id": device_id, "enabled": req.enabled}

# ── Gemelos Digitales ─────────────────────────────────────────
@app.post("/api/twin/gpu/refit", tags=["Gemelos Digitales"])
def refit_gpu_twin(api_key: str = Depends(verify_api_key)):
    """Recalibra el gemelo digital de la GPU con los últimos datos."""
    topic = "sophia/sophia01/cmd/twin/gpu/refit"
    publish_command(topic, {"action": "refit", "ts": int(time.time() * 1000)})
    return {"status": "refit_requested", "twin": "gpu-twin"}

@app.post("/api/twin/train/refit", tags=["Gemelos Digitales"])
def refit_train_twin(api_key: str = Depends(verify_api_key)):
    """Recalibra el gemelo digital del entrenamiento."""
    topic = "sophia/sophia01/cmd/twin/train/refit"
    publish_command(topic, {"action": "refit", "ts": int(time.time() * 1000)})
    return {"status": "refit_requested", "twin": "train-twin"}

# ── Alertas ───────────────────────────────────────────────────
@app.post("/api/alerts/gpu_temp", tags=["Alertas"])
def set_gpu_threshold(req: ThresholdRequest, api_key: str = Depends(verify_api_key)):
    """Actualiza el umbral de temperatura de la GPU para alertas."""
    if not (50 <= req.threshold_c <= 100):
        raise HTTPException(status_code=400, detail="threshold_c debe estar entre 50 y 100")
    system_state["alerts"]["gpu_temp_threshold"] = req.threshold_c
    return {"gpu_temp_threshold_c": req.threshold_c}

# ── Telemetría (consulta InfluxDB) ────────────────────────────
@app.get("/api/telemetry/latest", tags=["Telemetría"])
def get_latest_metrics():
    """Obtiene las últimas métricas de todos los dispositivos desde InfluxDB."""
    try:
        client = get_influx()
        query_api = client.query_api()
        query = f'''
        from(bucket: "{INFLUXDB_BUCKET}")
          |> range(start: -1h)
          |> last()
          |> limit(n: 50)
        '''
        result = query_api.query(query)
        metrics = []
        for table in result:
            for record in table.records:
                metrics.append({
                    "measurement": record.get_measurement(),
                    "field": record.get_field(),
                    "value": record.get_value(),
                    "time": record.get_time().isoformat() if record.get_time() else None,
                    "topic": record.values.get("topic", "")
                })
        client.close()
        return {"count": len(metrics), "metrics": metrics}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"InfluxDB no disponible: {str(e)}")

# ── Reportes ──────────────────────────────────────────────────
@app.post("/api/reports/generate", tags=["Reportes"])
def generate_report(api_key: str = Depends(verify_api_key)):
    """Genera un reporte de estado del sistema (simulado si Ollama no está disponible)."""
    report = {
        "id": len(system_state["reports"]) + 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "training_paused": system_state["training_paused"],
        "active_devices": sum(1 for d in system_state["devices"].values() if d["enabled"]),
        "summary": (
            "Sistema SOPHIA-IoT operando normalmente. "
            f"Entrenamiento {'PAUSADO' if system_state['training_paused'] else 'EN CURSO'}. "
            f"{sum(1 for d in system_state['devices'].values() if d['enabled'])} de "
            f"{len(system_state['devices'])} dispositivos activos."
        )
    }
    system_state["reports"].append(report)
    return report

@app.get("/api/reports", tags=["Reportes"])
def list_reports(limit: int = 10):
    """Lista los reportes generados (más recientes primero)."""
    return {
        "count": len(system_state["reports"]),
        "reports": list(reversed(system_state["reports"]))[:limit]
    }
