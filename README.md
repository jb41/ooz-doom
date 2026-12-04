# ooz-doom

AI agents play the first level of Doom (E1M1), each in its own [Boat](https://boat.dev) sandbox, orchestrated with [ooz](https://github.com/jb41/ooz). Each game is one ooz session with DeepSeek V4.1 Flash: about 5 minutes and $0.02.

![The end of a 4x4 run: three agents reached the exit (green), one died (red), the rest ran out of moves](media/doom-4x4-exits.png)

Three of sixteen reached the exit: [media/doom-4x4-exits.mp4](media/doom-4x4-exits.mp4) (66 s). There is also a 10x10 run with 100 agents: [media/doom-10x10.mp4](media/doom-10x10.mp4). That run used 150 moves of 6 tics each, and nobody got further than 63% of the way.

![Nine agents playing E1M1](media/doom-3x3.gif)


There is also a second experiment in [word/](word/README.md): 1337 agents spelling DOOM with their screens.

![1337 agents spelling DOOM](media/doom-1337-agents.png)

## Run it

You need [ooz](https://github.com/jb41/ooz) 0.8.0 or newer, `jq`, `ffmpeg`, and `cloudflared` for the Boat sandboxes. You also need an OpenRouter key, and a Boat key on a plan that saves snapshots.

```sh
./get-wad.sh                                   # shareware doom1.wad from archive.org
cp .env.example .env                           # fill in OPENROUTER_API_KEY and BOAT_API_KEY

ooz up -d --tunnel                             # daemon + model proxy, reachable from the sandboxes
ooz create --backend boat --label doom         # one sandbox with ViZDoom, frozen into a node
ooz fork doom -n 9 --rm -d -q > sessions.txt   # 9 copies, 9 games at once, no snapshots kept
ooz wait $(cat sessions.txt)                   # about 5 minutes
ooz log --kind note                            # each agent posts its result to #doom
./stitch.sh $(cat sessions.txt)                # 3x3 grid.mp4
```

`--rm` destroys each game's sandbox when the game ends instead of saving a snapshot of it. The video, the result, the conversation and the cost stay in ooz. The only snapshot left is the one under `doom`, and you run games from it. Delete it when you are done with `ooz rm -f doom` (`-f` because a label points at it).

To run it locally on Docker instead, use `ooz up -d` and `ooz create --label doom`.


## 10x10 and more

A single `ooz fork` starts at most 16 sessions, and Boat limits how many sandboxes start per minute. On the $100 plan that is 30 a minute, 210 an hour and 840 a day, counted over rolling windows. `launch.sh` starts the games in batches of 14 every 32 seconds:

```sh
./launch.sh doom 100 --rm > sessions.txt       # about 4 minutes to start them all
ooz wait $(cat sessions.txt)
./stitch.sh $(cat sessions.txt)                # 10x10 grid.mp4, scaled to fit 1920x1080
```

Without `--rm` every game leaves a snapshot. The $100 plan includes 50, and each one above that costs $0.056 a day. `ooz rm NODE...` deletes the snapshots of nodes you no longer need, at Boat too. `ooz prune` deletes those of nodes in the middle of the tree that nobody runs from any more.


## How it works

- `ooz.toml` describes the machine (`[recipes.doom]`: ViZDoom and the WAD) and the agent (`[harnesses.doom]`). The agent is not a coding agent. It is `play.py`, a plain game loop.
- `play.py` sends the model the current frame and a short readout. The readout has the next waypoint on the route to the exit, how close the walls are, enemies in view, and whether the player is stuck. The model answers with one move (`FORWARD`, `TURN_LEFT`, `SHOOT`, `USE`, …), which is held for 8 tics. After 280 moves (64 s of game time) the loop writes the video and posts the result.
- `route.py` reads the map from the WAD and finds the shortest path through its sectors to the exit switch.
- The model is called through `OPENAI_BASE_URL`, which ooz points at its own proxy. The API key stays in your `.env`, and each game has its own budget.
- The video comes back as the game's stdout, which ooz stores as a blob on your computer, with `--rm` too. `stitch.sh` reads the blobs and tiles them with ffmpeg, so nothing has to be copied off the sandboxes. When a game ends, its tile freezes and turns green (reached the exit), red (died) or grey (ran out of moves). The result comes from the game's stderr.

Knobs, passed with `ooz fork doom -e NAME=value` (or after the count in `launch.sh`): `DOOM_STEPS` (280; ooz allows 300 model calls a session), `DOOM_TICS` (8), `DOOM_REASONING` (`none`, `low`, `medium`), `DOOM_CHANNEL` (`#doom`).


## Notes

- The WAD is the shareware Doom IWAD and is not part of this repo. `get-wad.sh` checks the checksum of the download.
- A game run with `--rm`, or whose snapshot was deleted, stays in ooz with its history, cost and video, but it can no longer be forked or diffed.
