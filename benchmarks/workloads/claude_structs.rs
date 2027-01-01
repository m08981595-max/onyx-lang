// Benchmark workload: claude_structs -- independent benchmark load
// (ONYX-Benchmark-Report_2): 2000 structs updated by index with two
// branches and one replacement per pass. Args: n seed (suite: 100000 7).
// Mirrors: claude_structs.rs (hand-written Rust), claude_structs.py.

use std::env;
fn args() -> (i64, i64, Vec<String>) {
    let a: Vec<String> = env::args().skip(1).collect();
    (a[0].parse().unwrap(), a[1].parse().unwrap(), a)
}
struct Particle { name: String, x: i64, y: i64, vx: i64, vy: i64 }
fn main() {
    let (n, seed, _) = args();
    let mut pts: Vec<Particle> = Vec::new();
    for i in 0..2000i64 {
        pts.push(Particle { name: "particle".to_string(), x: i + seed, y: i * 2, vx: (i % 7) + 1, vy: (i % 5) + 1 });
    }
    let mut p: i64 = 0;
    while p < n {
        let mut j: usize = 0;
        while j < 2000 {
            pts[j].x = pts[j].x + pts[j].vx;
            pts[j].y = pts[j].y + pts[j].vy;
            if pts[j].x > 10000 { pts[j].vx = -pts[j].vx; }
            if pts[j].x < 0 { pts[j].vx = -pts[j].vx; }
            j += 1;
        }
        let m = ((p * 17 + seed) % 2000) as usize;
        pts[m] = Particle { name: "reborn".to_string(), x: p % 1000, y: pts[m].y, vx: (p % 7) + 1, vy: pts[m].vy };
        p += 1;
    }
    let mut total: i64 = 0;
    let mut chars: i64 = 0;
    for pt in pts.iter() {
        total += pt.x + pt.y + pt.vx + pt.vy;
        chars += pt.name.chars().count() as i64;
    }
    println!("{} {}", total, chars);
}
