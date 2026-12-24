"""How sure a share of passed trials is."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Share:
    passed: int
    total: int

    def __str__(self) -> str:
        if not self.total:
            return "-"
        low, high = wilson_interval(self.passed, self.total)
        return f"{self.passed} of {self.total} ({low:.0%} to {high:.0%})"


def wilson_interval(passed: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Where the true share is, 95 times of 100."""
    if total <= 0 or not 0 <= passed <= total:
        raise ValueError(f"{passed} of {total} is not a share")
    p = passed / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)
