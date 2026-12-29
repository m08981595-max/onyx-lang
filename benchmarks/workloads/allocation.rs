// Benchmark workload: allocation -- hand-written Rust mirror of
// allocation.onx. Same algorithm, same printed result.
// len(label) is mirrored as chars().count() because ONYX len(str)
// counts characters; the label is ASCII, so the result is identical.

fn allocation_work(rounds: i64) -> i64 {
    let mut total: i64 = 0;
    let mut i: i64 = 0;
    while i < rounds {
        let xs = vec![i, i + 1, i + 2, i + 3, i + 4, i + 5, i + 6, i + 7];
        let label = format!("item-{}", i % 1000);
        total += xs[3] + label.chars().count() as i64;
        i += 1;
    }
    total
}

fn main() {
    println!("{}", allocation_work(2_000_000));
}
