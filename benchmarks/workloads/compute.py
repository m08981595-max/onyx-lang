# Benchmark workload: compute -- Python mirror of compute.onx.
# Same algorithm, same printed result.


def compute(n):
    x = 1
    acc = 0
    i = 0
    while i < n:
        x = (x * 31 + i) % 1000003
        acc += x
        i += 1
    return acc


print(compute(40000000))
