# Documentation screenshots

`generate_screenshots.py` takes the pictures of the README and the user guide in a
real browser. It uses the environment of the browser tests:

```bash
uv sync --locked
uv run --no-sync playwright install chromium
uv run --no-sync python docs/scripts/generate_screenshots.py
```

It writes a dark and a light PNG (2880 × 1800 pixels) for each picture to
`docs/assets/screenshots/`; `--only overview` takes one picture, `--output FOLDER`
writes elsewhere. Look at the pictures before you commit them. Pixels can differ
between graphics drivers, so CI does not compare them.

The detector is synthetic: `demo_detector.py` writes its GDML, and with `--changed` a
second version for the comparison. It is made for the pictures and is not a model of
a real experiment.
