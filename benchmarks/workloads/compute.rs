// Benchmark workload: compute -- hand-written Rust mirror of compute.onx.
// Same algorithm, same printed result. Built by run_suite.py with the
// same rustc flags the ONYX compiler uses for its generated code
// (--edition 2021 -O, overflow-checks=on, debuginfo=0, strip=symbols).

fn compute(n: i64) -> i64 {
    let mut x: i64 = 1;
    let mut acc: i64 = 0;
    let mut i: i64 = 0;
    while i < n {
        x = (x * 31 + i) % 1000003;
        acc += x;
        i += 1;
    }
    acc
}

fn main() {
    println!("{}", compute(40_000_000));
}
