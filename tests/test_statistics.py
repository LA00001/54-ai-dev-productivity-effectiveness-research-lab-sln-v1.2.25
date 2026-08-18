import unittest

from ai_productivity_effectiveness_lab.statistics import (
    bootstrap_difference_ci,
    cuped_adjust,
    permutation_test,
    power_mde,
    srm_test,
    variance,
)


class StatisticsTests(unittest.TestCase):
    def test_bootstrap_detects_clear_negative_effect(self):
        c = [100 + (i % 7) for i in range(100)]
        t = [80 + (i % 7) for i in range(100)]
        ci = bootstrap_difference_ci(c, t, 500, seed=1)
        self.assertLess(ci["high"], 0)
        self.assertLess(permutation_test(c, t, 500, seed=2), 0.01)

    def test_cuped_can_reduce_variance(self):
        x = [float(i) for i in range(1, 101)]
        y = [2.5 * i + (i % 5) for i in x]
        adjusted, theta, reduction = cuped_adjust(y, x)
        self.assertGreater(theta, 2.0)
        self.assertGreater(reduction, 90)
        self.assertLess(variance(adjusted), variance(y))

    def test_srm(self):
        self.assertFalse(srm_test(500, 500)["alert"])
        self.assertTrue(srm_test(800, 200)["alert"])

    def test_power_mde_decreases_with_sample(self):
        small = power_mde(20, 100)["mde_absolute"]
        large = power_mde(20, 1000)["mde_absolute"]
        self.assertLess(large, small)
