// Benchmark workload: claude_mixed -- independent benchmark load
// (ONYX-Benchmark-Report_2): 5 rounds of CSV generate, write, read,
// parse into structs, aggregate, sort and report.
// Args: n seed path (suite: 200000 7 tmp).
// Mirrors: claude_mixed.rs (hand-written Rust), claude_mixed.py.

use std::env;
fn args() -> (i64, i64, Vec<String>) {
    let a: Vec<String> = env::args().skip(1).collect();
    (a[0].parse().unwrap(), a[1].parse().unwrap(), a)
}
struct Item { id: i64, cat: i64, qty: i64, price: i64, name: String }
fn read_file(p: &str) -> String {
    let s = std::fs::read_to_string(p).unwrap();
    if s.contains('\r') { s.replace("\r\n", "\n").replace('\r', "\n") } else { s }
}
fn num(s: &str) -> i64 { s.trim().parse().unwrap() }
fn main() {
    let (n, seed, a) = args();
    let path = &a[2];
    let mut grand: i64 = 0;
    for r in 0..5i64 {
        let mut lines: Vec<String> = Vec::new();
        let mut x: i64 = seed + r;
        for i in 0..n {
            x = (x * 1103515245 + 12345) % 2147483648;
            lines.push(format!("{},{},{},{},sku-{}-a{}", i, x % 8, (x / 8) % 50, (x / 400) % 1000, x % 10000, x % 13));
        }
        let body = lines.join("\n") + "\n";
        std::fs::write(path, body.as_bytes()).unwrap();
        grand += body.len() as i64;
        let mut items: Vec<Item> = Vec::new();
        let text = read_file(path);
        for line in text.split("\n") {
            if !line.is_empty() {
                let f: Vec<&str> = line.split(",").collect();
                items.push(Item { id: num(f[0]), cat: num(f[1]), qty: num(f[2]), price: num(f[3]), name: f[4].to_string() });
            }
        }
        let mut totals: Vec<i64> = vec![0; 8];
        let mut values: Vec<i64> = Vec::new();
        let mut hits: i64 = 0;
        let mut j = 0;
        while j < items.len() {
            if items[j].qty < 5 { items[j].qty += 20; }
            let value = items[j].qty * items[j].price;
            totals[items[j].cat as usize] += value;
            values.push(value);
            if items[j].name.to_uppercase().contains("A7") { hits += 1; }
            grand += items[j].id % 7;
            j += 1;
        }
        values.sort();
        values.reverse();
        let mut out = format!("round {} hits {}", r, hits);
        for c in 0..8 {
            out = out + " " + &totals[c].to_string();
            grand += totals[c] % 1000003;
        }
        for t in 0..10 {
            if t < values.len() { out = out + " " + &values[t].to_string(); }
        }
        println!("{}", out);
    }
    println!("{}", grand);
}
