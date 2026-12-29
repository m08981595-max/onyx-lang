// Benchmark workload: structs -- hand-written Rust mirror of
// structs.onx. Same algorithm, same printed result, same size:
// structs_work(2000, 20000).

struct Particle {
    name: String,
    x: i64,
    y: i64,
    vx: i64,
    vy: i64,
}

fn structs_work(n: i64, passes: i64) -> i64 {
    let mut pts: Vec<Particle> = Vec::new();
    let mut i: i64 = 0;
    while i < n {
        pts.push(Particle {
            name: "particle".to_string(),
            x: i,
            y: i * 2,
            vx: (i % 7) + 1,
            vy: (i % 5) + 1,
        });
        i += 1;
    }
    let mut p: i64 = 0;
    while p < passes {
        let mut j: usize = 0;
        while (j as i64) < n {
            pts[j].x = pts[j].x + pts[j].vx;
            pts[j].y = pts[j].y + pts[j].vy;
            j += 1;
        }
        p += 1;
    }
    let mut total: i64 = 0;
    for pt in &pts {
        total += pt.x + pt.y;
    }
    total
}

fn main() {
    println!("{}", structs_work(2000, 20000));
}
