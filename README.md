# claude-code-agent-toolkit

Small, battle-tested tools from a one-person **"agent company"** built with [Claude Code](https://claude.com/claude-code): an orchestrator plus specialised agents (content selection, voice + video editing with Remotion/FFmpeg, YouTube automation, lead finding) that each follow their own skill files.

These are the pieces that turned out to be reusable across agents and channels.

| Tool | What it does |
|---|---|
| `tools/channel_finder.py` | Finds YouTube channels for a niche: searches (YouTube Data API, falls back to the public results page when the quota runs out), scores channels by median views, upload frequency and niche-keyword ratio, and optionally lets Gemini watch two videos per channel to confirm they really fit. |
| `tools/voice_cut.py` | Cuts TTS / voice-over audio for vertical Shorts: removes long silences and overlaps blocks by 1 frame (CapCut style) **without eating word endings** — tails and soft word starts are protected. Writes a block map so subtitles and cuts can be re-timed. |
| `tools/chrome_lock.py` | A single cross-process lock for a shared Playwright/Chrome profile, so several browser agents (image generation, uploads) can take turns instead of crashing into each other. Stale locks clean themselves up. |

## Usage

```bash
# channel finder (YOUTUBE_API_KEY, optional GEMINI_API_KEY in env or .env)
python tools/channel_finder.py queries.txt out/ --kelime "iq,fooled,genius,explained" --gun 30 --kisa --izle 10 \
  --soru "Is this a narrated football Shorts explaining a single play?"

# voice cut (ffmpeg on PATH or FFMPEG=/path/to/ffmpeg)
python tools/voice_cut.py work/ --girdi voice_raw.mp3 --cikti voice.wav

# chrome lock
python tools/chrome_lock.py durum            # who holds the profile
python tools/chrome_lock.py sar -- python my_browser_script.py
```

Comments and option names are partly Turkish (the system is built for Turkish content); PRs that translate them are welcome.

## License

MIT
