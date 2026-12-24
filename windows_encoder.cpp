// Optional pipe encoder for Windows systems without FFmpeg.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <mfapi.h>
#include <mferror.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <fcntl.h>
#include <io.h>

#include <cstdint>
#include <cstdio>
#include <cwchar>
#include <stdexcept>
#include <vector>

template <typename Interface>
class ComPtr {
public:
    ComPtr() = default;
    ComPtr(const ComPtr&) = delete;
    ComPtr& operator=(const ComPtr&) = delete;
    ~ComPtr() { if (value_) value_->Release(); }
    Interface* operator->() const { return value_; }
    Interface* get() const { return value_; }
    Interface** put() { return &value_; }

private:
    Interface* value_ = nullptr;
};

static void check(HRESULT result, const char* operation) {
    if (FAILED(result)) {
        std::fprintf(stderr, "%s failed (0x%08lx)\n", operation, static_cast<unsigned long>(result));
        throw std::runtime_error(operation);
    }
}

class MediaFoundation {
public:
    MediaFoundation() {
        check(CoInitializeEx(nullptr, COINIT_MULTITHREADED), "Initialize COM");
        const HRESULT result = MFStartup(MF_VERSION);
        if (FAILED(result)) CoUninitialize();
        check(result, "Start Media Foundation");
    }
    ~MediaFoundation() {
        MFShutdown();
        CoUninitialize();
    }
};

static void set_type(IMFMediaType* type, const GUID& subtype, UINT32 width, UINT32 height, UINT32 fps) {
    check(type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video), "Set video type");
    check(type->SetGUID(MF_MT_SUBTYPE, subtype), "Set video format");
    check(type->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive), "Set scan type");
    check(MFSetAttributeSize(type, MF_MT_FRAME_SIZE, width, height), "Set dimensions");
    check(MFSetAttributeRatio(type, MF_MT_FRAME_RATE, fps, 1), "Set frame rate");
    check(MFSetAttributeRatio(type, MF_MT_PIXEL_ASPECT_RATIO, 1, 1), "Set pixel aspect ratio");
    check(type->SetUINT32(MF_MT_VIDEO_PRIMARIES, MFVideoPrimaries_BT709), "Set color primaries");
    check(type->SetUINT32(MF_MT_TRANSFER_FUNCTION, MFVideoTransFunc_709), "Set color transfer function");
    check(type->SetUINT32(MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT709), "Set color matrix");
    check(type->SetUINT32(MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235), "Set color range");
}

static void rgb_to_nv12(const std::uint8_t* rgb, std::uint8_t* nv12, UINT32 width, UINT32 height) {
    std::uint8_t* chroma = nv12 + width * height;
    for (UINT32 row = 0; row < height; row += 2) {
        for (UINT32 col = 0; col < width; col += 2) {
            int red = 0;
            int green = 0;
            int blue = 0;
            for (UINT32 dy = 0; dy < 2; ++dy) {
                for (UINT32 dx = 0; dx < 2; ++dx) {
                    const UINT32 pixel = (row + dy) * width + col + dx;
                    const std::uint8_t* color = rgb + 3 * pixel;
                    nv12[pixel] = 16 + ((47 * color[0] + 157 * color[1] + 16 * color[2] + 128) >> 8);
                    red += color[0];
                    green += color[1];
                    blue += color[2];
                }
            }
            const UINT32 offset = (row / 2) * width + col;
            chroma[offset] = 128 + ((-26 * red - 87 * green + 112 * blue + 512) >> 10);
            chroma[offset + 1] = 128 + ((112 * red - 102 * green - 10 * blue + 512) >> 10);
        }
    }
}

static void encode(UINT32 width, UINT32 height, UINT32 fps, const wchar_t* output) {
    if (width == 0 || height == 0 || width > 4096 || height > 4096 || width % 2 || height % 2 || fps == 0) {
        throw std::runtime_error("Expected positive, even dimensions up to 4096 and a positive frame rate.");
    }
    if (_setmode(_fileno(stdin), _O_BINARY) == -1) throw std::runtime_error("Cannot open raw frame pipe.");
    ComPtr<IMFAttributes> attributes;
    check(MFCreateAttributes(attributes.put(), 1), "Create sink attributes");
    check(attributes->SetUINT32(MF_SINK_WRITER_DISABLE_THROTTLING, TRUE), "Disable sink throttling");

    ComPtr<IMFSinkWriter> writer;
    check(MFCreateSinkWriterFromURL(output, nullptr, attributes.get(), writer.put()), "Open MP4 encoder");
    ComPtr<IMFMediaType> target;
    check(MFCreateMediaType(target.put()), "Create H.264 media type");
    set_type(target.get(), MFVideoFormat_H264, width, height, fps);
    check(target->SetUINT32(MF_MT_AVG_BITRATE, 9000000), "Set target bitrate");
    DWORD stream = 0;
    check(writer->AddStream(target.get(), &stream), "Add H.264 stream");
    ComPtr<IMFMediaType> source;
    check(MFCreateMediaType(source.put()), "Create NV12 media type");
    set_type(source.get(), MFVideoFormat_NV12, width, height, fps);
    check(writer->SetInputMediaType(stream, source.get(), nullptr), "Set input frame format");
    check(writer->BeginWriting(), "Start MP4 stream");

    std::vector<std::uint8_t> rgb(3 * width * height);
    const DWORD buffer_size = 3 * width * height / 2;
    constexpr LONGLONG ticks_per_second = 10000000;
    LONGLONG index = 0;
    while (true) {
        const std::size_t bytes = std::fread(rgb.data(), 1, rgb.size(), stdin);
        if (bytes == 0 && std::feof(stdin)) break;
        if (bytes != rgb.size()) throw std::runtime_error("Incomplete RGB frame.");
        ComPtr<IMFMediaBuffer> buffer;
        check(MFCreateMemoryBuffer(buffer_size, buffer.put()), "Allocate NV12 buffer");
        BYTE* data = nullptr;
        check(buffer->Lock(&data, nullptr, nullptr), "Lock NV12 buffer");
        rgb_to_nv12(rgb.data(), data, width, height);
        check(buffer->Unlock(), "Unlock NV12 buffer");
        check(buffer->SetCurrentLength(buffer_size), "Set sample buffer length");
        ComPtr<IMFSample> sample;
        check(MFCreateSample(sample.put()), "Create video sample");
        check(sample->AddBuffer(buffer.get()), "Attach frame to sample");
        const LONGLONG time = index * ticks_per_second / fps;
        const LONGLONG next_time = (index + 1) * ticks_per_second / fps;
        check(sample->SetSampleTime(time), "Set frame timestamp");
        check(sample->SetSampleDuration(next_time - time), "Set frame duration");
        check(writer->WriteSample(stream, sample.get()), "Encode frame");
        ++index;
    }
    if (index == 0) throw std::runtime_error("No frames received.");
    check(writer->Finalize(), "Finalize MP4 stream");
    std::printf("Encoded %lld frames\n", index);
}

static void inspect(const wchar_t* path) {
    ComPtr<IMFSourceReader> reader;
    check(MFCreateSourceReaderFromURL(path, nullptr, reader.put()), "Open video for inspection");
    DWORD video_stream = MF_SOURCE_READER_FIRST_VIDEO_STREAM;
    int video_tracks = 0;
    int audio_tracks = 0;
    UINT32 width = 0, height = 0, numerator = 0, denominator = 0;
    for (DWORD stream = 0; ; ++stream) {
        ComPtr<IMFMediaType> type;
        const HRESULT result = reader->GetNativeMediaType(stream, 0, type.put());
        if (result == MF_E_INVALIDSTREAMNUMBER) break;
        check(result, "Read stream type");
        GUID major{};
        check(type->GetGUID(MF_MT_MAJOR_TYPE, &major), "Read stream family");
        if (major == MFMediaType_Audio) ++audio_tracks;
        if (major != MFMediaType_Video) continue;
        ++video_tracks;
        video_stream = stream;
        check(MFGetAttributeSize(type.get(), MF_MT_FRAME_SIZE, &width, &height), "Read video dimensions");
        check(MFGetAttributeRatio(type.get(), MF_MT_FRAME_RATE, &numerator, &denominator), "Read frame rate");
    }
    LONGLONG frame_count = 0;
    while (true) {
        ComPtr<IMFSample> sample;
        DWORD flags = 0;
        check(reader->ReadSample(video_stream, 0, nullptr, &flags, nullptr, sample.put()), "Read video sample");
        if (sample.get()) ++frame_count;
        if (flags & MF_SOURCE_READERF_ENDOFSTREAM) break;
    }
    PROPVARIANT duration{};
    check(reader->GetPresentationAttribute(MF_SOURCE_READER_MEDIASOURCE, MF_PD_DURATION, &duration), "Read duration");
    std::printf("%ux%u, %u/%u fps, %lld frames, %.3f s, %d video track(s), %d audio track(s)\n",
                width, height, numerator, denominator, frame_count, duration.uhVal.QuadPart / 10000000.0,
                video_tracks, audio_tracks);
    PropVariantClear(&duration);
}

int wmain(int argc, wchar_t** argv) {
    try {
        MediaFoundation media_foundation;
        if (argc == 3 && std::wcscmp(argv[1], L"--inspect") == 0) {
            inspect(argv[2]);
        } else if (argc == 5) {
            encode(std::wcstoul(argv[1], nullptr, 10), std::wcstoul(argv[2], nullptr, 10),
                   std::wcstoul(argv[3], nullptr, 10), argv[4]);
        } else {
            throw std::runtime_error("Usage: windows_encoder WIDTH HEIGHT FPS OUTPUT.mp4 | --inspect INPUT.mp4");
        }
        return 0;
    } catch (const std::exception& error) {
        std::fprintf(stderr, "%s\n", error.what());
        return 1;
    }
}
