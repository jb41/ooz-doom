# A word written by a swarm

Every agent is one tile of a video wall and plays its own game of E1M1. Together their screens spell a word: ink tiles end on a dark screen, paper tiles on a bright one. Nobody tells them which tiles are ink. A council of type designers proposes fonts on the board, everyone votes, and the winning bitmap becomes the plan. Then each agent walks out of the first room, roams the map and settles where its screen matches. Every video has the same length, so the last frames of the wall are the photo.

![1337 agents spelling DOOM: the last frame of the wall](../media/doom-1337-agents.png)

DOOM on 64x21 with 1337 agents on Boat: [../media/doom-1337-agents.mp4](../media/doom-1337-agents.mp4) (68 s). 1257 of the 1337 tiles were on target in the last frame (94%), for $50.10 in model calls. The council had 13 fonts to choose from, from "bold Didone-ish serif" to "bold italic slab", and picked "bold rounded block with a V-notch M". All 1337 started in 66 minutes, at Boat's hard limit of 1260 starts an hour (see "1337 tiles" below).

![225 agents spelling DOOM: the last frame of the wall](../media/doom-word-25x9.png)

DOOM on 25x9 with 225 agents on Boat: [../media/doom-word-25x9.mp4](../media/doom-word-25x9.mp4) (68 s). 204 of the 225 tiles were on target in the last frame (91%), for $6.07 in model calls. The council had 9 fonts to choose from, among them "tall rounded block" and "slanted italic 5x7", and picked a padded 5x7 because, in one voter's words, "blank top/bottom rows keep it off the tile seams, even 1-col gaps stop the letters merging, and the 5-wide peaked M stays an M rather than thinning to a W".


## Run it

From the repository root, after `./get-wad.sh` and `.env` (see the main README). ooz runs on a server here, because above about 200 agents a free Cloudflare tunnel answers 429 (see Notes):

```sh
ooz up -d                                             # on a server with [daemon] and [proxy] public_url set
ooz create --backend boat --harness pixel --model or-fast/deepseek/deepseek-v4.1-flash-1017 --label word
PER_MIN=60 ./word/launch-word.sh word 25 9 DOOM --rm --timeout 30m --task pixel -e PLAN_CHANNEL='#doom' > sessions.txt
ooz wait $(cat sessions.txt)                          # 10 to 25 minutes
ooz log --kind note                                   # the council and the votes on #doom
./word/stitch-word.sh 25 $(cat sessions.txt)          # word.mp4, holding the photo for 4 s at the end
ooz rm -f word                                        # delete the base snapshot at Boat
```

A first try on your computer: `ooz up -d`, `ooz create --harness pixel --label word`, then `PER_MIN=600 ./word/launch-word.sh word 12 5 HI --rm --task pixel > sessions.txt` (60 agents, about $1.70; 57 of 60 on target in our run).

`launch-word.sh` starts one agent per tile with its coordinates (`PIXEL_ROW`, `PIXEL_COL`, `GRID_W`, `GRID_H`, `WORD`). The starts overlap, because a start on Boat takes about 17 s, and a new one begins every 60/`PER_MIN` seconds. It keeps each tile's session ID in `tiles/`, so running it again fills only the tiles that failed, for example the ones Boat refused at its hourly start limit. A fifth argument leaves the last row short, e.g. `1337` on 64x21. The photo is taken in game time, so tiles that start later still land on the same last frame.


### 1337 tiles

1337 is 64x21 with a short last row (57 tiles). The same commands, with the count as the fifth argument and the stitch done row by row:

```sh
PER_MIN=25 ./word/launch-word.sh word 64 21 DOOM 1337 --rm --timeout 30m --task pixel -e PLAN_CHANNEL='#doom' > sessions.txt
ooz wait $(cat sessions.txt)
JOBS=6 ./word/stitch-big.sh 64 $(cat sessions.txt)     # word-4k.mp4 (3840x924) and word.mp4 (1920x462)
```

- **Boat's limits.** The $100 plan allows 300 sandboxes at once and charges extra starts above 30 a minute, 210 an hour and 840 a day, up to 6 times the hour's limit: past 1260 starts in an hour it refuses them ("You used all 1,260 sandbox starts allowed in the last hour, extra starts included"). At 25 a minute we hit that after about 50 minutes; the last 78 tiles started as the first ones left the window. Run `launch-word.sh` again, or in a loop, until `tiles/` has every tile: it starts only the missing ones.
- **The council on a wide wall.** A 64x21 bitmap is 21 rows of 64 characters, and models miscount a row by a character or two, so `pixel.py` pads or cuts a row that is off by up to 3 and fills a missing row or two at the bottom. Drawing it takes long reasoning: plan calls get up to 20000 tokens on walls above 400 tiles, and the designers' calls are what made this run cost $0.037 a tile instead of $0.027.
- **The server.** ooz ran on an 8-vCPU, 16 GB server: up to about 130 agents at once, 7 GB of memory at the end. `stitch-big.sh` shrinks every clip to 60x44, lays each row side by side and stacks the rows, since one ffmpeg cannot open 1337 videos.


## How it works

- **The council.** `word/pixel.py` tells every agent that tile (0, 0) is the top-left corner, rows grow downward and columns to the right. The first 12 tiles (`DESIGNERS`) are type designers: they propose distinctive pixel fonts for the word (bold, serif, rounded, italic, stencil...), review each other and vote. Everyone else votes and says why in a line. The contest runs for 3 minutes after the first proposal (`DESIGN_S`), each tile's latest vote counts, and then the bitmap with the most votes minus objections becomes the plan. Tiles that start after that read the elected plan and make no plan calls.
- **The game.** Each move gets the frame and a readout: the screen's brightness, also by left/centre/right thirds, the weapon left out; the target (ink at 28 or less, paper at 85 or more, out of 255); how long it has been on target; the way out of the first room (until it is out); walls ahead from the depth buffer; enemies in view. The agent must leave the first room and must not die (it shoots back).
- **The lock.** After 5 moves on target in a row (`LOCK_AFTER`), the harness holds the pose itself and stops asking the model, until something attacks the agent. So no tile drifts off its spot, and a game that found its spot finishes in seconds.
- **The photo.** 280 moves of 8 tics, so every video is 64 s long. After 25 minutes of wall time (`DOOM_WALL_LIMIT`) the agent stops asking the model and holds for its remaining moves, so its video keeps the same length.
- **The model.** DeepSeek V4.1 Flash with `reasoning: low`, through `or-fast` in `ooz.toml`: OpenRouter routed to the host with the lowest latency for each call. Without reasoning, the agents drew O or C for D and all agreed to it.

Knobs, passed with `-e NAME=value`: `PLAN_CHANNEL` (`#plan`), `INK_MAX` (28), `PAPER_MIN` (85), `DESIGNERS` (12), `DESIGN_S` (180), `LOCK_AFTER` (5), `DOOM_STEPS` (280), `DOOM_TICS` (8), `DOOM_WALL_LIMIT` (1500 s), `DOOM_REASONING` (`low`), `MOVE_TOKENS` (3000), `PLAN_TOKENS` (4000), `PLAN_CALLS` (12), `PLAN_EVERY` (6), `CAMERA` (off), `HINT_AFTER` (0, off).


## What we tried

| run | on target | what changed |
|---|---|---|
| D on 5x5, 25 agents, Docker | 23/25 | `reasoning: low`; without it the plan was always O or C |
| DOOM 25x9, 225 agents, free tunnel | 171/225 (76%) | 769 model calls got a 429 from the tunnel |
| DOOM 25x9, 225 agents, server | 169/225 (75%) | no 429s; every tile that missed was cut off by a 15-minute limit |
| same, with the camera | 161/225 (72%) | agents thought longer and more were cut off |
| HI on 12x5, 60 agents | 48/60 (80%) | council and votes, lock, 25 minutes; the misses never saw their target |
| same, with a compass to dark and bright spots | 42/60 (70%) | its routes led through passages a player cannot take |
| same, thresholds 28/85 | 57/60 (95%) | |
| DOOM 25x9, 225 agents, server | 204/225 (91%) | all of the above; the misses are mostly paper inside the letters |
| DOOM 64x21, 1337 agents, server | 1257/1337 (94%) | a row a few characters off still counts; 20000-token plan calls |

- **The camera** (`word/camera.py`, `-e CAMERA=1`) posts a text picture of the whole wall on #camera every 20 s, built from the agents' status posts on #pixels, and each agent sees it in its readout. It did not raise the score and cost 32% more, but its pictures make a good timelapse: ![the camera's view of the wall](../media/doom-word-camera.gif)
- **The compass** (`-e HINT_AFTER=100`) leads a tile that has not found its target to the nearest dark or bright spot from `word/spots.json`, a light map of E1M1. It is off, because some of its routes cross windows and ledges the map's data shows as open.


## Notes

- **Cost.** About $0.027 a tile in model calls, so about $6 for 25x9: a tile that locks on its spot stops calling the model. On Boat's $100 plan, starts above 30 a minute, 210 an hour or 840 a day (rolling windows) cost $0.03 to $0.07 each from the wallet.
- **More than about 200 agents.** Agents spend almost all their time waiting for the model, so nearly every running agent has a request in flight. A free Cloudflare quick tunnel allows 200 in flight and answers 429 above that. Run ooz on a server and set `[daemon] public_url` and `[proxy] public_url` instead of `--tunnel`: a 4-vCPU, 8 GB server ran 225 agents at once.
- **The light.** Darkness and brightness are rare in E1M1: a screen of 28 or less, or of 85 or more, is reachable in a minority of the map. That is what makes the agents roam and arrive at different times.
- `ooz.toml` sets `[limits] sessions = 300`, since a 25x9 word runs 225 sessions at once.
