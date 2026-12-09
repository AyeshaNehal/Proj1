# Christmas Ferris Wheel

**A snowy Christmas night drawn as 3D ASCII art. It's one Python file and loops seamlessly.**

![Animated ASCII ferris wheel and Christmas tree in falling snow](docs/preview.gif)

<sub>The preview is a reduced 6 fps GIF. Watch the full 20 fps version: [docs/demo.mp4](docs/demo.mp4).</sub>

**▶ [Live demo: ayeshanehal.github.io/Proj1](https://ayeshanehal.github.io/Proj1/)**. It runs in the browser: drag to orbit the camera and type your own message. (See [Publish the live demo](#publish-the-live-demo).)

Everything here is computed, with no image files, sprite sheets or 3D engine. Each frame is drawn as a small grid of coloured pixels. Each pixel then becomes a character: brightness picks the glyph, and the pixel's colour tints it. The same frames can play live in a terminal or be saved as an MP4, GIF or PNG.

## What's in the scene

- **A 3D ferris wheel.** It has two rims with spokes, truss bracing and cross-beams, projected with perspective at a changing angle. It turns once per loop, and its 12 gondolas always hang straight down. Red, green and gold bulbs chase around the rim, and a star glows on the hub.
- **A spinning 3D Christmas tree.** The tree is a tiered cone. Every character inside its outline works out which part of the cone it's showing, so the needles, the spiral of tinsel and the twinkling lights all turn with it. Lights on the far side are hidden behind the tree.
- **Snow in three depth layers.** Far flakes are `.`, middle ones `+` and near ones `*`. Nearer flakes are brighter and fall faster.
- **Parallax.** The camera drifts slowly, and each layer moves by an amount based on its distance. This depth effect is a big part of why the scene reads as 3D.
- **Children playing in the snow.** Two children have a snowball fight: a throw every 3 seconds, the ball flying in an arc and bursting into a puff. One child pulls a sibling across the scene on a sled, and another waves beside a snowman in a top hat and scarf.
- **Fairy lights.** Strings of twinkling bulbs hang between the tree, the lamp post and a second pole, and across the rooftops of the town. Each wire sags in a curve, and a wave of brightness runs along each string.
- **Santa's sleigh and shooting stars.** The sleigh, with Rudolph's glowing nose, crosses in front of the moon once per loop, trailing sparkles. Two shooting stars streak across the sky.
- **The rest of the night:** a moon with craters, a faint aurora, twinkling stars, a hillside town with flickering windows and a church steeple, a lamp post lighting up the snow, presents under the tree and a caption that cycles through colours.

## Run it

```bash
pip install -r requirements.txt
python christmas_ferris_wheel.py            # play live in the terminal (Ctrl+C to quit)
```

You need a terminal with 24-bit colour, such as Windows Terminal, iTerm2 or most Linux terminals. The animation sizes itself to fit the window.

```bash
python christmas_ferris_wheel.py --export loop.mp4                 # save the full loop as video
python christmas_ferris_wheel.py --export loop.gif --cols 130 --fps 6 --colors 48
python christmas_ferris_wheel.py --png frame.png --at 6.5          # one frame as a still image
```

| Option | Default | What it does |
|---|---|---|
| `--cols N` | fits the terminal / 180 when exporting | width in characters (230 or more switches to larger gondola drawings) |
| `--fps N` | 20 | frames per second |
| `--export FILE` | | saves the loop as a `.mp4` (uses `imageio-ffmpeg`) or a `.gif` |
| `--png FILE` / `--at SECONDS` | `--at 6` | saves one frame as an image |
| `--font-size N` | 12 | character size in exported images |
| `--colors N` | 128 | number of colours in a GIF (fewer gives a smaller file) |
| `--no-text` | | hides the "MERRY CHRISTMAS" caption |

## Browser version

[`docs/index.html`](docs/index.html) is the same renderer ported to plain JavaScript, in one file with no libraries and no build step. Open it directly or host it anywhere. It adds a few things the terminal version doesn't have:

- **Drag (or use ← →) to orbit.** This turns the wheel and the tree in 3D and shifts every layer's parallax.
- **Type your own message** for the caption.
- **Detail levels** from 100 to 220 characters wide, an on/off switch for the pixel tiles, and pause with **Space**.

Each frame fills a typed-array pixel grid. Every printable character is drawn once, in white, into a small mask when the page loads. Each frame is then built in one pixel buffer: a dim tile of each cell's colour with its character's mask blended on top, sent to the screen with a single `putImageData` call. This is about 10 times faster than drawing each character with `fillText`, and it runs at 60 fps.

### Publish the live demo

1. Push this repo to GitHub.
2. Go to **Settings → Pages → Build and deployment**, choose **Deploy from a branch**, then pick branch `main` and folder `/docs`.
3. After about a minute the demo is live at [https://ayeshanehal.github.io/Proj1/](https://ayeshanehal.github.io/Proj1/). If you rename the repo, update the link to match.

## How it works

```mermaid
flowchart LR
    A["Scene at time t<br/>(3D geometry, particles)"] --> B["Canvas<br/>RGB pixel grid + glyph overrides"]
    B --> C["resolve()<br/>brightness → glyph<br/>colour → tint"]
    C --> D["Terminal<br/>ANSI 24-bit colour"]
    C --> E["Rasterizer<br/>glyph atlas → image"]
    E --> F["MP4 / GIF / PNG"]
```

**1. The design space.** The scene is laid out on a 160 × 128 grid of square units, which is separate from the output size. Terminal characters are roughly twice as tall as they are wide, so the canvas takes samples twice as far apart vertically. Circles stay round at any width.

**2. 3D projection.** Every point on the wheel is first placed relative to the wheel itself as `(R·cos θ, R·sin θ, ±D)`. It is then turned about the vertical axis by the yaw angle ψ and divided by its depth to add perspective:

```
x' = x·cos ψ − z·sin ψ      z' = x·sin ψ + z·cos ψ      scale = d / (d + z')
```

The depth `z'` also controls brightness, so the back of the wheel is dimmer than the front. Things are drawn from back to front: back legs → back rim → cross-beams → gondolas (sorted by depth) → front rim → hub star. Nearer parts are drawn last, so they cover what's behind them.

**3. The cone that "spins".** For each pixel inside the tree's outline, `asin(offset / radius)` gives the angle around the cone that the pixel is looking at. Feeding that angle, minus the current spin, into the needle pattern makes the tree look like it's turning. The pixels never actually move. Lights and tinsel are points on the cone's surface, and they're drawn only while they face the camera.

**4. A seamless loop.** Everything that moves is a function of `t` that repeats a whole number of times in the 24-second loop. Snowflakes fall a whole number of screen heights and twinkles complete a whole number of cycles. The wheel and tree each turn exactly once. So frame 480 is the same as frame 0, and the video loops with no visible jump.

**5. From pixels to characters.** Brightness is mapped onto the ramp `" .,:;-~=+*ox%#@"`, with a little fixed noise mixed in to soften the bands between levels. Some objects choose their own characters instead: lines use `- / | \` depending on their angle, and gondolas, stars and the lamp are small hand-drawn sprites. The colour keeps the pixel's hue but is brightened, because the glyph already shows how bright it is.

**6. Making it fast.** Every full-screen step (sky, hills, the tree, glow effects) runs as numpy array maths on the whole grid at once, never pixel by pixel in Python. Glow effects only touch the area around their light. A 160 × 64 frame renders and encodes in about 25 ms. For video, each character is drawn once into a glyph atlas, and frames are built by indexing into it and then sent straight to ffmpeg.

## Project layout

```
christmas_ferris_wheel.py   the whole thing: Canvas, Scene, terminal player, exporter
docs/index.html             browser version (served by GitHub Pages)
docs/preview.gif            README preview
docs/demo.mp4               full-quality loop (1260×1014, 20 fps)
docs/still.png              a single frame
```

## Requirements

Python 3.9 or newer, `numpy`, `Pillow`, and `imageio-ffmpeg` for MP4 export. It runs on Windows, macOS and Linux.
