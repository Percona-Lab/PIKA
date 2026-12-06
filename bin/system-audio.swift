// system-audio: capture the Mac's own sound with ScreenCaptureKit and write
// 16 kHz mono float32 PCM to stdout. Audio only - the tiny video frames the
// API forces us to request are thrown away. No audio is ever written to disk.
//
// stderr protocol:  "[system-audio] READY ..."  once capture has started
//                   "[system-audio] ERROR ..."  on any failure (then exits)

import Foundation
import ScreenCaptureKit
import CoreMedia
import AudioToolbox

let TARGET_RATE = 16000.0

func note(_ s: String) {
    FileHandle.standardError.write(("[system-audio] " + s + "\n").data(using: .utf8)!)
}

final class SystemAudioCapture: NSObject, SCStreamDelegate, SCStreamOutput {
    private var stream: SCStream?
    private let audioQueue = DispatchQueue(label: "system-audio.audio")
    private let videoQueue = DispatchQueue(label: "system-audio.video")
    private var warnedFormat = false

    func start() async throws {
        let content = try await SCShareableContent.excludingDesktopWindows(
            false, onScreenWindowsOnly: false)
        guard let display = content.displays.first else {
            note("ERROR no display available; ScreenCaptureKit needs one even for audio-only capture")
            exit(3)
        }
        let filter = SCContentFilter(display: display,
                                     excludingApplications: [],
                                     exceptingWindows: [])
        let cfg = SCStreamConfiguration()
        cfg.capturesAudio = true
        cfg.sampleRate = Int(TARGET_RATE)
        cfg.channelCount = 1
        cfg.excludesCurrentProcessAudio = true
        // The smallest, slowest video stream the API will accept. Discarded.
        cfg.width = 2
        cfg.height = 2
        cfg.minimumFrameInterval = CMTime(value: 1, timescale: 1)
        cfg.showsCursor = false
        cfg.queueDepth = 6

        let s = SCStream(filter: filter, configuration: cfg, delegate: self)
        try s.addStreamOutput(self, type: .audio, sampleHandlerQueue: audioQueue)
        try s.addStreamOutput(self, type: .screen, sampleHandlerQueue: videoQueue)
        try await s.startCapture()
        stream = s
        note("READY capturing system audio at \(Int(TARGET_RATE)) Hz mono")
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        note("ERROR stream stopped: \(error.localizedDescription)")
        exit(4)
    }

    func stream(_ stream: SCStream,
                didOutputSampleBuffer sb: CMSampleBuffer,
                of type: SCStreamOutputType) {
        guard type == .audio else { return }        // video frames: discarded
        guard sb.isValid, sb.numSamples > 0 else { return }
        guard let asbd = sb.formatDescription?.audioStreamBasicDescription else { return }
        guard (asbd.mFormatFlags & kAudioFormatFlagIsFloat) != 0,
              asbd.mBitsPerChannel == 32 else {
            if !warnedFormat {
                warnedFormat = true
                note("ERROR unexpected audio format (expected float32)")
            }
            return
        }

        let channels = Int(asbd.mChannelsPerFrame)
        let nonInterleaved = (asbd.mFormatFlags & kAudioFormatFlagIsNonInterleaved) != 0
        var mono = [Float]()

        _ = try? sb.withAudioBufferList { abl, _ in
            if nonInterleaved {
                guard let d0 = abl[0].mData else { return }
                let frames = Int(abl[0].mDataByteSize) / 4
                let p0 = d0.assumingMemoryBound(to: Float.self)
                mono = Array(UnsafeBufferPointer(start: p0, count: frames))
                let extra = min(channels, abl.count)
                if extra > 1 {
                    for c in 1..<extra {
                        guard let dc = abl[c].mData else { continue }
                        let pc = dc.assumingMemoryBound(to: Float.self)
                        for i in 0..<frames { mono[i] += pc[i] }
                    }
                    let inv = 1.0 / Float(extra)
                    for i in 0..<frames { mono[i] *= inv }
                }
            } else {
                guard let d = abl[0].mData, channels > 0 else { return }
                let frames = (Int(abl[0].mDataByteSize) / 4) / channels
                let p = d.assumingMemoryBound(to: Float.self)
                mono = [Float](repeating: 0, count: frames)
                for i in 0..<frames {
                    var acc: Float = 0
                    for c in 0..<channels { acc += p[i * channels + c] }
                    mono[i] = acc / Float(channels)
                }
            }
        }

        if mono.isEmpty { return }
        if asbd.mSampleRate != TARGET_RATE {
            mono = resample(mono, from: asbd.mSampleRate, to: TARGET_RATE)
        }
        emit(mono)
    }

    /// Box-average on integer ratios (48k -> 16k) so we do not alias speech;
    /// linear interpolation otherwise.
    private func resample(_ x: [Float], from: Double, to: Double) -> [Float] {
        let ratio = to / from
        let n = max(1, Int((Double(x.count) * ratio).rounded()))
        var out = [Float](repeating: 0, count: n)
        let f = from / to
        if from > to, f == f.rounded() {
            let step = Int(f)
            for i in 0..<n {
                var acc: Float = 0
                var c = 0
                var j = i * step
                while j < min((i + 1) * step, x.count) { acc += x[j]; c += 1; j += 1 }
                out[i] = c > 0 ? acc / Float(c) : 0
            }
        } else {
            for i in 0..<n {
                let pos = Double(i) / ratio
                let i0 = min(Int(pos), x.count - 1)
                let i1 = min(i0 + 1, x.count - 1)
                let fr = Float(pos - Double(i0))
                out[i] = x[i0] * (1 - fr) + x[i1] * fr
            }
        }
        return out
    }

    private func emit(_ samples: [Float]) {
        samples.withUnsafeBufferPointer { buf in
            guard let base = buf.baseAddress else { return }
            let raw = UnsafeRawPointer(base)
            var off = 0
            let total = buf.count * 4
            while off < total {
                let n = write(1, raw.advanced(by: off), total - off)
                if n <= 0 { exit(0) }   // parent closed the pipe: we are done
                off += n
            }
        }
    }

    func stop() {
        if let s = stream { Task { try? await s.stopCapture() } }
    }
}

@main
struct SystemAudioMain {
    static var signalSources: [DispatchSourceSignal] = []

    static func main() async {
        signal(SIGPIPE, SIG_IGN)
        let cap = SystemAudioCapture()

        for sig in [SIGINT, SIGTERM] {
            let src = DispatchSource.makeSignalSource(signal: sig, queue: .global())
            src.setEventHandler { cap.stop(); exit(0) }
            src.resume()
            signal(sig, SIG_IGN)
            signalSources.append(src)   // keep alive for process lifetime
        }

        do {
            try await cap.start()
        } catch {
            note("ERROR could not start capture: \(error.localizedDescription)")
            note("ERROR if this is a permissions problem, grant Screen Recording to the app that launched this in System Settings > Privacy & Security > Screen Recording")
            exit(2)
        }
        while true { try? await Task.sleep(nanoseconds: 1_000_000_000) }
    }
}