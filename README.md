# Edgerunners — The Moon

这是对 [@sungurcasina 的 Reel](https://www.instagram.com/reel/DhQiZyUgp0N/) 的竖屏复现，供个人学习。素材与上半屏的渲染器来自 Enis Sunguroğlu（@sungurcasina）公开的 [Edgerunners — The Moon 项目](https://github.com/aladfar/sungurcasina-ascii/blob/main/EDGERUNNERS-THE-MOON/edgerunners_moon.py)。原作者的许可条款见 `LICENSE.txt`。

上半屏使用公开的参考图和渲染器。地球转动、David 的消散、Lucy 的转头和最后的淡出都来自该渲染器。下半屏由 `render_reel.py` 从公开源码生成，并按动画进度改变滚动位置和高亮行。Reel 中显示的源码版本和滚动轨迹与公开版有差别，因此上下屏合成是视觉复现。导出的 MP4 为静音。

## 运行

使用 Python 3.10 或更高版本，在解压后的目录运行以下命令。

```sh
python -m pip install -r requirements.txt
python render_reel.py --output edgerunners-the-moon.mp4
```

默认导出 720 × 1280、60 FPS、15 秒。系统 FFmpeg 与 `imageio-ffmpeg` 均可用。如果只需要渲染上半屏，可运行上游的 `edgerunners_moon.py`。

## Windows 原生编码

样片用 Windows Media Foundation 编码。使用 MSYS2 UCRT64 的 MinGW-w64 工具链可以构建随附的编码器。

```sh
g++ -std=c++17 -O2 -municode -static-libgcc -static-libstdc++ windows_encoder.cpp -o windows_encoder.exe -lmfreadwrite -lmfplat -lmfuuid -lole32
python render_reel.py --windows-encoder ./windows_encoder.exe --output edgerunners-the-moon.mp4
./windows_encoder.exe --inspect edgerunners-the-moon.mp4
```
