// Benchmark workload: claude_fileio -- independent benchmark load
// (ONYX-Benchmark-Report_2): 20 rounds of write, 50 appends, then
// read and parse every line. Args: n seed path (suite: 100000 7 tmp).
// Mirrors: claude_fileio.rs (hand-written Rust), claude_fileio.py.

use std::env;
fn args() -> (i64, i64, Vec<String>) {
    let a: Vec<String> = env::args().skip(1).collect();
    (a[0].parse().unwrap(), a[1].parse().unwrap(), a)
}
use std::io::Write;
// Same I/O pattern as ONYX: append_file opens, writes and closes on every call; read_file validates UTF-8
// and normalises CR/CRLF (the inputs here are LF only).
fn write_file(p: &str, s: &str) -> i64 { std::fs::write(p, s.as_bytes()).unwrap(); s.len() as i64 }
fn append_file(p: &str, s: &str) -> i64 {
    let mut f = std::fs::OpenOptions::new().append(true).create(true).open(p).unwrap();
    f.write_all(s.as_bytes()).unwrap();
    s.len() as i64
}
fn read_file(p: &str) -> String {
    let s = std::fs::read_to_string(p).unwrap();
    if s.contains('\r') { s.replace("\r\n", "\n").replace('\r', "\n") } else { s }
}
fn main() {
    let (n, seed, a) = args();
    let path = &a[2];
    let mut total: i64 = 0;
    let mut size: i64 = 0;
    for r in 0..20i64 {
        let mut lines: Vec<String> = Vec::new();
        for i in 0..n { lines.push(format!("k{},{}", i, (i * 31 + r + seed) % 1000)); }
        size += write_file(path, &(lines.join("\n") + "\n"));
        for k in 0..50i64 { size += append_file(path, &format!("a,{}\n", k * r + seed)); }
        let text = read_file(path);
        for line in text.split("\n") {
            if !line.is_empty() {
                let parts: Vec<&str> = line.split(",").collect();
                total += parts[1].trim().parse::<i64>().unwrap();
            }
        }
    }
    println!("{} {}", total, size);
}
