//! `omc-open`: starts the Rattle program `omc-core` beside it and runs the few outside tools it asks for.
//! Rattle's library has no way to start another program, so the ledger code itself can never do so.
use std::io::{Read, Write};
use std::path::Path;
use std::process::{exit, Child, ChildStdin, Command, Stdio};
use std::sync::{mpsc, Arc, Mutex};
use std::time::{Duration, Instant};

mod wire;

const OUTPUT_LIMIT: u64 = 64_000_000;

fn allowed(program: &str) -> bool {
    ["OMC_OPENSSL", "OMC_LEAN"].iter().any(|v| std::env::var(v).is_ok_and(|p| p == program))
        || Path::new(program).file_name().is_some_and(|n| ["openssl", "lean", "bwrap", "docker", "curl"].iter().any(|x| n == *x))
}

fn collect(pipe: Option<impl Read + Send + 'static>) -> mpsc::Receiver<Vec<u8>> {
    let (send, receive) = mpsc::channel();
    std::thread::spawn(move || {
        let mut out = Vec::new();
        if let Some(p) = pipe {
            let _ = p.take(OUTPUT_LIMIT).read_to_end(&mut out);
        }
        let _ = send.send(out);
    });
    receive
}

fn wait(child: &mut Child, limit: Duration) -> String {
    let start = Instant::now();
    let mut nap = 1;
    loop {
        match child.try_wait() {
            Ok(Some(status)) => return status.code().map_or("signal".into(), |c| c.to_string()),
            Ok(None) if start.elapsed() < limit => std::thread::sleep(Duration::from_millis(nap)),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return "timeout".into();
            }
        }
        nap = (nap * 2).min(20);
    }
}

fn run(parts: &[Vec<u8>]) -> [Vec<u8>; 3] {
    let failed = |why: String| [b"failed".to_vec(), Vec::new(), why.into_bytes()];
    let text: Vec<String> = parts.iter().enumerate().map(|(i, p)| if i == 1 { String::new() } else { String::from_utf8_lossy(p).into_owned() }).collect();
    if text.len() < 3 || !allowed(&text[2]) {
        return failed(format!("not an allowed program: {}", text.get(2).cloned().unwrap_or_default()));
    }
    let mut child = match Command::new(&text[2]).args(&text[3..]).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn() {
        Ok(c) => c,
        Err(e) => return failed(format!("{}: {e}", text[2])),
    };
    let (mut input, data) = (child.stdin.take(), parts[1].clone());
    std::thread::spawn(move || input.as_mut().map(|i| i.write_all(&data)));
    let (out, err) = (collect(child.stdout.take()), collect(child.stderr.take()));
    let status = wait(&mut child, Duration::from_millis(text[0].parse().unwrap_or(0)));
    let late = Duration::from_secs(5);
    [status.into_bytes(), out.recv_timeout(late).unwrap_or_default(), err.recv_timeout(late).unwrap_or_default()]
}

fn answer(to: &Arc<Mutex<ChildStdin>>, id: u64, parts: &[&[u8]]) {
    if let Ok(mut pipe) = to.lock() {
        let _ = pipe.write_all(&wire::frame(b'd', id, parts)).and_then(|_| pipe.flush());
    }
}

fn main() {
    let me = std::env::current_exe().and_then(|p| p.canonicalize()).unwrap_or_else(|e| { eprintln!("refused: {e}"); exit(1) });
    let folder = me.parent().unwrap_or(Path::new("/"));
    let root = std::env::var_os("OMC_ROOT").unwrap_or_else(|| folder.join("../..").canonicalize().unwrap_or_default().into());
    let started = Command::new(folder.join("omc-core")).args(std::env::args_os().skip(1)).env("OMC_ROOT", root)
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn();
    let mut core = started.unwrap_or_else(|e| { eprintln!("refused: omc-core does not start: {e}. Run ./setup.sh again"); exit(1) });
    let to = Arc::new(Mutex::new(core.stdin.take().expect("piped")));
    let mut from = std::io::BufReader::new(core.stdout.take().expect("piped"));
    while let Some((kind, id, parts)) = wire::take(&mut from) {
        let to = to.clone();
        match kind {
            b'o' => {
                let mut out = std::io::stdout().lock();
                let _ = out.write_all(&parts.concat()).and_then(|_| out.flush());
            }
            b'r' => {
                std::thread::spawn(move || {
                    let [status, out, err] = run(&parts);
                    answer(&to, id, &[&status, &out, &err]);
                });
            }
            b'i' => {
                std::thread::spawn(move || {
                    let mut text = Vec::new();
                    let _ = std::io::stdin().take(100_000).read_to_end(&mut text);
                    answer(&to, id, &[&text]);
                });
            }
            _ => break,
        }
    }
    let code = core.wait().ok().and_then(|s| s.code()).unwrap_or(1);
    exit(code);
}
