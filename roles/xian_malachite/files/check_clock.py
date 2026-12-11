"""Verify the validator host's UTC clock against Chrony's tracking report."""

import csv
import math
import subprocess


MAX_CLOCK_ERROR_SECONDS = 0.250
SYNCHRONIZED = {"Normal", "Insert second", "Delete second"}


def estimated_clock_error(report: str) -> float:
    (fields,) = csv.reader(report.splitlines())
    if len(fields) != 14:
        raise ValueError("unexpected chronyc tracking format")
    reference, _, stratum, _, correction, *_stats, delay, dispersion, _, leap = fields
    if reference in {"00000000", "7F7F0101"} or not 1 <= int(stratum) < 16:
        raise ValueError("Chrony has no external time source")
    if leap not in SYNCHRONIZED:
        raise ValueError("Chrony is not synchronized")

    offset, root_delay, root_dispersion = map(float, (correction, delay, dispersion))
    if not all(map(math.isfinite, (offset, root_delay, root_dispersion))) or root_dispersion < 0:
        raise ValueError("invalid Chrony clock uncertainty")
    # Chrony documents this bound for a correct reference clock. A negative
    # reported delay must never reduce the estimate.
    return abs(offset) + 0.5 * max(root_delay, 0) + root_dispersion


def main() -> None:
    try:
        result = subprocess.run(
            ["chronyc", "-n", "-c", "tracking"],
            check=True,
            capture_output=True,
            text=True,
            timeout=3,
        )
        error = estimated_clock_error(result.stdout)
    except (OSError, ValueError, csv.Error, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Validator clock check failed: {exc}") from exc

    if error > MAX_CLOCK_ERROR_SECONDS:
        raise SystemExit(
            f"Validator estimated clock error {error:.3f} seconds exceeds "
            f"the {MAX_CLOCK_ERROR_SECONDS:.3f} second limit"
        )
    print(f"Validator estimated clock error {error:.3f} seconds")


if __name__ == "__main__":
    main()
