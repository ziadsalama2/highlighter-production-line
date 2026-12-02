"""Basic simulation of a four-station highlighter production line."""

import random
from dataclasses import dataclass, field
from math import isfinite
from time import sleep
from typing import Callable, List, Optional


STOPPED = "STOPPED"
RUNNING = "RUNNING"
FAULTED = "FAULTED"
MAX_TEMPERATURE_C = 80.0


class MachineController:
    """Track machine state separately from defects in individual products."""

    def __init__(self) -> None:
        self.state = STOPPED
        self.temperature_c = 25.0
        self.current_station: Optional[str] = None
        self.latest_error: Optional[str] = None

    def start(self) -> None:
        """Start the machine unless it is faulted."""
        if self.state == FAULTED:
            raise RuntimeError(
                self.latest_error or "Reset the machine before starting it."
            )
        if self.state != STOPPED:
            raise RuntimeError("The machine is already running.")
        self.state = RUNNING
        self.latest_error = None

    def stop(self) -> None:
        """Stop a running machine."""
        if self.state != RUNNING:
            raise RuntimeError("Only a running machine can be stopped.")
        self.state = STOPPED
        self.current_station = None

    def reset(self) -> None:
        """Clear a fault and return the machine to its stopped state."""
        self.state = STOPPED
        self.temperature_c = 25.0
        self.current_station = None
        self.latest_error = None

    def set_temperature(self, temperature_c: float) -> None:
        """Update the simulated temperature and fault above the safe limit."""
        if not isinstance(temperature_c, (int, float)) or not isfinite(
            temperature_c
        ):
            raise ValueError("temperature must be a finite number")

        self.temperature_c = float(temperature_c)
        if self.temperature_c > MAX_TEMPERATURE_C and self.state != FAULTED:
            self.state = FAULTED
            station = self.current_station or "No station"
            self.latest_error = (
                "Overheating at {}: {:.1f} C exceeds {:.1f} C.".format(
                    station, self.temperature_c, MAX_TEMPERATURE_C
                )
            )


machine = MachineController()


def start() -> None:
    """Start the shared production machine for HMI or simulation callers."""
    machine.start()


def stop() -> None:
    """Stop the shared production machine."""
    machine.stop()


def reset() -> None:
    """Reset the shared machine, clearing any active fault."""
    machine.reset()


def set_temperature(temperature_c: float) -> None:
    """Set the shared machine's simulated temperature."""
    machine.set_temperature(temperature_c)


@dataclass(frozen=True)
class Station:
    """A manufacturing station and its defect chance."""

    name: str
    defect_probability: float
    defect_reason: str


STATIONS = (
    Station("Station 1: Barrel preparation", 0.03, "Cracked barrel"),
    Station("Station 2: Ink reservoir insertion", 0.05, "Low ink level"),
    Station("Station 3: Felt tip installation", 0.04, "Misaligned felt tip"),
    Station("Station 4: Cap installation", 0.02, "Missing cap"),
)


@dataclass(frozen=True)
class Defect:
    """A defect found on a highlighter."""

    station: str
    reason: str


@dataclass
class Highlighter:
    """The result and any defects recorded for one highlighter."""

    highlighter_id: int
    defects: List[Defect] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "REJECTED" if self.defects else "ACCEPTED"

    def to_dict(self) -> dict:
        """Return plain data suitable for a later HMI or database connection."""
        return {
            "highlighter_id": self.highlighter_id,
            "status": self.status,
            "defects": [
                {"station": defect.station, "reason": defect.reason}
                for defect in self.defects
            ],
        }


@dataclass
class ProductionSummary:
    """Batch results and production counters."""

    highlighters: List[Highlighter] = field(default_factory=list)
    total_produced: int = 0
    accepted_highlighters: int = 0
    defective_highlighters: int = 0

    def to_dict(self) -> dict:
        """Return the batch in a format that can be serialized later."""
        return {
            "total_produced": self.total_produced,
            "accepted_highlighters": self.accepted_highlighters,
            "defective_highlighters": self.defective_highlighters,
            "highlighters": [
                highlighter.to_dict() for highlighter in self.highlighters
            ],
        }


def simulate_highlighter(
    highlighter_id: int,
    rng: random.Random,
    controller: MachineController = machine,
    station_delay_seconds: float = 0.0,
    station_callback: Optional[Callable[[str], None]] = None,
) -> Highlighter:
    """Pass one highlighter through every station and record each defect."""
    if not isinstance(station_delay_seconds, (int, float)) or not isfinite(
        station_delay_seconds
    ) or station_delay_seconds < 0:
        raise ValueError("station_delay_seconds must be a non-negative number")
    if controller.state != RUNNING:
        raise RuntimeError(
            "Production requires a running machine; current state is {}.".format(
                controller.state
            )
        )

    highlighter = Highlighter(highlighter_id=highlighter_id)
    print("Highlighter #{}:".format(highlighter_id))

    # Do not stop at the first defect; every highlighter visits every station.
    for station in STATIONS:
        if controller.state != RUNNING:
            raise RuntimeError(
                "Production stopped at {} because the machine is {}.".format(
                    station.name, controller.state
                )
            )
        controller.current_station = station.name
        if station_callback is not None:
            station_callback(station.name)
        if rng.random() < station.defect_probability:
            highlighter.defects.append(
                Defect(station=station.name, reason=station.defect_reason)
            )
            print("  {}: DEFECT - {}".format(station.name, station.defect_reason))
        else:
            print("  {}: PASS".format(station.name))
        if station_delay_seconds:
            sleep(station_delay_seconds)

    controller.current_station = None
    print_highlighter_result(highlighter)
    return highlighter


def print_highlighter_result(highlighter: Highlighter) -> None:
    """Display the final status and all reasons for rejecting an item."""
    print("  Final status: {}".format(highlighter.status))
    if highlighter.defects:
        reasons = [
            "{} ({})".format(defect.reason, defect.station)
            for defect in highlighter.defects
        ]
        print("  Defects: {}".format("; ".join(reasons)))
    else:
        print("  Defects: None")


def print_production_summary(summary: ProductionSummary) -> None:
    """Display the final counts for the batch."""
    print("\nProduction summary")
    print("------------------")
    print("Total highlighters produced: {}".format(summary.total_produced))
    print("Accepted highlighters: {}".format(summary.accepted_highlighters))
    print("Defective highlighters: {}".format(summary.defective_highlighters))


def run_simulation(
    quantity: int = 20,
    seed: Optional[int] = None,
    controller: MachineController = machine,
) -> ProductionSummary:
    """Run a batch, optionally using a seed to make results repeatable."""
    if quantity < 0:
        raise ValueError("quantity cannot be negative")
    if controller.state != RUNNING:
        raise RuntimeError(
            "Production requires a running machine; current state is {}.".format(
                controller.state
            )
        )

    rng = random.Random(seed)
    summary = ProductionSummary()

    for highlighter_id in range(1, quantity + 1):
        print()
        highlighter = simulate_highlighter(highlighter_id, rng, controller)
        summary.highlighters.append(highlighter)
        summary.total_produced += 1
        if highlighter.status == "ACCEPTED":
            summary.accepted_highlighters += 1
        else:
            summary.defective_highlighters += 1

    print_production_summary(summary)
    return summary


def main() -> None:
    """Demonstrate machine controls, then run the default production batch."""
    print("Machine control demonstration")
    start()
    print("Start: {}".format(machine.state))
    stop()
    print("Stop: {}".format(machine.state))
    start()
    set_temperature(85.0)
    print("Fault: {} - {}".format(machine.state, machine.latest_error))
    reset()
    print("Reset: {}".format(machine.state))

    # Production is only allowed after the machine has been started.
    start()
    run_simulation()
    stop()


if __name__ == "__main__":
    main()
