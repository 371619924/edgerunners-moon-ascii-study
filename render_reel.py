"""Render a vertical study of @sungurcasina's Edgerunners — The Moon Reel."""

import argparse
from contextlib import nullcontext
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from math import ceil
from pathlib import Path
import re
import shutil
import subprocess
from threading import Lock, Thread
from time import monotonic
from types import SimpleNamespace
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont

import edgerunners_moon as moon


ROW_HEIGHT = 21
PANE_BG = (13, 13, 14)
ROOT = Path(__file__).resolve().parent
TOKEN = re.compile(r"#[^\n]*|\b(?:def|return|for|in|if|else|with|as|True|None)\b|\b\d+(?:\.\d+)?\b")

PREVIEW_PAGE = """<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Edgerunners — 实时预览</title>
<style>
  html { color-scheme: dark; background: #101113; color: #dedfe2; }
  body { margin: 0; font: 14px system-ui, sans-serif; }
  main { height: 100dvh; box-sizing: border-box; padding: 12px; display: grid;
         grid-template-rows: minmax(0, 1fr) auto; justify-items: center; gap: 8px; }
  img { width: 100%; height: 100%; min-height: 0; object-fit: contain; }
  p { margin: 0; }
</style>
<main>
  <img id="frame" alt="月面 ASCII 动画预览" hidden>
  <p id="progress" role="status">等待渲染…</p>
</main>
<script>
  const frame = document.querySelector('#frame');
  const progress = document.querySelector('#progress');
  let current = '0';
  let imageUrl;

  async function refresh() {
    try {
      const response = await fetch('/frame?' + current, { cache: 'no-store' });
      if (response.status === 200) {
        const nextImage = URL.createObjectURL(await response.blob());
        if (imageUrl) URL.revokeObjectURL(imageUrl);
        imageUrl = nextImage;
        frame.src = imageUrl;
        frame.hidden = false;
        current = response.headers.get('X-Frame');
        progress.textContent = `已渲染 ${current} / ${response.headers.get('X-Total-Frames')} 帧`;
        if (current === response.headers.get('X-Total-Frames')) return;
      }
      setTimeout(refresh, 80);
    } catch (error) {
      progress.textContent = '预览已关闭，导出结果见终端。';
    }
  }
  refresh();
</script>
</html>
""".encode("utf-8")


@dataclass(frozen=True)
class ReelLayout:
    width: int
    height: int
    scene_height: int
    columns: int

    def moon_config(self, fps, duration):
        base = moon.MoonConfig()
        # Keep the original framing while sampling the source with more, smaller cells.
        base_grid_width = base.cols * (base.width // base.cols)
        cell_width = max(round(base.width / self.columns), ceil(self.width / self.columns))
        scene_width = round(self.columns * cell_width * base.width / base_grid_width)
        scene_height = round(scene_width * base.height / base.width)
        return moon.MoonConfig(width=scene_width, height=scene_height,
                               cols=self.columns, fps=fps, duration=duration)


LAYOUTS = {
    "standard": ReelLayout(720, 1280, 768, 148),
    "high": ReelLayout(1080, 1920, 1152, 224),
    "2k": ReelLayout(1440, 2560, 1536, 296),
}


class LivePreview:
    """Serve the latest rendered frame to a browser on this machine."""

    def __init__(self, total):
        self.total = total
        self.latest = (0, b"")
        self.lock = Lock()
        self.next_update = 0.0
        preview = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                request = urlsplit(self.path)
                if request.path == "/":
                    self.respond(200, "text/html; charset=utf-8", PREVIEW_PAGE)
                    return
                if request.path != "/frame":
                    self.respond(404, "text/plain", b"")
                    return
                with preview.lock:
                    number, jpeg = preview.latest
                if not jpeg or request.query == str(number):
                    self.respond(204, "image/jpeg", b"")
                    return
                self.respond(200, "image/jpeg", jpeg, number)

            def respond(self, status, content_type, body, number=None):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Cache-Control", "no-store")
                if status != 204:
                    self.send_header("Content-Length", str(len(body)))
                if number is not None:
                    self.send_header("X-Frame", str(number))
                    self.send_header("X-Total-Frames", str(preview.total))
                try:
                    self.end_headers()
                    if body:
                        self.wfile.write(body)
                except (ConnectionError, TimeoutError):
                    pass  # The viewer can close its tab while a frame is in flight.

            def log_message(self, _format, *_args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    def __enter__(self):
        self.thread.start()
        print(f"Live preview: {self.url}", flush=True)
        return self

    def __exit__(self, *_error):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def publish(self, frame, number):
        now = monotonic()
        if now < self.next_update and number < self.total:
            return
        self.next_update = now + 1 / 12
        preview_image = frame.resize((540, 960), Image.Resampling.BILINEAR)
        with BytesIO() as buffer:
            preview_image.save(buffer, format="JPEG", quality=82)
            jpeg = buffer.getvalue()
        with self.lock:
            self.latest = (number, jpeg)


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
    def __init__(self, script, layout):
        lines = script.read_text(encoding="utf-8").splitlines()
        sections = ["target_h = max", "d_vis = 1.0", "frac = (idx_f - i0)",
                    "masks = mask_atlas", "zoom = 1.0", "end_fade = 1.0"]
        self.anchors = [locate(lines, section) for section in sections]
        self.font = font(14)
        self.char_width = self.font.getlength("m")
        self.lines = lines
        self.width = layout.width
        self.y = layout.scene_height + 26
        self.height = layout.height - self.y
        self.focus_row = round((self.height // ROW_HEIGHT) / 3)
        self.image = Image.new("RGB", (self.width, len(lines) * ROW_HEIGHT + self.height), PANE_BG)
        pen = ImageDraw.Draw(self.image)
        for index, line in enumerate(lines):
            self.draw_row(pen, line, index, index * ROW_HEIGHT, active=False)

    def draw_row(self, pen, line, index, y, active):
        lead = "›" if active else " "
        pen.text((40, y + 2), f"{lead} {index + 1:3d}", font=self.font,
                 fill=(192, 209, 229) if active else (91, 92, 97))
        x = 99
        column_limit = int((self.width - x - 12) / self.char_width)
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
        top = int(max(0, position - self.focus_row) * ROW_HEIGHT)
        view = self.image.crop((0, top, self.width, top + self.height))
        highlight_y = selected * ROW_HEIGHT - top
        panel_pen = ImageDraw.Draw(view)
        panel_pen.rectangle((0, highlight_y, self.width, highlight_y + ROW_HEIGHT - 1), fill=(45, 68, 90))
        self.draw_row(panel_pen, self.lines[selected], selected, highlight_y, active=True)
        frame.paste(view, (0, self.y))


def ffmpeg_path():
    existing = shutil.which("ffmpeg")
    if existing:
        return existing
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError) as error:
        raise RuntimeError("Install imageio-ffmpeg or pass --windows-encoder PATH.") from error


def add_music(ffmpeg, video, music, output, duration, audio_codec):
    # Copy the encoded video and trim only the audio stream at the film's end.
    if audio_codec == "mp3":
        audio_options = ["-c:a", "libmp3lame", "-b:a", "256k", "-ar", "48000", "-ac", "2"]
    else:
        audio_options = ["-c:a", "aac", "-b:a", "192k"]
    subprocess.run([
        ffmpeg, "-nostdin", "-loglevel", "error", "-i", str(video),
        "-protocol_whitelist", "file", "-i", str(music),
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
        "-af", f"atrim=duration={duration:.9f}", *audio_options,
        "-movflags", "+faststart", str(output),
    ], check=True)


class ReelEncoder:
    """Accept the upstream renderer's RGB frames and write the vertical composite."""

    def __init__(self, output, config, layout, frame_scale, windows_encoder, preview_dir, live_preview):
        self.config = config
        self.scene_size = (layout.width, layout.scene_height)
        self.panel = CodePanel(ROOT / "edgerunners_moon.py", layout)
        self.frame_index = 0
        self.total = round(config.duration * config.fps)
        self.preview_dir = preview_dir
        self.live_preview = live_preview
        self.preview_frames = {round(self.total * fraction) for fraction in (0, 0.32, 0.55, 0.88)}
        frame_size = (layout.width, layout.height)
        self.background = Image.new("RGB", frame_size, PANE_BG)
        self.scaled_size = tuple(max(1, round(size * frame_scale)) for size in frame_size)
        self.matte = Image.new("RGB", frame_size) if self.scaled_size != frame_size else None
        self.matte_offset = tuple((size - scaled) // 2 for size, scaled in zip(frame_size, self.scaled_size))
        pen = ImageDraw.Draw(self.background)
        pen.line((0, layout.scene_height, layout.width, layout.scene_height), fill=(55, 55, 57))
        pen.text((47, layout.scene_height + 9), "edgerunners_moon.py", font=font(14), fill=(143, 144, 146))
        self.heading_font = font(16)
        if windows_encoder:
            command = [windows_encoder, str(layout.width), str(layout.height), str(config.fps), str(output)]
        else:
            command = [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-f", "rawvideo",
                       "-pix_fmt", "rgb24", "-s", f"{layout.width}x{layout.height}", "-r", str(config.fps),
                       "-i", "-", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
                       "-movflags", "+faststart", str(output)]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE)
        self.stdin = self

    def write(self, raw):
        frame = self.background.copy()
        scene = Image.frombytes("RGB", (self.config.width, self.config.height), raw)
        frame.paste(scene.resize(self.scene_size, Image.Resampling.LANCZOS))
        pen = ImageDraw.Draw(frame)
        pen.text((48, 35), "EDGERUNNERS · THE MOON", font=self.heading_font, fill=(203, 206, 205))
        self.panel.paste(frame, self.frame_index / self.config.fps, self.config.duration)
        if self.matte is not None:
            scaled = frame.resize(self.scaled_size, Image.Resampling.LANCZOS)
            frame = self.matte.copy()
            frame.paste(scaled, self.matte_offset)
        if self.preview_dir and self.frame_index in self.preview_frames:
            frame.save(self.preview_dir / f"frame-{self.frame_index:04d}.png")
        if self.live_preview is not None:
            self.live_preview.publish(frame, self.frame_index + 1)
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
    parser.add_argument("--detail", choices=LAYOUTS, default="standard",
                        help="standard: 720x1280, high: 1080x1920, 2k: 1440x2560")
    parser.add_argument("--frame-scale", type=float, default=1.0,
                        help="scale the entire composition down inside the output frame, from 0 to 1")
    parser.add_argument("--windows-encoder", help="path to the optional native Windows encoder")
    parser.add_argument("--preview-dir", type=Path, help="save four diagnostic PNG stills")
    parser.add_argument("--live-preview", action="store_true", help="show frames in a local browser during export")
    soundtrack = parser.add_mutually_exclusive_group()
    soundtrack.add_argument("--music", type=Path, help="use a local audio file instead of bgm.local.wav")
    soundtrack.add_argument("--no-music", action="store_true", help="export without a soundtrack")
    parser.add_argument("--audio-codec", choices=("mp3", "aac"), default="mp3",
                        help="MP3 for VS Code preview or AAC for other players (default: MP3)")
    args = parser.parse_args()
    if not 0 < args.duration < float("inf") or args.fps < 1 or args.duration * args.fps < 0.51:
        parser.error("duration and frame rate must produce at least one frame")
    if not 0 < args.frame_scale <= 1:
        parser.error("--frame-scale must be greater than 0 and at most 1")
    if args.output.suffix.lower() != ".mp4":
        parser.error("--output must end in .mp4")
    if not args.reference.is_file():
        parser.error(f"reference image not found: {args.reference}")
    local_music = ROOT / "bgm.local.wav"
    if args.music is None and not args.no_music and local_music.is_file():
        args.music = local_music
    if args.music is not None:
        args.music = args.music.resolve()
        if not args.music.is_file():
            parser.error(f"local audio file not found: {args.music}")
        if args.music == args.output.resolve():
            parser.error("the audio source and video output must have different paths")
    if args.preview_dir:
        args.preview_dir.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(args.output.stem + ".partial.mp4")
    music_temporary = args.output.with_name(args.output.stem + ".audio.partial.mp4") if args.music else None
    for path in (temporary, music_temporary):
        if path is not None and path.exists():
            parser.error(f"temporary output already exists: {path}")
    layout = LAYOUTS[args.detail]
    config = layout.moon_config(args.fps, args.duration)
    music_ffmpeg = ffmpeg_path() if args.music else None
    if args.music is not None:
        print(f"Using music: {args.music.name}", flush=True)

    upstream_subprocess = moon.subprocess
    encoder = None
    preview_context = LivePreview(round(config.duration * config.fps)) if args.live_preview else nullcontext()
    try:
        with preview_context as preview:
            # Route the upstream module's video pipe through the vertical compositor.
            def open_composite(_command, *, stdin):
                nonlocal encoder
                encoder = ReelEncoder(temporary, config, layout, args.frame_scale,
                                      args.windows_encoder, args.preview_dir, preview)
                return encoder

            moon.subprocess = SimpleNamespace(Popen=open_composite, PIPE=subprocess.PIPE)
            moon.render_edgerunners_moon(temporary, args.reference, config)
            if music_temporary is not None:
                add_music(music_ffmpeg, temporary, args.music, music_temporary,
                          round(config.duration * config.fps) / config.fps, args.audio_codec)
                music_temporary.replace(args.output)
            else:
                temporary.replace(args.output)
    finally:
        moon.subprocess = upstream_subprocess
        if encoder is not None and encoder.process.poll() is None:
            encoder.kill()
        temporary.unlink(missing_ok=True)
        if music_temporary is not None:
            music_temporary.unlink(missing_ok=True)
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
