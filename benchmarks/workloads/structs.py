# Benchmark workload: structs -- Python mirror of structs.onx.
# Same algorithm, same printed result. Plain class (no __slots__).


class Particle:
    def __init__(self, name, x, y, vx, vy):
        self.name = name
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy


def structs_work(n, passes):
    pts = []
    i = 0
    while i < n:
        pts.append(Particle("particle", i, i * 2, (i % 7) + 1, (i % 5) + 1))
        i += 1
    p = 0
    while p < passes:
        j = 0
        while j < n:
            pts[j].x = pts[j].x + pts[j].vx
            pts[j].y = pts[j].y + pts[j].vy
            j += 1
        p += 1
    total = 0
    for pt in pts:
        total += pt.x + pt.y
    return total


print(structs_work(2000, 20000))
