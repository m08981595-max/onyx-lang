# Benchmark workload: strings -- Python mirror of strings.onx.
# Same algorithm, same printed result.


def strings_work(rounds):
    words = []
    i = 0
    while i < 200:
        words.append(f"word{i % 100}")
        i += 1
    total = 0
    r = 0
    while r < rounds:
        text = ",".join(words)
        parts = text.split(",")
        total += len(parts) + len(text.upper())
        r += 1
    return total


print(strings_work(6000))
