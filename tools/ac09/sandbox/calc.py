"""固定の小さい計算（#128 の動作の確認の (f)）。最初の 200 個の素数と、その累積の和を、決まった形でファイルに書く。
同じ入力なら、どの CPU でも同じバイト列になる（整数だけを使う）。使い方：python calc.py <出力のファイル>"""
import sys


def primes(n: int) -> list[int]:
    out: list[int] = []
    k = 2
    while len(out) < n:
        if all(k % p for p in out if p * p <= k):
            out.append(k)
        k += 1
    return out


def lines(n: int = 200) -> list[str]:
    total = 0
    rows = []
    for i, p in enumerate(primes(n), 1):
        total += p
        rows.append(f"{i} {p} {total}")
    return rows


if __name__ == "__main__":
    with open(sys.argv[1], "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines()) + "\n")
