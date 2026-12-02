"""Doom E1M1 played by a vision model, one ooz session per game.

ooz runs this as the harness. Model calls go to $OPENAI_BASE_URL (ooz's relay -> proxy), so no API key lives here.
Logs go to stderr; at the end the MP4 of the game is printed to stdout as base64, which ooz stores as a blob.
"""
import base64, json, math, os, random, shutil, subprocess, sys, time, urllib.request

import imageio
import imageio.v3 as iio
import numpy as np
import vizdoom as vzd

from route import Route

WAD = "/opt/doom/doom1.wad"
MAX_STEPS = int(os.environ.get("DOOM_STEPS", "280"))   # model decisions per game; ooz allows 300 model calls a session
TICS = int(os.environ.get("DOOM_TICS", "8"))           # game tics per decision (35 tics = 1 s)
CHANNEL = os.environ.get("DOOM_CHANNEL", "#doom")
REASONING = os.environ.get("DOOM_REASONING", "none")   # OpenRouter reasoning effort: none, minimal, low, medium, high
BLOCKED = int(os.environ.get("DOOM_BLOCKED", "8"))    # depth-buffer values below this: a wall right in front
NEAR = int(os.environ.get("DOOM_NEAR", "24"))
BASE = os.environ["OPENAI_BASE_URL"].rstrip("/")
KEY = os.environ["OPENAI_API_KEY"]
MODEL = os.environ.get("OOZ_MODEL_NAME", "ooz")

BUTTONS = [vzd.Button.MOVE_FORWARD, vzd.Button.MOVE_BACKWARD, vzd.Button.TURN_LEFT, vzd.Button.TURN_RIGHT,
           vzd.Button.MOVE_LEFT, vzd.Button.MOVE_RIGHT, vzd.Button.ATTACK, vzd.Button.USE]
ACTIONS = {
    "FORWARD": [1, 0, 0, 0, 0, 0, 0, 0], "BACK": [0, 1, 0, 0, 0, 0, 0, 0],
    "TURN_LEFT": [0, 0, 1, 0, 0, 0, 0, 0], "TURN_RIGHT": [0, 0, 0, 1, 0, 0, 0, 0],
    "STRAFE_LEFT": [0, 0, 0, 0, 1, 0, 0, 0], "STRAFE_RIGHT": [0, 0, 0, 0, 0, 1, 0, 0],
    "FORWARD_LEFT": [1, 0, 1, 0, 0, 0, 0, 0], "FORWARD_RIGHT": [1, 0, 0, 1, 0, 0, 0, 0],
    "SHOOT": [0, 0, 0, 0, 0, 0, 1, 0], "USE": [0, 0, 0, 0, 0, 0, 0, 1],
}
SYSTEM = (
    "You play Doom (1993), map E1M1, in first person. Goal: reach the exit switch and press it. Each turn you get the "
    "current frame and a readout. Rules, in order:\n"
    "1. An enemy in the CENTER of view: SHOOT. An enemy left or right: turn toward it.\n"
    "2. The readout says STUCK or the wall ahead is BLOCKED: turn toward the side the readout calls open.\n"
    "3. Follow the waypoint: if it is more than 20 degrees to one side, turn that way (FORWARD_LEFT / FORWARD_RIGHT "
    "while there is room ahead, else TURN_LEFT / TURN_RIGHT); when it is ahead, FORWARD.\n"
    "4. A door or switch right in front of you (wall BLOCKED, waypoint ahead): USE.\n"
    "Reply with exactly one action word from: " + ", ".join(ACTIONS) + ". No other text."
)


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def setup_game():
    g = vzd.DoomGame()
    g.set_doom_game_path(WAD)
    g.set_doom_map("E1M1")
    g.set_doom_skill(2)
    g.set_screen_resolution(vzd.ScreenResolution.RES_320X240)
    g.set_screen_format(vzd.ScreenFormat.RGB24)
    g.set_render_hud(True)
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


def bearing(x, y, ang, tx, ty):
    rel = (math.degrees(math.atan2(ty - y, tx - x)) - ang + 540) % 360 - 180      # + = to the left
    return "ahead" if abs(rel) < 20 else (f"{abs(rel):.0f} degrees to your left" if rel > 0 else f"{abs(rel):.0f} degrees to your right")


def space(depth):
    """How far the walls are in the left, center and right thirds of the view (depth buffer, middle rows)."""
    band = depth[100:150]
    raw = [int(np.median(band[:, a:b])) for a, b in ((0, 107), (107, 213), (213, 320))]
    word = lambda d: "BLOCKED" if d < BLOCKED else ("near" if d < NEAR else "open")
    return raw, f"Walls: left {word(raw[0])}, ahead {word(raw[1])}, right {word(raw[2])}."


def readout(state, visited, route, trail):
    x, y, ang, hp, ammo, kills = state.game_variables
    wp = route.waypoint(x, y)
    if wp:
        tx, ty, left = wp
        goal = (f"Waypoint (route to the exit): {bearing(x, y, ang, tx, ty)}, {math.dist((x, y), (tx, ty)):.0f} units. "
                f"Path left to the exit: {left:.0f} units.")
    else:
        goal = "Waypoint unknown here: explore toward open space."
    raw, walls = space(state.depth_buffer)
    stuck = len(trail) >= 3 and math.dist(trail[-3], (x, y)) < 16
    trail.append((x, y))
    seen = []
    for l in state.labels or []:
        if l.object_name in ("DoomPlayer",):
            continue
        cx = l.x + l.width / 2
        pos = "left" if cx < 107 else ("center" if cx < 213 else "right")
        seen.append(f"{l.object_name} ({pos})")
    cell = (int(x // 256), int(y // 256))
    return (f"Health {hp:.0f}, ammo {ammo:.0f}, kills {kills:.0f}. {goal} {walls} "
            f"{'STUCK: you have not moved for 3 turns. ' if stuck else ''}"
            f"Enemies and items in view: {', '.join(seen) or 'none'}. "
            f"{'You have been here many times.' if visited.get(cell, 0) > 6 else ''}"), cell, raw


def png_b64(frame):
    return base64.b64encode(iio.imwrite("<bytes>", frame, extension=".jpg", quality=75)).decode()


def ask(frame, text, history):
    body = {
        "model": MODEL,
        "temperature": 0.3,
        "max_tokens": 1500,
        "reasoning": {"effort": REASONING},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": [
                {"type": "text", "text": f"Last actions: {', '.join(history[-8:]) or 'none'}.\n{text}"},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + png_b64(frame)}},
            ]},
        ],
    }
    req = urllib.request.Request(BASE + "/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + KEY})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                choice = json.load(r)["choices"][0]
            answer = (choice["message"].get("content") or "").upper()
            for word in sorted(ACTIONS, key=len, reverse=True):       # FORWARD_LEFT before FORWARD
                if word in answer:
                    return word
            log(f"unparsed answer (finish {choice.get('finish_reason')}, "
                f"reasoning {len(choice['message'].get('reasoning') or '')} chars): {answer[:120]!r}")
            return random.choice(["TURN_LEFT", "TURN_RIGHT"])          # never walk blind into a wall
        except Exception as e:                                       # budget out, timeout, provider error
            log(f"model call failed ({attempt + 1}/3): {e}")
            if getattr(e, "code", None) in (402, 429) and attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
    return random.choice(["TURN_LEFT", "TURN_RIGHT"])


def main():
    g = setup_game()
    route = Route(WAD, "E1M1")
    frames, history, visited, trail = [], [], {}, []
    outcome, step = "timeout", 0
    for step in range(1, MAX_STEPS + 1):
        if g.is_episode_finished():
            break
        s = g.get_state()
        text, cell, raw = readout(s, visited, route, trail)
        visited[cell] = visited.get(cell, 0) + 1
        try:
            action = ask(s.screen_buffer, text, history)
        except Exception as e:
            log("giving up on the model:", e)
            outcome = "no-budget"
            break
        history.append(action)
        log(f"step {step}: {action} | depth {raw} | {text}")
        g.set_action(ACTIONS[action])
        for _ in range(TICS):
            g.advance_action(1)
            if g.is_episode_finished():
                break
            frames.append(g.get_state().screen_buffer.copy())
    if g.is_episode_finished():
        outcome = "dead" if g.is_player_dead() else "exit"
    tics = g.get_episode_time()
    kills = g.get_game_variable(vzd.GameVariable.KILLCOUNT)
    g.close()

    result = f"E1M1 {outcome} | {step} steps, {tics} tics, {kills:.0f} kills"
    log(result)
    subprocess.run([shutil.which("ooz-bridge") or "/opt/ooz/bin/ooz-bridge", "post", CHANNEL, result], check=False, stdout=sys.stderr)

    imageio.mimwrite("/work/game.mp4", frames or [np.zeros((240, 320, 3), np.uint8)], fps=35,
                     codec="libx264", quality=5, macro_block_size=8)
    video = open("/work/game.mp4", "rb").read()
    log(f"video: {len(frames)} frames, {len(video) // 1024} KB")
    sys.stdout.write(base64.b64encode(video).decode())
    sys.stdout.flush()


if __name__ == "__main__":
    main()
