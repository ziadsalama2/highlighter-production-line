"""Flask web HMI for the highlighter production line simulation."""

import random
import sys
import threading
import time
from pathlib import Path

from flask import Flask, jsonify, render_template, request


# Add the project root so this file also works when run from the frontend folder.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend import production_line
from backend.influxdb_service import InfluxDBService


app = Flask(__name__)

PRODUCTION_INTERVAL_SECONDS = 1.5
STATION_DELAY_SECONDS = 0.35

# Reset the shared controller so a newly started HMI always begins stopped.
production_line.reset()

machine = production_line.machine
influx_service = InfluxDBService()
machine_lock = threading.RLock()
thread_lock = threading.Lock()
production_active = threading.Event()
worker_thread = None
rng = random.Random()

production_totals = {
    "total_produced": 0,
    "accepted_highlighters": 0,
    "defective_highlighters": 0,
    "next_highlighter_id": 1,
    "latest_defect": None,
}


def _record_influx_snapshot(
    defect_reason=None,
    machine_fault_message=None,
) -> None:
    """Persist an event snapshot without allowing database errors to stop HMI."""
    influx_service.write_machine_snapshot(
        machine_state=machine.state,
        temperature_c=machine.temperature_c,
        total_produced=production_totals["total_produced"],
        accepted_highlighters=production_totals["accepted_highlighters"],
        defective_highlighters=production_totals["defective_highlighters"],
        current_station=machine.current_station or "Idle",
        defect_reason=defect_reason,
        machine_fault_message=machine_fault_message,
    )


# Persist the stopped startup state as an event, not during status polling.
_record_influx_snapshot()


def _production_worker() -> None:
    """Produce one item at a time while the controller is running."""
    while True:
        production_active.wait()
        time.sleep(PRODUCTION_INTERVAL_SECONDS)

        if not production_active.is_set():
            continue

        # Keep each item's station sequence together if a control request arrives.
        with machine_lock:
            if machine.state != production_line.RUNNING:
                production_active.clear()
                continue

            highlighter_id = production_totals["next_highlighter_id"]

            def record_station(_station_name: str) -> None:
                _record_influx_snapshot()

            result = production_line.simulate_highlighter(
                highlighter_id,
                rng,
                controller=machine,
                station_delay_seconds=STATION_DELAY_SECONDS,
                station_callback=record_station,
            )

            production_totals["next_highlighter_id"] += 1
            production_totals["total_produced"] += 1
            if result.status == "ACCEPTED":
                production_totals["accepted_highlighters"] += 1
            else:
                production_totals["defective_highlighters"] += 1
                reasons = [
                    "{} ({})".format(defect.reason, defect.station)
                    for defect in result.defects
                ]
                production_totals["latest_defect"] = (
                    "Highlighter #{}: {}".format(
                        highlighter_id, "; ".join(reasons)
                    )
                )
            defect_reason = (
                "; ".join(
                    "{}: {}".format(defect.station, defect.reason)
                    for defect in result.defects
                )
                if result.defects
                else None
            )
            _record_influx_snapshot(defect_reason=defect_reason)


def _ensure_worker_started() -> None:
    """Start the single background worker once, even after repeated Start clicks."""
    global worker_thread
    with thread_lock:
        if worker_thread is None or not worker_thread.is_alive():
            worker_thread = threading.Thread(
                target=_production_worker,
                name="highlighter-production-worker",
                daemon=True,
            )
            worker_thread.start()


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/status")
def status():
    """Return the current machine state and production counters."""
    if machine.latest_error:
        latest_message = machine.latest_error
        latest_message_type = "fault"
    elif production_totals["latest_defect"]:
        latest_message = production_totals["latest_defect"]
        latest_message_type = "defect"
    else:
        latest_message = "No defects or machine faults recorded."
        latest_message_type = "none"

    return jsonify(
        {
            "state": machine.state,
            "current_station": machine.current_station or "Idle",
            "total_produced": production_totals["total_produced"],
            "accepted_highlighters": production_totals[
                "accepted_highlighters"
            ],
            "defective_highlighters": production_totals[
                "defective_highlighters"
            ],
            "temperature_c": machine.temperature_c,
            "latest_message": latest_message,
            "latest_message_type": latest_message_type,
        }
    )


@app.post("/api/start")
def start_machine():
    """Start production and ensure the one worker is running."""
    with machine_lock:
        if machine.state == production_line.STOPPED:
            production_line.start()
            _record_influx_snapshot()
        elif machine.state == production_line.FAULTED:
            return jsonify({"error": machine.latest_error}), 409

        _ensure_worker_started()
        production_active.set()

    return jsonify({"state": machine.state})


@app.post("/api/stop")
def stop_machine():
    """Stop production without clearing any recorded product defects."""
    with machine_lock:
        production_active.clear()
        if machine.state == production_line.RUNNING:
            production_line.stop()
            _record_influx_snapshot()
    return jsonify({"state": machine.state})


@app.post("/api/reset")
def reset_machine():
    """Clear a machine fault and return the controller to STOPPED."""
    with machine_lock:
        production_active.clear()
        state_changed = machine.state != production_line.STOPPED
        temperature_changed = machine.temperature_c != 25.0
        fault_message = machine.latest_error
        production_line.reset()
        if state_changed or temperature_changed or fault_message:
            _record_influx_snapshot()
    return jsonify({"state": machine.state})


@app.post("/api/temperature")
def set_temperature():
    """Set a simulated temperature; values above 80 C fault the machine."""
    data = request.get_json(silent=True) or {}
    try:
        temperature_c = float(data["temperature_c"])
        with machine_lock:
            previous_temperature = machine.temperature_c
            previous_state = machine.state
            production_line.set_temperature(temperature_c)
            if machine.state == production_line.FAULTED:
                production_active.clear()
            if (
                machine.temperature_c != previous_temperature
                or machine.state != previous_state
            ):
                _record_influx_snapshot(
                    machine_fault_message=machine.latest_error
                )
    except (KeyError, TypeError, ValueError) as error:
        return jsonify({"error": str(error)}), 400

    return jsonify({"state": machine.state, "temperature_c": machine.temperature_c})


if __name__ == "__main__":
    # Disable the reloader so it cannot start a second production worker.
    app.run(host="127.0.0.1", port=5000, use_reloader=False)
