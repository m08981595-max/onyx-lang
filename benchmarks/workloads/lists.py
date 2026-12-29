# Benchmark workload: lists -- Python mirror of lists.onx.
# Same algorithm, same printed result.


def lists_work(n):
    xs = []
    x = 1
    i = 0
    while i < n:
        x = (x * 1103515245 + 12345) % 100000
        xs.append(x)
        i += 1
    xs.sort()
    xs.reverse()
    total = 0
    for v in xs:
        total += v % 97
    ys = xs.copy()
    for v in ys:
        total += v % 89
    return total


print(lists_work(5000000))
