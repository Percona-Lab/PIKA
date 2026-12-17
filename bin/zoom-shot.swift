// zoom-shot OUT.png
// Still pictures of Zoom's meeting windows, for a question the user asks about the screen. A share can
// open in its own window (or full screen in another Space) beside a bigger gallery window, so this takes
// up to 3 meeting windows, biggest first: OUT.png, OUT-2.png, OUT-3.png. Claude picks the one showing
// the share. Never records video; never runs on its own.
// Prints {"ok":true,"n":N,"hidden":H,"w":W,"h":H} or {"ok":false,"error":"..."}; hidden = meeting windows on
// another desktop that could not be captured.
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
        // all windows, not only this Space: a full-screen share sits in a Space of its own
        let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
        let area = { (w: SCWindow) in Double(w.frame.width * w.frame.height) }
        let zoomWins = content.windows.filter {
            zoomIDs.contains($0.owningApplication?.bundleIdentifier ?? "")
                && $0.frame.width >= 320 && $0.frame.height >= 200 && $0.windowLayer == 0
        }
        // The meeting's own views are all titled "Zoom Meeting" (or "Zoom Webinar"): the gallery window and, when
        // a share is full screen, a second one filling a display. Biggest first, so a full-screen share leads.
        // Zoom's home window ("Zoom Workplace") and helpers are left out; only if no title matches, take any.
        let meeting = zoomWins.filter { ($0.title ?? "").hasPrefix("Zoom Meeting") || ($0.title ?? "").hasPrefix("Zoom Webinar") }
        let wins = (meeting.isEmpty ? zoomWins.filter { $0.isOnScreen } : meeting).sorted { area($0) > area($1) }
        guard !wins.isEmpty else { result = ["ok": false, "error": "no-zoom-window"]; return }
        var n = 0, hidden = 0, first: CGImage? = nil
        for w in wins.prefix(3) {
            let filter = SCContentFilter(desktopIndependentWindow: w)
            let cfg = SCStreamConfiguration()
            let scale = Double(filter.pointPixelScale)
            var pw = Double(w.frame.width) * scale, ph = Double(w.frame.height) * scale
            let k = min(1.0, maxSide / max(pw, ph))
            pw *= k; ph *= k
            cfg.width = Int(pw); cfg.height = Int(ph)
            cfg.showsCursor = false
            // A window on a desktop (Space) that isn't showing can't be captured while Zoom shows a share in it
            // (macOS doesn't draw it): count it, so PIKA can say so instead of answering from the gallery.
            guard let img = try? await SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg) else {
                if !w.isOnScreen && !meeting.isEmpty { hidden += 1 }
                continue
            }
            let url = n == 0 ? out : out.deletingLastPathComponent()
                .appendingPathComponent(out.deletingPathExtension().lastPathComponent + "-\(n + 1).png")
            guard let dest = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil) else { continue }
            CGImageDestinationAddImage(dest, img, nil)
            guard CGImageDestinationFinalize(dest) else { continue }
            try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
            if first == nil { first = img }
            n += 1
        }
        guard let img = first else { result = ["ok": false, "error": hidden > 0 ? "hidden" : "capture"]; return }
        result = ["ok": true, "n": n, "hidden": hidden, "w": img.width, "h": img.height]
    } catch {
        let s = "\(error)"
        result = ["ok": false, "error": s.contains("declined") || s.contains("-3801") ? "denied" : "capture"]
    }
}
if sem.wait(timeout: .now() + 8) == .timedOut { done(["ok": false, "error": "timeout"]) }
done(result)
