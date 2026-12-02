# ooz-doom

Nine AI agents play the first level of Doom (E1M1), each in its own [Boat](https://boat.dev) sandbox, orchestrated
with [ooz](https://github.com/jb41/ooz). Each game takes about 2 minutes and costs about 1¢ with DeepSeek V4.1 Flash.

![Nine agents playing E1M1](media/doom-3x3.gif)

https://github.com/user-attachments/assets/d615ee82-0a5d-40d9-aab0-868884b976f6
The full run: [media/doom-3x3.mp4](media/doom-3x3.mp4) (26 s, 3x3).

## Run it

You need [ooz](https://github.com/jb41/ooz), `jq`, `ffmpeg`, and `cloudflared` for the Boat sandboxes. You also need
an OpenRouter key, and a Boat key on a plan that saves snapshots.

```sh
./get-wad.sh                                   # shareware doom1.wad from archive.org
cp .env.example .env                           # fill in OPENROUTER_API_KEY and BOAT_API_KEY

ooz up -d --tunnel                             # daemon + model proxy, reachable from the sandboxes
ooz create --backend boat --label doom         # one sandbox with ViZDoom, frozen into a node
ooz fork doom -n 9 -d -q > sessions.txt        # 9 copies, 9 games at once
ooz wait $(cat sessions.txt)                   # about 2-3 minutes
ooz log --kind note                            # each agent posts its result to #doom
./stitch.sh $(cat sessions.txt)                # 3x3 grid.mp4
```

To run it locally on Docker instead, use `ooz up -d` and `ooz create --label doom`.

## How it works

- `ooz.toml` describes the machine (`[recipes.doom]`: ViZDoom and the WAD) and the agent (`[harnesses.doom]`). The
  agent is not a coding agent. It is `play.py`, a plain game loop.
- `play.py` sends the model the current frame and a short readout. The readout has the next waypoint on the route to
  the exit, how close the walls are, enemies in view, and whether the player is stuck. The model answers with one
  move (`FORWARD`, `TURN_LEFT`, `SHOOT`, `USE`, …), which is held for 6 tics. After 150 moves the loop writes the
  video and posts the result.
- `route.py` reads the map from the WAD and finds the shortest path through its sectors to the exit switch.
- The model is called through `OPENAI_BASE_URL`, which ooz points at its own proxy. The API key stays in your `.env`,
  and each game has its own budget.
- The video comes back as the game's stdout, which ooz stores as a blob on your computer. `stitch.sh` reads the blobs
  and tiles them with ffmpeg, so nothing has to be copied off the sandboxes. When a game ends, its tile freezes and
  turns green (reached the exit), red (died) or grey (ran out of moves). The result comes from the game's stderr.

Knobs, passed with `ooz fork doom -e NAME=value`: `DOOM_STEPS` (150), `DOOM_TICS` (6), `DOOM_REASONING`
(`none`, `low`, `medium`), `DOOM_CHANNEL` (`#doom`).

## Notes

- Every game ends with a snapshot of its sandbox. A 3x3 run uses 10: the base node and 9 games, which is what a Boat
  plan includes. Delete the games' snapshots when you have the video.
- The WAD is the shareware Doom IWAD and is not part of this repo. `get-wad.sh` checks the checksum of the download.
