# Benchmark workload: claude_structs -- Python mirror of
# claude_structs.onx (independent benchmark load). Args: n seed.
# Not run by the suite by default (full size would dominate it);
# kept for correctness spot-checks at small n.
import sys


class Particle:
    def __init__(self, name, x, y, vx, vy):
        self.name = name
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy


def run(n, seed):
    pts = []
    i = 0
    while i < 2000:
        pts.append(Particle("particle", i + seed, i * 2,
                            (i % 7) + 1, (i % 5) + 1))
        i += 1
    p = 0
    while p < n:
        j = 0
        while j < 2000:
            pts[j].x = pts[j].x + pts[j].vx
            pts[j].y = pts[j].y + pts[j].vy
            if pts[j].x > 10000:
                pts[j].vx = -pts[j].vx
            if pts[j].x < 0:
                pts[j].vx = -pts[j].vx
            j += 1
        m = (p * 17 + seed) % 2000
        pts[m] = Particle("reborn", p % 1000, pts[m].y,
                          (p % 7) + 1, pts[m].vy)
        p += 1
    total = 0
    chars = 0
    for pt in pts:
        total += pt.x + pt.y + pt.vx + pt.vy
        chars += len(pt.name)
    print(str(total) + " " + str(chars))


if __name__ == "__main__":
    run(int(sys.argv[1]), int(sys.argv[2]))
