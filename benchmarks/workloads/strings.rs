// Benchmark workload: strings -- hand-written Rust mirror of strings.onx.
// Same algorithm, same printed result. Notes on the mirror:
// - split collects Vec<&str> (no per-part allocation), the natural
//   hand-written form. ONYX split is semantically list[str], but
//   its conservative escape analysis lowers this workload's split
//   (result never escapes, source never rewritten) to borrowed
//   Vec<&str> parts too, announced as "borrowed split" in the
//   build report; any pattern outside the whitelist stays owned
//   Vec<String>. Before that analysis ONYX measured 3.76x here.
// - len(text.upper()) is mirrored as chars().count() because ONYX
//   len(str) counts characters; the text is ASCII, so the result is
//   identical either way.

fn strings_work(rounds: i64) -> i64 {
    let mut words: Vec<String> = Vec::new();
    let mut i: i64 = 0;
    while i < 200 {
        words.push(format!("word{}", i % 100));
        i += 1;
    }
    let mut total: i64 = 0;
    let mut r: i64 = 0;
    while r < rounds {
        let text = words.join(",");
        let parts: Vec<&str> = text.split(',').collect();
        total += parts.len() as i64 + text.to_uppercase().chars().count() as i64;
        r += 1;
    }
    total
}

fn main() {
    println!("{}", strings_work(6000));
}
