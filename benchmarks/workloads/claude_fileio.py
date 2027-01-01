# Benchmark workload: claude_fileio -- Python mirror of
# claude_fileio.onx (independent benchmark load). Args: n seed path.
# Not run by the suite by default (full size would dominate it);
# kept for correctness spot-checks at small n.
import sys


def run(n, seed, path):
    total = 0
    size = 0
    r = 0
    while r < 20:
        lines = []
        i = 0
        while i < n:
            lines.append("k" + str(i) + ","
                         + str((i * 31 + r + seed) % 1000))
            i += 1
        with open(path, "w", encoding="utf-8") as fh:
            size += fh.write("\n".join(lines) + "\n")
        a = 0
        while a < 50:
            with open(path, "a", encoding="utf-8") as fh:
                size += fh.write("a," + str(a * r + seed) + "\n")
            a += 1
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        for line in text.split("\n"):
            if len(line) > 0:
                parts = line.split(",")
                total += int(parts[1])
        r += 1
    print(str(total) + " " + str(size))


if __name__ == "__main__":
    run(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
