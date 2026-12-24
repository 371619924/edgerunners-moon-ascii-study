"""Render a vertical study of @sungurcasina's Edgerunners — The Moon Reel."""

import argparse
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont

import edgerunners_moon as moon


WIDTH, HEIGHT = 720, 1280
TOP_HEIGHT = 768
ROW_HEIGHT = 21
PANE_BG = (13, 13, 14)
ROOT = Path(__file__).resolve().parent
TOKEN = re.compile(r"#[^\n]*|\b(?:def|return|for|in|if|else|with|as|True|None)\b|\b\d+(?:\.\d+)?\b")


def font(size):
    for name in ("consola.ttf", "Menlo.ttc", "DejaVuSansMono.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def locate(lines, pattern):
    return next(index for index, line in enumerate(lines) if pattern in line)


class CodePanel:
    def __init__(self, script):
        lines = script.read_text(encoding="utf-8").splitlines()
        sections = ["target_h = max", "d_vis = 1.0", "frac = (idx_f - i0)",
                    "masks = mask_atlas", "zoom = 1.0", "end_fade = 1.0"]
        self.anchors = [locate(lines, section) for section in sections]
        self.font = font(14)
        self.char_width = self.font.getlength("m")
        self.lines = lines
        self.image = Image.new("RGB", (WIDTH, len(lines) * ROW_HEIGHT), PANE_BG)
        pen = ImageDraw.Draw(self.image)
        for index, line in enumerate(lines):
            self.draw_row(pen, line, index, index * ROW_HEIGHT, active=False)

    def draw_row(self, pen, line, index, y, active):
        lead = "›" if active else " "
        pen.text((40, y + 2), f"{lead} {index + 1:3d}", font=self.font,
                 fill=(192, 209, 229) if active else (91, 92, 97))
        x = 99
        column_limit = int((WIDTH - x - 12) / self.char_width)
        visible = line if len(line) <= column_limit else line[:column_limit - 1] + "…"
        pen.text((x, y + 2), visible, font=self.font, fill=(214, 218, 219) if active else (159, 162, 164))
        for match in TOKEN.finditer(visible):
            item = match.group()
            if item.startswith("#"):
                ink = (114, 132, 111)
            elif item[0].isdigit():
                ink = (179, 162, 133)
            else:
                ink = (142, 167, 195)
            pen.text((x + match.start() * self.char_width, y + 2), item, font=self.font, fill=ink)

    def paste(self, frame, time, duration):
        elapsed = time / duration * 15.0
        position = self.anchors[0] + 0.65 * elapsed
        transitions = [(2.75, 3.55), (5.8, 6.7), (7.9, 8.45), (10.6, 11.6), (12.9, 13.8)]
        for left, right, start, end in zip(self.anchors, self.anchors[1:],
                                           [pair[0] for pair in transitions], [pair[1] for pair in transitions]):
            position += (right - left) * moon._smoothstep((elapsed - start) / (end - start))
        selected = min(len(self.lines) - 1, round(position))
        top = int(max(0, position - 8) * ROW_HEIGHT)
        y = TOP_HEIGHT + 26
        view = self.image.crop((0, top, WIDTH, top + HEIGHT - y))
        highlight_y = selected * ROW_HEIGHT - top
        panel_pen = ImageDraw.Draw(view)
        panel_pen.rectangle((0, highlight_y, WIDTH, highlight_y + ROW_HEIGHT - 1), fill=(45, 68, 90))
        self.draw_row(panel_pen, self.lines[selected], selected, highlight_y, active=True)
        frame.paste(view, (0, y))


def ffmpeg_path():
    existing = shutil.which("ffmpeg")
    if existing:
        return existing
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError) as error:
        raise RuntimeError("Install imageio-ffmpeg or pass --windows-encoder PATH.") from error


class ReelEncoder:
    """Accept the upstream renderer's RGB frames and write the vertical composite."""

    def __init__(self, output, config, windows_encoder, preview_dir):
        self.config = config
        self.panel = CodePanel(ROOT / "edgerunners_moon.py")
        self.frame_index = 0
        self.total = round(config.duration * config.fps)
        self.preview_dir = preview_dir
        self.preview_frames = {round(self.total * fraction) for fraction in (0, 0.32, 0.55, 0.88)}
        self.background = Image.new("RGB", (WIDTH, HEIGHT), PANE_BG)
        pen = ImageDraw.Draw(self.background)
        pen.line((0, TOP_HEIGHT, WIDTH, TOP_HEIGHT), fill=(55, 55, 57))
        pen.text((47, TOP_HEIGHT + 9), "edgerunners_moon.py", font=font(14), fill=(143, 144, 146))
        self.heading_font = font(16)
        self.credit_font = font(15)
        if windows_encoder:
            command = [windows_encoder, str(WIDTH), str(HEIGHT), str(config.fps), str(output)]
        else:
            command = [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-f", "rawvideo",
                       "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(config.fps),
                       "-i", "-", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
                       "-movflags", "+faststart", str(output)]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE)
        self.stdin = self

    def write(self, raw):
        frame = self.background.copy()
        scene = Image.frombytes("RGB", (self.config.width, self.config.height), raw)
        frame.paste(scene.resize((WIDTH, TOP_HEIGHT), Image.Resampling.LANCZOS))
        pen = ImageDraw.Draw(frame)
        pen.text((48, 35), "EDGERUNNERS · THE MOON", font=self.heading_font, fill=(203, 206, 205))
        pen.text((WIDTH - 46, 35), "@sungurcasina", font=self.credit_font, fill=(175, 177, 178), anchor="ra")
        self.panel.paste(frame, self.frame_index / self.config.fps, self.config.duration)
        if self.preview_dir and self.frame_index in self.preview_frames:
            frame.save(self.preview_dir / f"frame-{self.frame_index:04d}.png")
        self.process.stdin.write(frame.tobytes())
        if self.frame_index % (2 * self.config.fps) == 0:
            print(f"Rendered {self.frame_index + 1}/{self.total} frames", flush=True)
        self.frame_index += 1

    def close(self):
        self.process.stdin.close()

    def wait(self):
        return self.process.wait()

    def kill(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("edgerunners-the-moon.mp4"))
    parser.add_argument("--reference", type=Path, default=ROOT / "edgerunners_moon_ref.jpg")
    parser.add_argument("--duration", type=float, default=15.0)
    parser.add_argument("--fps", type=int, default=60)
    parser.add_argument("--windows-encoder", help="path to the optional native Windows encoder")
    parser.add_argument("--preview-dir", type=Path, help="save four diagnostic PNG stills")
    args = parser.parse_args()
    if not 0 < args.duration < float("inf") or args.fps < 1 or args.duration * args.fps < 0.51:
        parser.error("duration and frame rate must produce at least one frame")
    if args.output.suffix.lower() != ".mp4":
        parser.error("--output must end in .mp4")
    if not args.reference.is_file():
        parser.error(f"reference image not found: {args.reference}")
    if args.preview_dir:
        args.preview_dir.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(args.output.stem + ".partial.mp4")
    if temporary.exists():
        parser.error(f"temporary output already exists: {temporary}")
    config = moon.MoonConfig(fps=args.fps, duration=args.duration)

    # Route the upstream module's one video pipe through the vertical compositor.
    def open_composite(_command, *, stdin):
        return ReelEncoder(temporary, config, args.windows_encoder, args.preview_dir)

    upstream_subprocess = moon.subprocess
    moon.subprocess = SimpleNamespace(Popen=open_composite, PIPE=subprocess.PIPE)
    try:
        moon.render_edgerunners_moon(temporary, args.reference, config)
        temporary.replace(args.output)
    finally:
        moon.subprocess = upstream_subprocess
        temporary.unlink(missing_ok=True)
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
