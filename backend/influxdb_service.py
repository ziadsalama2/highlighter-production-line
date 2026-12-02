"""InfluxDB writes for the highlighter production line."""

import argparse
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS


LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_URL = "http://localhost:8087"
DEFAULT_ORG = "SRH"
DEFAULT_BUCKET = "highlighter_production"


def _read_env_file(path: Path) -> Dict[str, str]:
    """Read simple KEY=VALUE entries without displaying their values."""
    values = {}
    if not path.is_file():
        return values

    with path.open("r", encoding="utf-8") as env_file:
        for line in env_file:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            values[key.strip()] = value.strip().strip("\"'")
    return values


class InfluxDBService:
    """Write timestamped machine and production events to InfluxDB."""

    def __init__(self, env_file: Optional[Path] = None) -> None:
        file_values = _read_env_file(env_file or PROJECT_ROOT / ".env")
        self.url = os.environ.get("INFLUXDB_URL") or file_values.get(
            "INFLUXDB_URL", DEFAULT_URL
        )
        self.org = os.environ.get("INFLUXDB_ORG") or file_values.get(
            "INFLUXDB_ORG", DEFAULT_ORG
        )
        self.bucket = os.environ.get("INFLUXDB_BUCKET") or file_values.get(
            "INFLUXDB_BUCKET", DEFAULT_BUCKET
        )
        token = os.environ.get("INFLUXDB_ADMIN_TOKEN") or file_values.get(
            "INFLUXDB_ADMIN_TOKEN"
        )

        self._client = None
        self._write_api = None
        if not token:
            LOGGER.error(
                "InfluxDB integration is disabled: INFLUXDB_ADMIN_TOKEN is missing."
            )
            return

        try:
            self._client = InfluxDBClient(
                url=self.url,
                token=token,
                org=self.org,
                timeout=3000,
            )
            self._write_api = self._client.write_api(write_options=SYNCHRONOUS)
        except Exception:
            LOGGER.exception("Could not initialize the InfluxDB client.")
            self._client = None
            self._write_api = None

    @property
    def is_configured(self) -> bool:
        """Return whether a client is available for database operations."""
        return self._client is not None and self._write_api is not None

    def write_machine_snapshot(
        self,
        *,
        machine_state: str,
        temperature_c: float,
        total_produced: int,
        accepted_highlighters: int,
        defective_highlighters: int,
        current_station: str,
        defect_reason: Optional[str] = None,
        machine_fault_message: Optional[str] = None,
    ) -> bool:
        """Write the current machine and production values as one point."""
        point = (
            Point("production_line")
            .field("machine_state", machine_state)
            .field("temperature_c", float(temperature_c))
            .field("total_highlighters_produced", int(total_produced))
            .field("accepted_highlighters", int(accepted_highlighters))
            .field("defective_highlighters", int(defective_highlighters))
            .field("current_station", current_station)
            .time(datetime.now(timezone.utc), WritePrecision.NS)
        )
        if defect_reason:
            point.field("defect_reason", defect_reason)
        if machine_fault_message:
            point.field("machine_fault_message", machine_fault_message)
        return self._write(point, "production_line")

    def test_connection_and_write(self) -> bool:
        """Check server health and write one explicit connection-test point."""
        if not self.is_configured:
            LOGGER.error("InfluxDB connection test cannot run without configuration.")
            return False

        try:
            health = self._client.health()
            if health.status != "pass":
                LOGGER.error("InfluxDB health check returned status %s.", health.status)
                return False

            point = (
                Point("connection_test")
                .tag("source", "manual")
                .field("test", True)
                .field("message", "Python InfluxDB connection test")
                .time(datetime.now(timezone.utc), WritePrecision.NS)
            )
            if not self._write(point, "connection_test"):
                return False
            LOGGER.info("InfluxDB health check passed and test point was written.")
            return True
        except Exception:
            LOGGER.exception("InfluxDB connection test failed.")
            return False

    def close(self) -> None:
        """Close the underlying client when used by the standalone test."""
        if self._client is not None:
            self._client.close()

    def _write(self, point: Point, measurement: str) -> bool:
        if not self.is_configured:
            return False
        try:
            self._write_api.write(bucket=self.bucket, org=self.org, record=point)
            return True
        except Exception:
            LOGGER.exception("InfluxDB write failed for measurement '%s'.", measurement)
            return False


def main() -> int:
    """Run the non-destructive connection test on explicit request."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--test-connection",
        action="store_true",
        help="check InfluxDB and write one connection_test measurement",
    )
    args = parser.parse_args()
    if not args.test_connection:
        parser.error("use --test-connection to write the test measurement")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    service = InfluxDBService()
    try:
        return 0 if service.test_connection_and_write() else 1
    finally:
        service.close()


if __name__ == "__main__":
    raise SystemExit(main())
