"""Reproducible synthetic calibration of the actual paired-campaign decision bounds.

The simulation assumes independent campaign blocks. It cannot detect tracking or targeting bias.
"""

import math
import random
import unittest

from campaign_mcp.discovery import bounds


def wilson_upper(count, n):
    z = 1.6448536269514722
    p = count / n
    return (p + z * z / (2 * n) + z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / (1 + z * z / n)


def simulate(scenario, trials=10000):
    rng = random.Random(914)
    positives = 0
    shortlist = 5 if scenario == "multiple" else 1
    for _ in range(trials):
        for _ in range(shortlist):
            pairs = []
            for _ in range(20):
                if scenario == "outliers":
                    a, b = rng.lognormvariate(1, 1.5), rng.lognormvariate(1, 1.5)
                else:
                    a, b = 2 + rng.random(), 2 + rng.random()
                if scenario == "repeatable_gain":
                    a += 1
                pairs.append((a, b))
            result = bounds(pairs, 2 * shortlist)
            if result is not None and result[0] > (0.2 if scenario == "repeatable_gain" else 0) and result[1] > 1:
                positives += 1
                break
    return positives, wilson_upper(positives, trials)


class Calibration(unittest.TestCase):
    def test_null_and_power(self):
        for scenario in ("equal", "outliers", "multiple", "repeatable_gain"):
            with self.subTest(scenario=scenario):
                count, upper = simulate(scenario)
                print(f"{scenario} {count}/10000 recommended by bounds, upper rate {upper:.4%}")
                if scenario == "repeatable_gain":
                    self.assertGreater(count, 9000)
                else:
                    self.assertLess(upper, 0.05)
