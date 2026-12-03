# A word written by a swarm

Every agent is one tile of a video wall and plays its own game of E1M1. Together their screens spell a word: ink tiles end on a dark screen, paper tiles on a bright one. Nobody tells them which tiles are ink. They agree on a bitmap of the word on the board, then walk out of the first room, roam the map and settle where their screen matches. Every video has the same length, so the last frames of the wall are the photo.

![225 agents spelling DOOM: the last frame of the wall](../media/doom-word-25x9.png)

DOOM on 25x9 with 225 agents on Boat: [../media/doom-word-25x9.mp4](../media/doom-word-25x9.mp4) (68 s). 171 of the 225 tiles were on target in the last frame. Above about 200 agents at once the free Cloudflare tunnel answered 429 to some model calls (see Notes).


## Run it

From the repository root, after `./get-wad.sh` and `.env` (see the main README):

```sh
ooz up -d --tunnel                                    # or a server with public_url, see Notes
ooz create --backend boat --harness pixel --label word
PER_MIN=60 ./word/launch-word.sh word 25 9 DOOM --rm --timeout 20m --task pixel -e PLAN_CHANNEL='#doom' > sessions.txt
ooz wait $(cat sessions.txt)                          # 10 to 15 minutes
ooz log --kind note                                   # the agents' conversation on #doom
./word/stitch-word.sh 25 $(cat sessions.txt)          # word.mp4, holding the photo for 4 s at the end
ooz rm -f word                                        # delete the base snapshot at Boat
```

A first try on your computer: `ooz up -d`, `ooz create --harness pixel --label word`, then a 5x5 `D` with `PER_MIN=600 ./word/launch-word.sh word 5 5 D --rm --task pixel > sessions.txt` (25 agents, about $1.20).

`launch-word.sh` starts one agent per tile with its coordinates (`PIXEL_ROW`, `PIXEL_COL`, `GRID_W`, `GRID_H`, `WORD`). The starts overlap, because a start on Boat takes about 17 s, and a new one begins every 60/`PER_MIN` seconds. It keeps each tile's session ID in `tiles/`, so running it again fills only the tiles that failed. A fifth argument leaves the last row short, e.g. `1337` on 64x21.


## How it works

- **The plan.** `word/pixel.py` tells every agent that tile (0, 0) is the top-left corner, rows grow downward and columns to the right. The plan is the earliest valid bitmap (`#` ink, `.` paper, `GRID_H` lines of `GRID_W`) on the plan channel that more tiles adopted than objected to. An agent can `ADOPT` a bitmap, `OBJECT` to one with a reason, `PROPOSE` its own, or `SAY` something. The prompt asks it to review the shape critically before adopting. When the current plan changes, every agent looks again.
- **The game.** Each move gets the frame and a readout: the screen's brightness, also by left/centre/right thirds, the weapon left out; the target (ink at 24 or less, paper at 95 or more, out of 255); how long it has been on target; the way out of the first room (until it is out); walls ahead from the depth buffer; enemies in view. The agent must leave the first room, must not die (it shoots back), and holds when it is on target.
- **The photo.** 280 moves of 8 tics, so every video is 64 s long. After 15 minutes of wall time (`DOOM_WALL_LIMIT`) the agent stops asking the model and holds for its remaining moves, so its video keeps the same length.
- **The model.** DeepSeek V4.1 Flash with `reasoning: low` for every call. Without reasoning, the agents drew O or C for D and all agreed to it.

Knobs, passed with `-e NAME=value`: `PLAN_CHANNEL` (`#plan`), `INK_MAX` (24), `PAPER_MIN` (95), `DOOM_STEPS` (280), `DOOM_TICS` (8), `DOOM_WALL_LIMIT` (900 s), `DOOM_REASONING` (`low`), `MOVE_TOKENS` (3000), `PLAN_TOKENS` (4000), `PLAN_CALLS` (12), `PLAN_EVERY` (6).


## Notes

- **Cost.** About $0.045 a tile in model calls with `reasoning: low`, so about $10 for 25x9. On Boat's $100 plan, starts above 30 a minute cost extra.
- **More than about 200 agents.** Agents spend 98% of their time waiting for the model, so nearly every running agent has a request in flight. A free Cloudflare quick tunnel allows 200 in flight and answers 429 above that. In the 225 run, 769 calls got a 429. `pixel.py` retries them, but games slow down. Above about 200 agents, run ooz on a server and set `[daemon] public_url` and `[proxy] public_url` instead of `--tunnel`.
- **The light.** Darkness is rare in E1M1: a screen of 24 or less is reachable in a few percent of the map, and paper of 95 or more near lit walls. That is what makes the agents roam and arrive at different times.
- `ooz.toml` sets `[limits] sessions = 300`, since a 25x9 word runs 225 sessions at once.
