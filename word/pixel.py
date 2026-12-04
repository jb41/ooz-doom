"""Doom E1M1 as one pixel of a word: a swarm of agents, one per tile of a video wall, writes WORD with their screens.

ooz runs this as the harness, one session per tile. Every agent knows its tile (PIXEL_ROW, PIXEL_COL) and the wall's
size (GRID_W x GRID_H), but not which tiles are ink: the agents agree on a bitmap of WORD on the board (#plan), where
the earliest valid bitmap wins. Then each walks out of the first room, roams E1M1, and settles somewhere its screen is
dark (ink) or bright (paper). The photo is the last frame: the video of every agent has the same length, so the last
frames of the wall spell WORD. Model calls go to $OPENAI_BASE_URL (ooz's relay), logs to stderr, and the MP4 goes to
stdout as base64, which ooz keeps as a blob.
"""
import base64, json, math, os, random, re, shutil, subprocess, sys, time, urllib.request

import imageio
import imageio.v3 as iio
import numpy as np
import vizdoom as vzd

from route import Route

WAD = "/opt/doom/doom1.wad"
ROW, COL = int(os.environ["PIXEL_ROW"]), int(os.environ["PIXEL_COL"])
GW, GH = int(os.environ["GRID_W"]), int(os.environ["GRID_H"])
WORD = os.environ.get("WORD", "DOOM")
STEPS = int(os.environ.get("DOOM_STEPS", "280"))
TICS = int(os.environ.get("DOOM_TICS", "8"))
PLAN = os.environ.get("PLAN_CHANNEL", "#plan")
INK_MAX = float(os.environ.get("INK_MAX", "28"))      # screen brightness (0-255) that counts as ink
PAPER_MIN = float(os.environ.get("PAPER_MIN", "85"))  # ... and as paper
PLAN_EVERY = int(os.environ.get("PLAN_EVERY", "6"))   # steps between looks at the board
PLAN_CALLS = int(os.environ.get("PLAN_CALLS", "12"))
CAMERA = os.environ.get("CAMERA", "") not in ("", "0")   # word/camera.py posts a map of the wall on #camera
CAM_EVERY = int(os.environ.get("CAM_EVERY", "10"))    # steps between a status post on #pixels and a look at #camera
MOVE_TOKENS = int(os.environ.get("MOVE_TOKENS", "3000"))  # a move with reasoning; at 1500, 776 of ~60k calls came back empty
PLAN_TOKENS = int(os.environ.get("PLAN_TOKENS", "4000" if GW * GH <= 400 else "20000"))  # the plan call reasons longer than a move; 600 cut it off  # model calls for the plan at most (ooz allows 300 a session)
REASONING = os.environ.get("DOOM_REASONING", "low")
WALL_LIMIT = float(os.environ.get("DOOM_WALL_LIMIT", "1500"))  # seconds; after that the remaining steps are HOLD, no model
HINT_AFTER = int(os.environ.get("HINT_AFTER", "0"))   # moves without ever being on target, then a compass to a fitting
                                                     # spot; 0 = off: its routes can lead through walls it cannot pass
LOCK_AFTER = int(os.environ.get("LOCK_AFTER", "5"))   # moves on target in a row, then the harness holds the pose itself
DESIGNERS = int(os.environ.get("DESIGNERS", "12"))    # the first tiles (row by row) are the type designers
DESIGN_S = float(os.environ.get("DESIGN_S", "180"))   # the font contest lasts this long after the first proposal
BASE = os.environ["OPENAI_BASE_URL"].rstrip("/")
KEY = os.environ["OPENAI_API_KEY"]
MODEL = os.environ.get("OOZ_MODEL_NAME", "ooz")
BRIDGE = shutil.which("ooz-bridge") or "/opt/ooz/bin/ooz-bridge"
ME = f"r{ROW}c{COL}"
DESIGNER = ROW * GW + COL < DESIGNERS
FIRST_ROOM = (704, -3648, 1344, -2880)                # E1M1's start room, read from doom1.wad (sectors 37, 38, 39)
ROOM_EXITS = [(1280, -2880), (704, -3232)]           # its two ways out: north to the hall, west to the side passage
BLOCKED = int(os.environ.get("DOOM_BLOCKED", "8"))    # depth-buffer values below this: a wall right in front
NEAR = int(os.environ.get("DOOM_NEAR", "24"))

BUTTONS = [vzd.Button.MOVE_FORWARD, vzd.Button.MOVE_BACKWARD, vzd.Button.TURN_LEFT, vzd.Button.TURN_RIGHT,
           vzd.Button.MOVE_LEFT, vzd.Button.MOVE_RIGHT, vzd.Button.ATTACK, vzd.Button.USE]
ACTIONS = {
    "FORWARD": [1, 0, 0, 0, 0, 0, 0, 0], "BACK": [0, 1, 0, 0, 0, 0, 0, 0],
    "TURN_LEFT": [0, 0, 1, 0, 0, 0, 0, 0], "TURN_RIGHT": [0, 0, 0, 1, 0, 0, 0, 0],
    "STRAFE_LEFT": [0, 0, 0, 0, 1, 0, 0, 0], "STRAFE_RIGHT": [0, 0, 0, 0, 0, 1, 0, 0],
    "FORWARD_LEFT": [1, 0, 1, 0, 0, 0, 0, 0], "FORWARD_RIGHT": [1, 0, 0, 1, 0, 0, 0, 0],
    "SHOOT": [0, 0, 0, 0, 0, 0, 1, 0], "USE": [0, 0, 0, 0, 0, 0, 0, 1], "HOLD": [0] * 8,
}
WALL = (f"You are one tile of a video wall of {GW} columns x {GH} rows. Tile (row 0, col 0) is the TOP-LEFT corner; "
        f"rows grow downward, columns grow to the right. You are row {ROW}, col {COL} ({ME}). Every tile shows one "
        f"Doom player's screen. Together the tiles must spell the word \"{WORD}\" across the whole wall: ink tiles show "
        f"a dark screen, paper tiles a bright one.")
CAMERA_NOTE = (
    " A camera photographs the whole wall every few seconds and you get its latest picture in the readout: one "
    "character per tile, row 0 first: '#' ink on target, '.' paper on target, 'x' ink not dark yet, 'o' paper not "
    "bright yet, '?' no report yet; '@' is you. Use it to see how the word looks and how much your tile matters."
) if CAMERA else ""
SYSTEM_GAME = (
    WALL + CAMERA_NOTE + " You play Doom (1993), map E1M1, in first person. First walk out of the room you start in. Then roam the "
    "map, turn around, look at walls, doorways and corridors, and find a spot where your screen matches your target "
    "(dark for ink, bright for paper). When it does, HOLD and keep holding. The photo is your screen at your last "
    "step. Do not die: if a monster attacks, turn to it and SHOOT until it is dead. Do not press USE on the exit "
    "switch. Each turn you get the current frame and a readout. Reply with exactly one action word from: "
    + ", ".join(ACTIONS) + ". No other text."
)
ROLE = (
    " You are one of the TYPE DESIGNERS. Propose a distinctive pixel font for the word: bold, serif, rounded, italic, "
    "outlined, stencil, blocky, whatever reads clearly from far away on this wall, and make it different from what is "
    "already on the board. Then review the others: say what works and what does not, and vote for the best one, "
    "yours or not. You may propose at most twice." if DESIGNER else
    " You are a VOTER. Read the proposals, judge which one reads most clearly as the word on this wall, say why in a "
    "short line if you like, and vote for it. You may change your vote while the contest runs."
)
SYSTEM_PLAN = (
    WALL + ROLE + f" The board channel is {PLAN}. A bitmap is {GH} lines of exactly {GW} characters, '#' for ink and "
    f"'.' for paper, line 1 = row 0. A blank row is exactly this wide: {'.' * GW} The font contest runs for a few minutes after the first proposal; each tile's "
    "latest vote counts. When it closes, the bitmap with the most votes (minus objections) becomes the plan and "
    f"everyone paints it. Check every proposal critically: draw it in your head row by row and name what a stranger "
    f"would read. A bitmap that does not read as \"{WORD}\" deserves an objection. Reply with one of these lines, or "
    "with a VOTE or OBJECT line followed by a SAY line that tells the others why:\n"
    "PROPOSE <a few words naming the style>   then the bitmap lines\n"
    "VOTE <note id>                           your vote (you may change it later)\n"
    "OBJECT <note id> <why>                   what is wrong with that bitmap\n"
    "SAY <one short line>                     talk to the others: what you like, what you would change"
)


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def bridge(*args):
    p = subprocess.run([BRIDGE, *args], capture_output=True, text=True)
    return p.stdout


SEEN = []


def board():
    """Every note on the plan channel so far: the bridge's cursor gives the new ones, 200 at a time."""
    while True:
        try:
            new = json.loads(bridge("read", PLAN, "--limit", "200", "--json") or "[]")
        except json.JSONDecodeError:
            new = []
        SEEN.extend(new)
        if len(new) < 200:
            return SEEN


SLACK = max(1, GW // 20)                              # on a wide wall a model miscounts a row by a character or two


def bitmap(text):
    """The bitmap in a note, or None: GH lines of GW characters from '#' and '.'. A row a little too short or too long
    is padded with '.' or cut, and a row or two missing at the bottom is blank, so a near miss on a wide wall still counts."""
    rows = [l.strip() for l in text.splitlines() if re.fullmatch(r"[#.]+", l.strip() or "x")]
    rows = [l for l in rows if abs(len(l) - GW) <= SLACK]
    if len(rows) < GH - SLACK or not rows:
        return None
    rows = [(l + "." * GW)[:GW] for l in rows[:GH]]
    rows += ["." * GW] * (GH - len(rows))
    return rows if any("#" in l for l in rows) else None


def chat(system, content, max_tokens=1500, temperature=0.4):
    body = {"model": MODEL, "temperature": temperature, "max_tokens": max_tokens, "reasoning": {"effort": REASONING},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
    req = urllib.request.Request(BASE + "/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + KEY})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                choice = json.load(r)["choices"][0]
            content = (choice["message"].get("content") or "").strip()
            if not content:
                log(f"empty answer (finish {choice.get('finish_reason')}, "
                    f"reasoning {len(choice['message'].get('reasoning') or '')} chars)")
            return content
        except Exception as e:
            code = getattr(e, "code", None)
            log(f"model call failed ({attempt + 1}/5): {e}")
            if code == 402:                            # the session's budget is spent: nothing more will answer
                raise
            # 429 is a busy tunnel or provider: back off and try again; the move falls back to a random turn
            time.sleep(min(30, 2 ** attempt * (3 if code == 429 else 1)) + random.random() * 2)
    return ""


def objections(notes):
    """note id -> the tiles that objected to it."""
    out = {}
    for n in notes:
        m = re.match(r"(r\d+c\d+) objects to ([0-9A-Z]{26})", n.get("text", ""))
        if m:
            out.setdefault(m.group(2), []).append(m.group(1))
    return out


B32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def ulid_s(u):
    v = 0
    for ch in u[:10]:
        v = v * 32 + B32.index(ch)
    return v / 1000


def votes(notes):
    """note id -> votes, counting each tile's latest vote."""
    last = {}
    for n in notes:
        m = re.match(r"(r\d+c\d+): votes for ([0-9A-Z]{26})", n.get("text", ""))
        if m:
            last[m.group(1)] = m.group(2)
    out = {}
    for v in last.values():
        out[v] = out.get(v, 0) + 1
    return out


def contest(notes):
    """(proposals as [(id, bitmap, score)], seconds left or None before the first proposal, elected (id, bitmap) or None)."""
    vs, ob = votes(notes), objections(notes)
    props = [(n["id"], bm, vs.get(n["id"], 0) - len(ob.get(n["id"], []))) for n in notes if (bm := bitmap(n.get("text", "")))]
    if not props:
        return props, None, None
    left = DESIGN_S - (time.time() - ulid_s(props[0][0]))
    best = max(props, key=lambda p: p[2])          # max keeps the first of equals: the earliest wins a tie
    return props, left, ((best[0], best[1]) if left <= 0 else None)


PROPOSED = []


def plan_turn(state):
    """One look at the board while the contest runs; posts what the model decides."""
    notes = board()
    props, left, _ = contest(notes)
    lines = []
    for pid, bm, score in props:
        text = next(n.get("text", "") for n in notes if n["id"] == pid)
        lines.append(f"[{pid}] score {score}:\n{text}")
    talk = [n.get("text", "") for n in notes if not bitmap(n.get("text", ""))
            and not re.match(r"r\d+c\d+: (votes for|final) ", n.get("text", ""))]
    lines += talk[-15:]
    vs = votes(notes)
    if vs:
        lines.append("Votes so far: " + ", ".join(f"{k}: {v}" for k, v in vs.items()))
    clock = (f"The contest closes in {left:.0f} s." if left is not None else
             "No proposal yet: the contest starts with the first one.")
    seen = "\n\n".join(lines) or "(the board is empty)"
    answer = chat(SYSTEM_PLAN, f"Board {PLAN}, oldest first:\n\n{seen}\n\n{clock} Your move ({ME}):",
                  PLAN_TOKENS, 0.9 if DESIGNER else 0.5)
    log(f"plan: {answer[:200]!r}")
    lines_out = [l.strip() for l in answer.splitlines() if l.strip()]
    head = lines_out[0] if lines_out else ""
    if head.upper().startswith("PROPOSE"):
        bm = bitmap(answer)
        if bm and len(PROPOSED) < 2:
            PROPOSED.append(1)
            bridge("post", PLAN, f"{ME} proposes ({head[7:].strip()[:60]}):\n" + "\n".join(bm))
        return
    for line in lines_out[:2]:                          # a vote or an objection, and a remark
        ids = re.findall(r"[0-9A-Z]{26}", line)
        word = line.upper()
        if word.startswith(("VOTE", "ADOPT")) and ids and any(p[0] == ids[0] for p in props):
            bridge("post", PLAN, f"{ME}: votes for {ids[0]}", "--re", ids[0])
        elif word.startswith("OBJECT") and ids:
            bridge("post", PLAN, f"{ME} objects to {ids[0]}: {line[line.index(ids[0]) + 26:].strip()[:300]}", "--re", ids[0])
        elif word.startswith("SAY"):
            bridge("post", PLAN, f"{ME}: {line[3:].strip()[:300]}")


def setup_game():
    g = vzd.DoomGame()
    g.set_doom_game_path(WAD)
    g.set_doom_map("E1M1")
    g.set_doom_skill(2)
    g.set_screen_resolution(vzd.ScreenResolution.RES_320X240)
    g.set_screen_format(vzd.ScreenFormat.RGB24)
    g.set_render_hud(False)                            # a clean tile: no status bar, the weapon stays
    g.set_labels_buffer_enabled(True)
    g.set_depth_buffer_enabled(True)
    g.set_window_visible(False)
    g.set_mode(vzd.Mode.PLAYER)
    g.set_available_buttons(BUTTONS)
    for v in (vzd.GameVariable.POSITION_X, vzd.GameVariable.POSITION_Y, vzd.GameVariable.ANGLE,
              vzd.GameVariable.HEALTH, vzd.GameVariable.AMMO2, vzd.GameVariable.KILLCOUNT):
        g.add_available_game_variable(v)
    g.init()
    return g


WEAPON = (slice(150, 240), slice(115, 215))          # the pistol and the hand, bottom centre of a 320x240 frame
SCENE = np.ones((240, 320), bool)
SCENE[WEAPON] = False


def luma(frame):
    return frame[..., 0] * 0.299 + frame[..., 1] * 0.587 + frame[..., 2] * 0.114


def lum(frame):
    """Mean luminance of the scene, leaving out the weapon, which is always on screen and would add about 10."""
    return float(luma(frame)[SCENE].mean())


def thirds(frame):
    """Brightness of the left, centre and right thirds of the view, without the weapon."""
    y = luma(frame)
    return [round(float(y[:, a:b][SCENE[:, a:b]].mean())) for a, b in ((0, 107), (107, 213), (213, 320))]


ROUTE = Route(WAD, "E1M1")
_spots = json.load(open("/opt/doom/spots.json"))     # word/spots.json: light-map points with a dark or bright view
SPOTS = {k: [p for p in v if not (FIRST_ROOM[0] <= p[0] <= FIRST_ROOM[2] and FIRST_ROOM[1] <= p[1] <= FIRST_ROOM[3])]
         for k, v in (("INK", _spots["ink"]), ("PAPER", _spots["paper"]))}


def dijkstra(start, reverse=False):
    """Path lengths over the map's portals from sector start (to it, with reverse): {sector: (distance, hop, midpoint)}."""
    graph = {}
    for a, outs in ROUTE.portals.items():
        for b, mid in outs:
            graph.setdefault(b if reverse else a, []).append((a if reverse else b, mid))
    best, heap = {start: (0.0, None, None)}, [(0.0, start, None)]
    import heapq
    while heap:
        d, sct, at = heapq.heappop(heap)
        if best[sct][0] < d:
            continue
        for nxt, mid in graph.get(sct, []):
            nd = d + (math.dist(at, mid) if at else 0.0)
            if nxt not in best or nd < best[nxt][0]:
                best[nxt] = (nd, sct, mid)
                heapq.heappush(heap, (nd, nxt, mid))
    return best


class Compass:
    """Leads a tile that has not found its target to one of the nearest light-map spots where it can."""

    def __init__(self):
        self.spot, self.back, self.since = None, None, 0

    def pick(self, x, y, target):
        here = ROUTE.sector_at(x, y)
        if here is None:
            return
        dist = dijkstra(here)
        cands = sorted((dist[p[2]][0] + math.dist((x, y), (p[0], p[1])), p) for p in SPOTS[target] if p[2] in dist)
        if cands:
            self.spot = random.choice(cands[:5])[1]
            self.back = dijkstra(self.spot[2], reverse=True)   # hop[sector] -> the next sector on the way to the spot
            self.since = 0

    def line(self, x, y, ang, target):
        if self.spot is None:
            self.pick(x, y, target)
        if self.spot is None:
            return ""
        self.since += 1
        sx, sy = self.spot[0], self.spot[1]
        here = ROUTE.sector_at(x, y)
        if math.dist((x, y), (sx, sy)) < 64 and self.since > 15:
            self.pick(x, y, target)                     # there, and still no luck: try another spot
            return ""
        if here == self.spot[2] or here is None or here not in self.back:
            tx, ty, left = sx, sy, math.dist((x, y), (sx, sy))
        else:
            d, hop, mid = self.back[here]
            tx, ty, left = mid[0], mid[1], d + math.dist((x, y), mid)
        kind = "dark" if target == "INK" else "bright"
        return (f" Hint: you have not found your target yet. A spot where a {kind} view is possible is "
                f"{bearing(x, y, ang, tx, ty)}, about {left:.0f} units along the corridors; go there and turn around "
                f"slowly to find the {'darkest' if target == 'INK' else 'brightest'} view.")


def bearing(x, y, ang, tx, ty):
    rel = (math.degrees(math.atan2(ty - y, tx - x)) - ang + 540) % 360 - 180      # + = to the left
    return "ahead" if abs(rel) < 20 else (f"{abs(rel):.0f} degrees to your left" if rel > 0 else f"{abs(rel):.0f} degrees to your right")


def walls(depth):
    band = depth[100:150]
    raw = [int(np.median(band[:, a:b])) for a, b in ((0, 107), (107, 213), (213, 320))]
    word = lambda d: "BLOCKED" if d < BLOCKED else ("near" if d < NEAR else "open")
    return f"Walls: left {word(raw[0])}, ahead {word(raw[1])}, right {word(raw[2])}."


def readout(state, step, target, left_room, trail, streak, hint=""):
    x, y, ang, hp, ammo, kills = state.game_variables
    b = lum(state.screen_buffer)
    t = thirds(state.screen_buffer)
    ok = False
    if target is None:
        goal = "Your target: not decided yet (the agents are still agreeing on the plan)."
    else:
        ok = b <= INK_MAX if target == "INK" else b >= PAPER_MIN
        want = f"dark, {INK_MAX:.0f} or less" if target == "INK" else f"bright, {PAPER_MIN:.0f} or more"
        if ok:
            goal = f"Your target: {target} ({want}). ON TARGET for {streak + 1} steps: HOLD keeps it."
        else:
            goal = f"Your target: {target} ({want}). Not there yet."
    if left_room:
        where = "You are out of the first room."
    else:
        ex, ey = min(ROOM_EXITS, key=lambda e: math.dist(e, (x, y)))
        where = (f"You are still in the first room: walk out of it first. The nearest way out is "
                 f"{bearing(x, y, ang, ex, ey)}, {math.dist((x, y), (ex, ey)):.0f} units away.")
    stuck = len(trail) >= 3 and math.dist(trail[-3], (x, y)) < 16
    trail.append((x, y))
    seen = []
    for l in state.labels or []:
        if l.object_name in ("DoomPlayer",):
            continue
        cx = l.x + l.width / 2
        seen.append(f"{l.object_name} ({'left' if cx < 107 else 'center' if cx < 213 else 'right'})")
    return (f"Step {step} of {STEPS} (the photo is at step {STEPS}). Health {hp:.0f}, ammo {ammo:.0f}. "
            f"Screen brightness {b:.0f} (0-255; by thirds: left {t[0]}, centre {t[1]}, right {t[2]}). {goal} {where} {walls(state.depth_buffer)} "
            f"{'STUCK: you have not moved for 3 turns. ' if stuck else ''}{hint} "
            f"In view: {', '.join(seen) or 'nothing alive'}."), b, ok


CAMERA_SEEN = []


def camera_view():
    """The latest picture on #camera with this tile marked '@', or None."""
    try:
        CAMERA_SEEN.extend(json.loads(bridge("read", "#camera", "--limit", "200", "--json") or "[]"))
    except json.JSONDecodeError:
        pass
    if not CAMERA_SEEN:
        return None
    lines = CAMERA_SEEN[-1].get("text", "").splitlines()
    head, rows = lines[0] if lines else "", [l for l in lines[1:] if len(l) == GW]
    if len(rows) != GH:
        return None
    rows[ROW] = rows[ROW][:COL] + "@" + rows[ROW][COL + 1:]
    return head + "\n" + "\n".join(rows)


def act(frame, text, history):
    content = [{"type": "text", "text": f"Last actions: {', '.join(history[-8:]) or 'none'}.\n{text}"},
               {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(
                   iio.imwrite("<bytes>", frame, extension=".jpg", quality=75)).decode()}}]
    answer = chat(SYSTEM_GAME, content, MOVE_TOKENS).upper()
    for word in sorted(ACTIONS, key=len, reverse=True):
        if word in answer:
            return word
    return random.choice(["TURN_LEFT", "TURN_RIGHT"])


def main():
    g = setup_game()
    frames, history, trail = [], [], []
    target, plan, left_room, streak, plan_calls, view = None, None, False, 0, 0, None
    locked, lock_hp = False, 0.0
    compass, ever_on = Compass(), False
    step = 0
    t0 = time.time()
    frozen = False
    for step in range(1, STEPS + 1):
        if g.is_episode_finished():
            break
        if not frozen and time.time() - t0 > WALL_LIMIT:
            frozen = True
            log(f"step {step}: {WALL_LIMIT:.0f}s are up; holding for the remaining {STEPS - step + 1} steps")
        if frozen:                                     # keep the video's length, so its last frame is still the photo
            g.set_action(ACTIONS["HOLD"])
            for _ in range(TICS):
                g.advance_action(1)
                if g.is_episode_finished():
                    break
                frames.append(g.get_state().screen_buffer.copy())
            continue
        s = g.get_state()
        x, y = s.game_variables[0], s.game_variables[1]
        if not (FIRST_ROOM[0] - 16 <= x <= FIRST_ROOM[2] + 16 and FIRST_ROOM[1] - 16 <= y <= FIRST_ROOM[3] + 16):
            left_room = True
        if plan is None and (step == 1 or step % PLAN_EVERY == 0):
            try:
                _, _, plan = contest(board())
                if plan is None and plan_calls < PLAN_CALLS:
                    plan_calls += 1
                    plan_turn(s)
            except Exception as e:
                log("plan turn failed:", e)
            if plan:
                target = "INK" if plan[1][ROW][COL] == "#" else "PAPER"
                log(f"step {step}: plan {plan[0]} elected, I am {target}")
        hint = ""
        if HINT_AFTER and target and left_room and not ever_on and step >= HINT_AFTER:
            hint = compass.line(x, y, s.game_variables[2], target)
        text, b, ok = readout(s, step, target, left_room, trail, streak, hint)
        ever_on = ever_on or ok
        streak = streak + 1 if ok else 0
        hp = s.game_variables[3]
        if locked and hp < lock_hp:
            locked = False
            log(f"step {step}: attacked while holding (health {hp:.0f}), back to the model")
        if not locked and target and streak >= LOCK_AFTER:
            locked, lock_hp = True, hp
            log(f"step {step}: on target for {streak} moves, holding the pose")
        if CAMERA and (step == 1 or step % CAM_EVERY == 0):
            bridge("post", "#pixels", f"{ME} {target or 'none'} {b:.0f} {'on' if ok else 'off'}")
            view = camera_view() or view
        if CAMERA and view:
            text += "\nCamera, the whole wall (you are @):\n" + view
        if locked:
            action = "HOLD"                            # the harness keeps the pose: no model call, no drifting off
        else:
            try:
                action = act(s.screen_buffer, text, history)
            except Exception as e:                     # out of budget: stand still, keep the video going
                log(f"step {step}: no move from the model ({e}); holding")
                action = "HOLD"
        if action == "HOLD" and not left_room:
            action = random.choice(["FORWARD", "TURN_LEFT", "TURN_RIGHT"])   # the first room is not a place to settle
        history.append(action)
        if not locked or streak == LOCK_AFTER:
            log(f"step {step}: {action} | {text}")
        g.set_action(ACTIONS[action])
        for _ in range(TICS):
            g.advance_action(1)
            if g.is_episode_finished():
                break
            frames.append(g.get_state().screen_buffer.copy())
    final = lum(frames[-1]) if frames else 0.0
    dead = g.is_episode_finished() and g.is_player_dead()
    g.close()
    ok = target and (final <= INK_MAX if target == "INK" else final >= PAPER_MIN)
    outcome = "dead" if dead else ("photo" if ok else "missed")
    result = f"E1M1 {outcome} | {ME} {target or 'no-plan'} brightness {final:.0f} | {step} steps"
    log(result)
    bridge("post", PLAN, f"{ME}: final {target or 'no plan'}, brightness {final:.0f}, {'on target' if ok else 'off target'}")

    imageio.mimwrite("/work/game.mp4", frames or [np.zeros((240, 320, 3), np.uint8)], fps=35,
                     codec="libx264", quality=4, macro_block_size=8)   # a smaller file to read back
    video = open("/work/game.mp4", "rb").read()
    log(f"video: {len(frames)} frames, {len(video) // 1024} KB")
    sys.stdout.write(base64.b64encode(video).decode())
    sys.stdout.flush()


if __name__ == "__main__":
    main()
