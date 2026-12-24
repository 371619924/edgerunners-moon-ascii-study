# Edgerunners — The Moon

The top panel uses the reference image and renderer published by Enis Sunguroğlu (@sungurcasina). The renderer handles Earth's rotation, David's disintegration, Lucy's head turn, and the final fade-out. The bottom panel uses `render_reel.py` to display the published Python source, with scrolling and line highlights timed to the animation.

The Reel shows a different revision of the source code and a different scrolling sequence. This project recreates the split-screen presentation using the published material. The exported MP4 is silent. See `LICENSE.txt` for the original terms. [Upstream project](https://github.com/aladfar/sungurcasina-ascii/blob/main/EDGERUNNERS-THE-MOON/edgerunners_moon.py)

## Run the project

Use Python 3.10 or later. Run these commands from the project directory.

```sh
python -m pip install -r requirements.txt
python render_reel.py --output edgerunners-the-moon.mp4
```

The default export is 15 seconds at 720 × 1280 and 60 FPS. The script can use a system FFmpeg installation or the executable provided by `imageio-ffmpeg`. To render the top panel on its own, run the upstream `edgerunners_moon.py` script.

## Native Windows encoding

The included sample was encoded with Windows Media Foundation. Build the included encoder with the MSYS2 UCRT64 MinGW-w64 toolchain.

```sh
g++ -std=c++17 -O2 -municode -static-libgcc -static-libstdc++ windows_encoder.cpp -o windows_encoder.exe -lmfreadwrite -lmfplat -lmfuuid -lole32
python render_reel.py --windows-encoder ./windows_encoder.exe --output edgerunners-the-moon.mp4
./windows_encoder.exe --inspect edgerunners-the-moon.mp4
```
