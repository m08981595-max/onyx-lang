// Benchmark workload: lists -- hand-written Rust mirror of lists.onx.
// Same algorithm, same printed result. sort() is the same stable sort
// the ONYX code generator emits; copy() is mirrored as clone().

fn lists_work(n: i64) -> i64 {
    let mut xs: Vec<i64> = Vec::new();
    let mut x: i64 = 1;
    let mut i: i64 = 0;
    while i < n {
        x = (x * 1103515245 + 12345) % 100000;
        xs.push(x);
        i += 1;
    }
    xs.sort();
    xs.reverse();
    let mut total: i64 = 0;
    for v in &xs {
        total += v % 97;
    }
    let ys = xs.clone();
    for v in &ys {
        total += v % 89;
    }
    total
}

fn main() {
    println!("{}", lists_work(5_000_000));
}
