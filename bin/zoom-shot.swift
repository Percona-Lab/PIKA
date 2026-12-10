// zoom-shot OUT.png
// One still picture of Zoom's largest window on screen (the meeting window, where a share shows),
// for a question the user asks about the screen. Never records video; never runs on its own.
// Prints {"ok":true,"w":W,"h":H} or {"ok":false,"error":"..."}.
import Foundation
import AppKit
import ScreenCaptureKit
import ImageIO
import UniformTypeIdentifiers

func done(_ obj: [String: Any]) -> Never {
    let d = try! JSONSerialization.data(withJSONObject: obj)
    print(String(data: d, encoding: .utf8)!)
    exit((obj["ok"] as? Bool) == true ? 0 : 1)
}

let args = CommandLine.arguments
guard args.count == 2 else { done(["ok": false, "error": "usage: zoom-shot OUT.png"]) }
let out = URL(fileURLWithPath: args[1])
let zoomIDs: Set<String> = ["us.zoom.xos"]
let maxSide = 1800.0

_ = NSApplication.shared          // connects to the window server; ScreenCaptureKit needs it
let sem = DispatchSemaphore(value: 0)
var result: [String: Any] = ["ok": false, "error": "timeout"]

Task {
    defer { sem.signal() }
    do {
        let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
        let wins = content.windows.filter {
            zoomIDs.contains($0.owningApplication?.bundleIdentifier ?? "") && $0.isOnScreen
                && $0.frame.width >= 320 && $0.frame.height >= 200 && $0.windowLayer == 0
        }
        guard let w = wins.max(by: { $0.frame.width * $0.frame.height < $1.frame.width * $1.frame.height }) else {
            result = ["ok": false, "error": "no-zoom-window"]; return
        }
        let filter = SCContentFilter(desktopIndependentWindow: w)
        let cfg = SCStreamConfiguration()
        let scale = Double(filter.pointPixelScale)
        var pw = Double(w.frame.width) * scale, ph = Double(w.frame.height) * scale
        let k = min(1.0, maxSide / max(pw, ph))
        pw *= k; ph *= k
        cfg.width = Int(pw); cfg.height = Int(ph)
        cfg.showsCursor = false
        let img = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg)
        guard let dest = CGImageDestinationCreateWithURL(out as CFURL, UTType.png.identifier as CFString, 1, nil) else {
            result = ["ok": false, "error": "write"]; return
        }
        CGImageDestinationAddImage(dest, img, nil)
        guard CGImageDestinationFinalize(dest) else { result = ["ok": false, "error": "write"]; return }
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: out.path)
        result = ["ok": true, "w": img.width, "h": img.height]
    } catch {
        let s = "\(error)"
        result = ["ok": false, "error": s.contains("declined") || s.contains("-3801") ? "denied" : "capture"]
    }
}
if sem.wait(timeout: .now() + 8) == .timedOut { done(["ok": false, "error": "timeout"]) }
done(result)
