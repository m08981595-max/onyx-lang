# Benchmark workload: allocation -- Python mirror of allocation.onx.
# Same algorithm, same printed result.


def allocation_work(rounds):
    total = 0
    i = 0
    while i < rounds:
        xs = [i, i + 1, i + 2, i + 3, i + 4, i + 5, i + 6, i + 7]
        label = "item-" + str(i % 1000)
        total += xs[3] + len(label)
        i += 1
    return total


print(allocation_work(2000000))
