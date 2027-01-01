# Benchmark workload: claude_mixed -- Python mirror of
# claude_mixed.onx (independent benchmark load). Args: n seed path.
# Not run by the suite by default (full size would dominate it);
# kept for correctness spot-checks at small n.
import sys


class Item:
    def __init__(self, id, cat, qty, price, name):
        self.id = id
        self.cat = cat
        self.qty = qty
        self.price = price
        self.name = name


def run(n, seed, path):
    grand = 0
    r = 0
    while r < 5:
        lines = []
        x = seed + r
        i = 0
        while i < n:
            x = (x * 1103515245 + 12345) % 2147483648
            lines.append(str(i) + "," + str(x % 8) + ","
                         + str((x // 8) % 50) + ","
                         + str((x // 400) % 1000) + ",sku-"
                         + str(x % 10000) + "-a" + str(x % 13))
            i += 1
        with open(path, "w", encoding="utf-8") as fh:
            grand += fh.write("\n".join(lines) + "\n")
        items = []
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        for line in text.split("\n"):
            if len(line) > 0:
                f = line.split(",")
                items.append(Item(int(f[0]), int(f[1]), int(f[2]),
                                  int(f[3]), f[4]))
        totals = [0, 0, 0, 0, 0, 0, 0, 0]
        values = []
        hits = 0
        j = 0
        while j < len(items):
            if items[j].qty < 5:
                items[j].qty = items[j].qty + 20
            value = items[j].qty * items[j].price
            totals[items[j].cat] = totals[items[j].cat] + value
            values.append(value)
            if "A7" in items[j].name.upper():
                hits += 1
            grand += items[j].id % 7
            j += 1
        values.sort()
        values.reverse()
        out = "round " + str(r) + " hits " + str(hits)
        c = 0
        while c < 8:
            out = out + " " + str(totals[c])
            grand += totals[c] % 1000003
            c += 1
        t = 0
        while t < 10:
            if t < len(values):
                out = out + " " + str(values[t])
            t += 1
        print(out)
        r += 1
    print(str(grand))


if __name__ == "__main__":
    run(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
