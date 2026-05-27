"""
SOPHIA-IoT — Simulador de Dispositivos
Simula los 10 dispositivos del sistema publicando datos realistas en MQTT.
Úsalo cuando no tengas el hardware real (GPU NVIDIA, ESP32, etc.)

Uso:
    pip install paho-mqtt
    python simulator.py

    # Solo un dispositivo:
    python simulator.py --device gpu-0

    # Ver ayuda:
    python simulator.py --help
"""

import time
import json
import math
import random
import argparse
import threading
import logging
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
log = logging.getLogger("simulator")

# ── Configuración ─────────────────────────────────────────────
MQTT_HOST = "localhost"
MQTT_PORT = 1883
BASE_TOPIC = "sophia/sophia01"

client = mqtt.Client(client_id="sophia-simulator")

def pub(topic, payload):
    msg = json.dumps({**payload, "ts": int(time.time() * 1000)})
    result = client.publish(topic, msg, qos=1, retain=True)
    if result.rc == 0:
        log.debug(f"→ {topic}: {msg[:80]}")
    return result.rc == 0

# ── Helpers ───────────────────────────────────────────────────
def noise(val, pct=0.02):
    """Añade ruido gaussiano al valor."""
    return val + random.gauss(0, abs(val) * pct + 0.01)

def clamp(val, lo, hi):
    return max(lo, min(hi, val))

# Estado compartido entre threads
state = {
    "step":         0,
    "loss":         4.5,
    "gpu_util":     0.0,
    "gpu_temp":     40.0,
    "room_temp":    24.0,
    "vram_used":    0,
    "power":        80.0,
}

# ── Dispositivo 1 — GPU ───────────────────────────────────────
def sim_gpu():
    log.info("▶ gpu-0 iniciado (cada 2s)")
    warmup_steps = 30
    while True:
        s = state["step"]
        # Simula calentamiento progresivo durante las primeras horas
        warmup = min(1.0, s / warmup_steps) if s < warmup_steps else 1.0
        
        state["gpu_util"]  = clamp(noise(92 * warmup, 0.03), 0, 100)
        state["gpu_temp"]  = clamp(noise(state["room_temp"] + 45 * warmup + state["gpu_util"] * 0.05, 0.02), 30, 95)
        state["vram_used"] = clamp(int(noise(18432 * warmup, 0.02)), 0, 24576)
        state["power"]     = clamp(noise(210 * warmup + state["gpu_util"] * 0.4, 0.03), 60, 250)

        pub(f"{BASE_TOPIC}/hw/gpu-0/temperature", {"value": round(state["gpu_temp"], 2), "unit": "C"})
        pub(f"{BASE_TOPIC}/hw/gpu-0/utilization", {"value": round(state["gpu_util"], 1), "unit": "%"})
        pub(f"{BASE_TOPIC}/hw/gpu-0/memory_used",  {"value": state["vram_used"], "unit": "MiB"})
        pub(f"{BASE_TOPIC}/hw/gpu-0/power_draw",   {"value": round(state["power"], 1), "unit": "W"})
        time.sleep(2)

# ── Dispositivo 2 — Host PC ───────────────────────────────────
def sim_host():
    log.info("▶ host-pc iniciado (cada 5s)")
    while True:
        cpu  = clamp(noise(35, 0.15), 0, 100)
        ram  = clamp(noise(68, 0.05), 0, 100)
        disk = clamp(noise(0.8, 0.3), 0, 500)
        net  = clamp(noise(12, 0.2), 0, 1000)

        pub(f"{BASE_TOPIC}/hw/host-pc/cpu_usage",      {"value": round(cpu, 1),  "unit": "%"})
        pub(f"{BASE_TOPIC}/hw/host-pc/ram_usage",      {"value": round(ram, 1),  "unit": "%"})
        pub(f"{BASE_TOPIC}/hw/host-pc/disk_io",        {"value": round(disk, 3), "unit": "MB/s"})
        pub(f"{BASE_TOPIC}/hw/host-pc/net_throughput", {"value": round(net, 2),  "unit": "MB/s"})
        time.sleep(5)

# ── Dispositivo 3 — Training Metrics ─────────────────────────
def sim_training():
    log.info("▶ train-main iniciado (cada batch ~3s)")
    lr = 3e-4
    loss = 4.5
    grad_norm = 1.0
    tokens_per_sec = 100

    while True:
        state["step"] += 1
        s = state["step"]

        # Curva de loss realista: decae exponencial + ruido
        loss_target = 1.0 + 3.0 * math.exp(-s / 800)
        loss = loss * 0.997 + loss_target * 0.003 + random.gauss(0, 0.02)
        loss = clamp(loss, 0.5, 5.0)
        state["loss"] = loss

        # Learning rate con warm cosine decay
        if s < 50:
            lr = 3e-4 * (s / 50)
        else:
            progress = (s - 50) / 2000
            lr = 3e-4 * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(progress, 1))))

        # Tokens/s aumenta con warmup de GPU
        tokens_per_sec = clamp(noise(2800 * min(1.0, state["step"] / 30), 0.05), 100, 5000)
        grad_norm = clamp(abs(random.gauss(0.8, 0.3)), 0.01, 5.0)

        pub(f"{BASE_TOPIC}/train/main/loss",          {"value": round(loss, 6)})
        pub(f"{BASE_TOPIC}/train/main/learning_rate", {"value": round(lr, 8)})
        pub(f"{BASE_TOPIC}/train/main/tokens_per_sec",{"value": round(tokens_per_sec, 1)})
        pub(f"{BASE_TOPIC}/train/main/step",          {"value": s})
        pub(f"{BASE_TOPIC}/train/main/grad_norm",     {"value": round(grad_norm, 4)})
        time.sleep(3)

# ── Dispositivo 4 — DHT22 Ambiente ───────────────────────────
def sim_dht22():
    log.info("▶ dht22-room iniciado (cada 30s)")
    base_temp = 24.0
    while True:
        # Temperatura sube ligeramente con el tiempo (calor del servidor)
        state["room_temp"] = clamp(noise(base_temp + min(state["step"] / 500, 3.0), 0.01), 18, 35)
        humidity = clamp(noise(55, 0.05), 20, 90)

        pub(f"{BASE_TOPIC}/env/dht22-room/temperature", {"value": round(state["room_temp"], 2), "unit": "C"})
        pub(f"{BASE_TOPIC}/env/dht22-room/humidity",    {"value": round(humidity, 1), "unit": "%"})
        time.sleep(30)

# ── Dispositivo 5 — Atlas Weather ────────────────────────────
def sim_atlas_weather():
    log.info("▶ atlas-weather iniciado (cada 10min)")
    while True:
        ext_temp  = clamp(noise(28, 0.08), 15, 38)  # Bucaramanga ~28°C
        pressure  = clamp(noise(950, 0.01), 900, 1020)  # altitud ~959m
        wind      = clamp(abs(noise(12, 0.3)), 0, 60)

        pub(f"{BASE_TOPIC}/external/atlas-weather/temperature", {"value": round(ext_temp, 1), "unit": "C"})
        pub(f"{BASE_TOPIC}/external/atlas-weather/pressure",    {"value": round(pressure, 1), "unit": "hPa"})
        pub(f"{BASE_TOPIC}/external/atlas-weather/wind_speed",  {"value": round(wind, 1), "unit": "km/h"})
        time.sleep(600)

# ── Dispositivo 6 — Atlas AirQuality ─────────────────────────
def sim_atlas_airq():
    log.info("▶ atlas-airq iniciado (cada 30min)")
    while True:
        pm25 = clamp(abs(noise(18, 0.2)), 0, 200)
        pm10 = clamp(abs(noise(30, 0.2)), 0, 300)
        no2  = clamp(abs(noise(22, 0.3)), 0, 200)
        o3   = clamp(abs(noise(45, 0.2)), 0, 200)

        pub(f"{BASE_TOPIC}/external/atlas-airq/pm25", {"value": round(pm25, 2), "unit": "ug/m3"})
        pub(f"{BASE_TOPIC}/external/atlas-airq/pm10", {"value": round(pm10, 2), "unit": "ug/m3"})
        pub(f"{BASE_TOPIC}/external/atlas-airq/no2",  {"value": round(no2, 2),  "unit": "ug/m3"})
        pub(f"{BASE_TOPIC}/external/atlas-airq/o3",   {"value": round(o3, 2),   "unit": "ug/m3"})
        time.sleep(1800)

# ── Dispositivo 7 — Network Health ───────────────────────────
def sim_network():
    log.info("▶ network-health iniciado (cada 1min)")
    while True:
        latency = clamp(abs(noise(45, 0.3)), 1, 500)
        throughput = clamp(noise(85, 0.1), 1, 1000)
        packet_loss = clamp(abs(noise(0.1, 1.0)), 0, 100)

        pub(f"{BASE_TOPIC}/external/network-health/latency_hf",  {"value": round(latency, 1),    "unit": "ms"})
        pub(f"{BASE_TOPIC}/external/network-health/throughput",  {"value": round(throughput, 2), "unit": "Mbps"})
        pub(f"{BASE_TOPIC}/external/network-health/packet_loss", {"value": round(packet_loss, 3),"unit": "%"})
        time.sleep(60)

# ── Dispositivo 8 — GPU Twin ─────────────────────────────────
def sim_gpu_twin():
    log.info("▶ gpu-twin iniciado (cada 2s)")
    time.sleep(10)  # espera a que gpu-0 tenga datos
    while True:
        predicted = state["room_temp"] + 44 * min(1.0, state["step"] / 30) + state["gpu_util"] * 0.04
        residual  = state["gpu_temp"] - predicted + random.gauss(0, 0.5)

        pub(f"{BASE_TOPIC}/twin/gpu-0/temperature_predicted", {"value": round(predicted, 2)})
        pub(f"{BASE_TOPIC}/twin/gpu-0/residual",              {"value": round(residual, 3)})
        time.sleep(2)

# ── Dispositivo 9 — Train Twin ────────────────────────────────
def sim_train_twin():
    log.info("▶ train-twin iniciado (cada 3s)")
    time.sleep(15)  # espera a que train-main tenga datos
    while True:
        s = max(1, state["step"])
        loss_pred = 1.0 + 3.0 * math.exp(-s / 800)
        residual  = state["loss"] - loss_pred
        anomaly   = clamp(abs(residual) / 1.5, 0, 1)

        pub(f"{BASE_TOPIC}/twin/main/loss_predicted", {"value": round(loss_pred, 6)})
        pub(f"{BASE_TOPIC}/twin/main/residual",       {"value": round(residual, 6)})
        pub(f"{BASE_TOPIC}/twin/main/anomaly_score",  {"value": round(anomaly, 4)})
        time.sleep(3)

# ── Dispositivo 10 — nanoGPT Baseline ────────────────────────
def sim_nanogpt():
    log.info("▶ nanogpt-baseline iniciado (replay CSV simulado)")
    # Datos del paper de Karpathy - curva de loss aproximada
    baseline_steps = list(range(0, 5001, 100))
    baseline_loss  = [4.5 * math.exp(-i / 1000) + 0.8 + random.gauss(0, 0.05) for i in baseline_steps]
    baseline_lr    = [3e-4 * max(0.01, 1 - i / 5000) for i in baseline_steps]

    idx = 0
    while True:
        if idx < len(baseline_steps):
            pub(f"{BASE_TOPIC}/replay/nanogpt-baseline/loss",          {"value": round(baseline_loss[idx], 6)})
            pub(f"{BASE_TOPIC}/replay/nanogpt-baseline/learning_rate", {"value": round(baseline_lr[idx], 8)})
            pub(f"{BASE_TOPIC}/replay/nanogpt-baseline/step",          {"value": baseline_steps[idx]})
            idx += 1
        else:
            idx = 0  # reinicia el replay
        time.sleep(5)

# ── Main ──────────────────────────────────────────────────────
DEVICES = {
    "gpu-0":           sim_gpu,
    "host-pc":         sim_host,
    "train-main":      sim_training,
    "dht22-room":      sim_dht22,
    "atlas-weather":   sim_atlas_weather,
    "atlas-airq":      sim_atlas_airq,
    "network-health":  sim_network,
    "gpu-twin":        sim_gpu_twin,
    "train-twin":      sim_train_twin,
    "nanogpt-baseline":sim_nanogpt,
}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SOPHIA-IoT Device Simulator")
    parser.add_argument("--host",   default="localhost", help="MQTT broker host")
    parser.add_argument("--port",   default=1883, type=int, help="MQTT broker port")
    parser.add_argument("--device", default="all", help=f"Dispositivo a simular: {', '.join(DEVICES)} o 'all'")
    args = parser.parse_args()

    MQTT_HOST = args.host
    MQTT_PORT = args.port

    log.info(f"Conectando a MQTT {MQTT_HOST}:{MQTT_PORT} ...")
    client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
    client.loop_start()
    time.sleep(2)
    log.info("✓ Conectado")

    if args.device == "all":
        selected = list(DEVICES.items())
    elif args.device in DEVICES:
        selected = [(args.device, DEVICES[args.device])]
    else:
        log.error(f"Dispositivo '{args.device}' no existe. Opciones: {', '.join(DEVICES)}")
        exit(1)

    threads = []
    for name, fn in selected:
        t = threading.Thread(target=fn, daemon=True, name=name)
        t.start()
        threads.append(t)
        time.sleep(0.2)

    log.info(f"✓ Simulando {len(threads)} dispositivos. Ctrl+C para detener.")
    try:
        while True:
            time.sleep(5)
            log.info(f"Step={state['step']} | Loss={state['loss']:.4f} | GPU_temp={state['gpu_temp']:.1f}°C | GPU_util={state['gpu_util']:.1f}%")
    except KeyboardInterrupt:
        log.info("Simulador detenido.")
        client.loop_stop()
