"""calc.py の試験（#128 の動作の確認の (e)）。値を照らす（自明に通る形にしない）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import calc  # noqa: E402


class CalcTest(unittest.TestCase):
    def test_first_primes(self):
        self.assertEqual(calc.primes(10), [2, 3, 5, 7, 11, 13, 17, 19, 23, 29])

    def test_200th_prime_and_sum(self):
        rows = calc.lines()
        self.assertEqual(len(rows), 200)
        self.assertEqual(rows[-1], "200 1223 111587")

    def test_no_composite(self):
        for p in calc.primes(200):
            self.assertFalse(any(p % d == 0 for d in range(2, int(p ** 0.5) + 1)), p)


if __name__ == "__main__":
    unittest.main()
