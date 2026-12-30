# GIF script — the 15-second launch recording

**Tool:** ScreenToGif (Windows) · 30 fps · 640×360 terminal · dark theme.

## Setup

```powershell
cd "D:\Volume E\PROJECTS\AgentGuard"
$env:PYTHONPATH = "."
# clear scrollback, set prompt short:
cls; function prompt { "$ " }
```

Font: JetBrains Mono / Fira Code, 14pt. Terminal background: `#0d1117`. Single window, no tabs.

## The take (15 seconds)

**Start recording. Then paste these two commands with a 2-second gap between them.**

```powershell
python examples/gif_demo_charge.py
```

Wait for output to settle. 1-second pause. Stop recording.

## Expected output on screen

```
$ python examples/gif_demo_charge.py

AgentGuard — charge_card demo

  --- WITHOUT AgentGuard ---
  Agent A: charge_card(Ada, $500)
    -> charge ch_0001 completed
    !! network dropped the ack !!
  Agent B retries: charge_card(ADA, $500)
    -> charge ch_0002 completed
  Result: 2 charges, $1000

  --- WITH AgentGuard ---
  Agent A: charge_card(Ada, $500)
    -> charge ch_0001 completed
    !! network dropped the ack !!
  Agent B retries: charge_card(ADA, $500)
    -> replayed ch_0001 (no second charge)
  Result: 1 charge, $500

$
```

## Save as

- `docs/demo.gif` — committed, embedded in README above the fold:
  ```markdown
  ![AgentGuard demo: 2 charges → 1 charge](docs/demo.gif)
  ```
- `docs/demo-poster.png` — single frame at the "Result: 1 charge, $500" line, for the HN post thumbnail.

## Checks before posting

- [ ] File size under 2 MB (GitHub inlines it in markdown).
- [ ] Loops cleanly (ScreenToGif → Image Options → Repeat Forever).
- [ ] Final frame holds for ~1 second so viewers finish reading.
- [ ] Text is legible at the smallest render size (HN mobile ≈ 350 px wide).

## If you need a second take

The script is idempotent-safe to run twice. SQLite store is `:memory:` so no state carries over.
