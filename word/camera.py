"""The camera: a picture of the whole wall for the pixel agents, as text on #camera.

    python3 word/camera.py GRID_W GRID_H [N] [--every 20] [--log camera.log]

Run it next to the ooz project (it calls the ooz CLI). Every pixel agent started with CAMERA=1 posts its state on
#pixels every few moves ("r3c7 INK 22 on"); every --every seconds the camera takes the latest state of each tile and
posts a map on #camera, one character per tile: '#' ink on target, '.' paper on target, 'x' ink not dark yet,
'o' paper not bright yet, '?' no report. The agents read it and see the word as a viewer would. It stops when no
session of the project has run for a minute, and keeps every picture it posted in --log, for a timelapse.
"""
import argparse, json, re, subprocess, sys, time

ap = argparse.ArgumentParser()
ap.add_argument("gw", type=int)
ap.add_argument("gh", type=int)
ap.add_argument("n", type=int, nargs="?")
ap.add_argument("--every", type=float, default=20)
ap.add_argument("--log", default="camera.log")
a = ap.parse_args()
n = a.n or a.gw * a.gh
STATUS = re.compile(r"^r(\d+)c(\d+) (INK|PAPER|none) (\d+) (on|off)")
state, after, idle_since = {}, None, None


def ooz(*args):
    return subprocess.run(["ooz", *args], capture_output=True, text=True).stdout


while True:
    t0 = time.time()
    args = ["log", "--kind", "note", "--json"] + (["--after", after] if after else ["-n", "100000"])
    try:
        recs = json.loads(ooz(*args) or "[]")
    except json.JSONDecodeError:
        recs = []
    for rec in recs:
        r = rec.get("rec", {})
        after = r.get("id", after)
        d = r.get("data", {})
        if d.get("to") != "#pixels":
            continue
        m = STATUS.match(d.get("text", ""))
        if m:
            state[(int(m.group(1)), int(m.group(2)))] = (m.group(3), int(m.group(4)), m.group(5) == "on")
    rows, ink, paper, ink_on, paper_on = [], 0, 0, 0, 0
    for r in range(a.gh):
        line = ""
        for c in range(a.gw):
            if r * a.gw + c >= n:
                line += " "
                continue
            tgt, b, on = state.get((r, c), ("none", 0, False))
            if tgt == "INK":
                ink += 1; ink_on += on
                line += "#" if on else "x"
            elif tgt == "PAPER":
                paper += 1; paper_on += on
                line += "." if on else "o"
            else:
                line += "?"
        rows.append(line)                                  # full width, so the agents can find their column
    head = (f"camera {time.strftime('%H:%M:%S')}: {ink_on + paper_on}/{n} on target "
            f"(ink {ink_on}/{ink}, paper {paper_on}/{paper}, no report {n - ink - paper})")
    if state:
        picture = head + "\n" + "\n".join(rows)
        ooz("post", "#camera", picture)
        with open(a.log, "a") as f:
            f.write(picture + "\n\n")
        print(head, flush=True)
    running = len(json.loads(ooz("ps", "--json") or "[]"))
    if running == 0 and state:
        idle_since = idle_since or time.time()
        if time.time() - idle_since > 60:
            print("no sessions for a minute, stopping", flush=True)
            sys.exit(0)
    else:
        idle_since = None
    time.sleep(max(1.0, a.every - (time.time() - t0)))
