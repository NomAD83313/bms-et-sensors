"""Host tests for the XIAO ESP32-C6 rail estimator (rail_motion.h).

The header is compiled with the host C++ compiler and driven with
`time_ms x_mg y_mg z_mg` lines, the same values the firmware trace prints.
The rail runs along the BMA400 Y axis.
"""

import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_HEADER_DIR = Path(__file__).resolve().parents[1] / "nodes/xiaoEsp32C6/matter-wifi-node/main"
_CXX = shutil.which("g++") or shutil.which("c++") or shutil.which("clang++")

_DRIVER = r"""
#include "rail_motion.h"
#include <cstdio>

int main()
{
    static const char *names[] = {"UNKNOWN", "STOP", "LEFT", "RIGHT"};
    RailMotion motion{1};
    RailState previous = motion.state;
    long long time_ms;
    float acceleration_mg[3];
    while (std::scanf("%lld %f %f %f", &time_ms, &acceleration_mg[0], &acceleration_mg[1], &acceleration_mg[2]) == 4) {
        motion.sample(acceleration_mg, time_ms);
        if (motion.state != previous) {
            previous = motion.state;
            std::printf("%lld %lld %s\n", time_ms, static_cast<long long>(motion.transition_ms),
                        names[static_cast<int>(previous)]);
        }
    }
}
"""

# Gravity on a slightly tilted carriage.
_GRAVITY_MG = (8.0, -35.0, 1000.0)
_REST_NOISE_MG = 1.5
_ROLLING_NOISE_MG = 8.0


def _profile(segments, seed=7):
    """Build 100 Hz samples from (duration_s, rail_mg, vibrating) segments."""
    rng = random.Random(seed)
    samples = []
    time_ms = 1000
    for duration_s, rail_mg, vibrating in segments:
        noise = _ROLLING_NOISE_MG if vibrating else _REST_NOISE_MG
        for _ in range(round(duration_s * 100)):
            time_ms += 10
            x, y, z = (g + rng.gauss(0.0, noise) for g in _GRAVITY_MG)
            samples.append((time_ms, x, y + rail_mg, z))
    return samples


def _move(direction, cruise_s, accel_mg=60.0):
    return [
        (2.0, 0.0, False),
        (0.3, accel_mg * direction, True),
        (cruise_s, 0.0, True),
        (0.3, -accel_mg * direction, True),
        (3.0, 0.0, False),
    ]


@unittest.skipUnless(_CXX, "Requires a host C++ compiler")
class RailMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        source = Path(cls._tmp.name) / "driver.cpp"
        source.write_text(_DRIVER)
        cls._binary = Path(cls._tmp.name) / "driver"
        subprocess.run(
            [_CXX, "-std=c++17", "-O1", "-Wall", "-Werror", "-I", str(_HEADER_DIR), str(source), "-o", str(cls._binary)],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _transitions(self, samples):
        stdin = "".join(f"{t} {x:.2f} {y:.2f} {z:.2f}\n" for t, x, y, z in samples)
        result = subprocess.run([str(self._binary)], input=stdin, capture_output=True, text=True, check=True)
        # (reported_at_ms, transition_ms, state) per change.
        return [(int(now), int(at), name) for now, at, name in (line.split() for line in result.stdout.splitlines())]

    def _states(self, samples):
        return [name for _, _, name in self._transitions(samples)]

    def test_moves_keep_direction_until_vibration_stops(self):
        for direction, name in ((1, "RIGHT"), (-1, "LEFT")):
            for cruise_s in (0.5, 4.0, 20.0):
                with self.subTest(direction=name, cruise_s=cruise_s):
                    self.assertEqual(self._states(_profile(_move(direction, cruise_s))), ["STOP", name, "STOP"])

    def test_transition_times(self):
        transitions = self._transitions(_profile(_move(1, 2.0)))
        start_ms, stop_ms = 3000, 5600  # Motion starts after 2 s and vibration ends after 4.6 s.
        self.assertLessEqual(abs(transitions[1][1] - start_ms), 50)
        self.assertLessEqual(abs(transitions[2][1] - stop_ms), 100)

    def test_stop_is_reported_quickly(self):
        transitions = self._transitions(_profile(_move(1, 2.0)))
        vibration_end_ms = 5600
        self.assertEqual(transitions[2][2], "STOP")
        self.assertLessEqual(transitions[2][0] - vibration_end_ms, 300)

    def test_short_vibration_lull_keeps_direction(self):
        samples = _profile([(2.0, 0.0, False), (0.3, 60.0, True), (1.0, 0.0, True), (0.1, 0.0, False),
                            (1.0, 0.0, True), (0.3, -60.0, True), (2.0, 0.0, False)])
        self.assertEqual(self._states(samples), ["STOP", "RIGHT", "STOP"])

    def test_long_vibration_lull_resumes_direction(self):
        for direction, name in ((1, "RIGHT"), (-1, "LEFT")):
            with self.subTest(direction=name):
                samples = _profile([(2.0, 0.0, False), (0.3, 60.0 * direction, True), (1.0, 0.0, True),
                                    (0.4, 0.0, False), (1.0, 0.0, True), (0.3, -60.0 * direction, True),
                                    (2.0, 0.0, False)])
                self.assertEqual(self._states(samples), ["STOP", name, "STOP", name, "STOP"])

    def test_reversal_after_short_stop(self):
        samples = _profile([(2.0, 0.0, False), (0.3, 60.0, True), (1.0, 0.0, True), (0.3, -60.0, True),
                            (0.4, 0.0, False), (0.3, -60.0, True), (1.0, 0.0, True), (0.3, 60.0, True),
                            (2.0, 0.0, False)])
        self.assertEqual(self._states(samples), ["STOP", "RIGHT", "STOP", "LEFT", "STOP"])

    def test_soft_start_is_detected(self):
        samples = _profile([(2.0, 0.0, False), (0.6, 20.0, True), (1.0, 0.0, True), (0.6, -20.0, True), (2.0, 0.0, False)])
        self.assertEqual(self._states(samples), ["STOP", "RIGHT", "STOP"])

    def test_still_sensor_stays_stopped(self):
        self.assertEqual(self._states(_profile([(30.0, 0.0, False)])), ["STOP"])

    def test_tilt_change_without_vibration_is_not_motion(self):
        for tilt_mg in (25.0, -25.0, 80.0):
            with self.subTest(tilt_mg=tilt_mg):
                samples = _profile([(2.0, 0.0, False), (10.0, tilt_mg, False)])
                self.assertEqual(self._states(samples), ["STOP"])

    def test_vibration_without_rail_acceleration_is_not_motion(self):
        samples = _profile([(2.0, 0.0, False), (0.05, 0.0, True), (2.0, 0.0, False), (1.0, 0.0, True), (2.0, 0.0, False)])
        self.assertEqual(self._states(samples), ["STOP"])

    def test_recalibrates_after_stop_on_new_tilt(self):
        # The carriage stops where the rail is tilted, then moves back.
        samples = _profile(
            [
                (2.0, 0.0, False),
                (0.3, 60.0, True),
                (1.0, 0.0, True),
                (0.3, -60.0, True),
                (2.0, 20.0, False),
                (0.3, -40.0, True),
                (1.0, 20.0, True),
                (0.3, 80.0, True),
                (2.0, 20.0, False),
            ]
        )
        self.assertEqual(self._states(samples), ["STOP", "RIGHT", "STOP", "LEFT", "STOP"])


    def test_fast_reversal_without_stop(self):
        # Braking runs straight into acceleration the other way, and the
        # carriage keeps vibrating.
        for direction, first, second in ((1, "RIGHT", "LEFT"), (-1, "LEFT", "RIGHT")):
            with self.subTest(first=first):
                samples = _profile([(2.0, 0.0, False), (0.3, 60.0 * direction, True), (1.0, 0.0, True),
                                    (0.6, -60.0 * direction, True), (1.5, 0.0, True),
                                    (0.3, 60.0 * direction, True), (2.0, 0.0, False)])
                transitions = self._transitions(samples)
                self.assertEqual([name for _, _, name in transitions], ["STOP", first, second, "STOP"])
                # Zero speed is reached 0.3 s into the opposing push at 4.3 s.
                self.assertLessEqual(abs(transitions[2][1] - 4600), 60)

    def test_reversal_with_short_lull_between_pushes(self):
        samples = _profile([(2.0, 0.0, False), (0.3, 60.0, True), (1.0, 0.0, True), (0.3, -60.0, True),
                            (0.08, 0.0, True), (0.3, -60.0, True), (1.0, 0.0, True), (0.3, 60.0, True),
                            (2.0, 0.0, False)])
        self.assertEqual(self._states(samples), ["STOP", "RIGHT", "LEFT", "STOP"])

    def test_hard_brake_after_slow_start_is_not_a_reversal(self):
        # Acceleration below the motion gate is lost after the start window,
        # so the brake overshoots the speed estimate, but the vibration stops.
        samples = _profile([(2.0, 0.0, False), (0.3, 30.0, True), (1.5, 8.0, True), (1.0, 0.0, True),
                            (0.4, -60.0, True), (2.0, 0.0, False)])
        self.assertEqual(self._states(samples), ["STOP", "RIGHT", "STOP"])

    def test_partial_slowdown_keeps_direction(self):
        samples = _profile([(2.0, 0.0, False), (0.3, 60.0, True), (1.0, 0.0, True), (0.15, -60.0, True),
                            (1.0, 0.0, True), (0.15, -60.0, True), (2.0, 0.0, False)])
        self.assertEqual(self._states(samples), ["STOP", "RIGHT", "STOP"])

    def test_recorded_back_and_forth_reverses_each_swing(self):
        # Hand-held XIAO trace (2026-12-01), `time_ms x y z` with capture
        # dropouts filled by linear interpolation. Rest, then about six
        # direction swings within three seconds, then rest.
        fixture = Path(__file__).resolve().parent / "fixtures/xiao_rail_fast_reversal.txt"
        samples = [tuple(float(v) for v in line.split()) for line in fixture.read_text().splitlines()]
        samples = [(int(t), x, y, z) for t, x, y, z in samples]
        transitions = self._transitions(samples)
        self.assertEqual(
            [name for _, _, name in transitions],
            ["STOP", "RIGHT", "LEFT", "RIGHT", "LEFT", "RIGHT", "LEFT", "STOP"],
        )
        # Each reversal is reported within 150 ms of its zero-speed time.
        for reported_ms, at_ms, name in transitions[2:-1]:
            self.assertLessEqual(reported_ms - at_ms, 150, name)

if __name__ == "__main__":
    unittest.main()
