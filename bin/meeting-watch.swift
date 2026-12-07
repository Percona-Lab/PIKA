// meeting-watch: tells PIKA's server when a Zoom meeting starts and ends.
// Prints one JSON line whenever the answer changes: {"zoom":true,"how":"mic"}.
// Two signals, either is enough:
//   mic     the Zoom app has a microphone input running (Core Audio process
//           objects, macOS 14.2+). Needs no permission.
//   window  a window named "Zoom Meeting" or "Zoom Webinar" is on screen. Only
//           visible with Screen & System Audio Recording, which PIKA already has.
// Reads nothing else: no audio, no window contents, no other app's names leave here.
import CoreAudio
import CoreGraphics
import Foundation

func fourcc(_ s: String) -> UInt32 { s.utf8.reduce(0) { ($0 << 8) | UInt32($1) } }
let kProcList = fourcc("prs#"), kBundle = fourcc("pbid"), kRunIn = fourcc("piri")

func zoomMicOn() -> Bool {
    var addr = AudioObjectPropertyAddress(mSelector: kProcList, mScope: kAudioObjectPropertyScopeGlobal,
                                          mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size) == noErr,
          size > 0 else { return false }
    var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
    guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids) == noErr
    else { return false }
    for id in ids {
        var a = AudioObjectPropertyAddress(mSelector: kBundle, mScope: kAudioObjectPropertyScopeGlobal,
                                           mElement: kAudioObjectPropertyElementMain)
        var name: Unmanaged<CFString>?
        var sz = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        guard AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &name) == noErr,
              let bid = name?.takeRetainedValue() as String?, bid.hasPrefix("us.zoom.") else { continue }
        a.mSelector = kRunIn
        var on: UInt32 = 0
        sz = UInt32(MemoryLayout<UInt32>.size)
        if AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &on) == noErr, on != 0 { return true }
    }
    return false
}

func zoomWindowOn() -> Bool {
    guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
            as? [[String: Any]] else { return false }
    for w in list where (w[kCGWindowOwnerName as String] as? String) == "zoom.us" {
        let n = (w[kCGWindowName as String] as? String) ?? ""
        if n == "Zoom Meeting" || n == "Zoom Webinar" || n.hasPrefix("Zoom Meeting ") { return true }
    }
    return false
}

setvbuf(stdout, nil, _IOLBF, 0)
if CommandLine.arguments.contains("--once") {
    print("{\"mic\":\(zoomMicOn()),\"window\":\(zoomWindowOn())}")
    exit(0)
}
var last: String? = nil, prev: String? = nil
while true {
    let mic = zoomMicOn(), win = zoomWindowOn()
    let state = (mic || win) ? "{\"zoom\":true,\"how\":\"\(mic ? "mic" : "window")\"}" : "{\"zoom\":false}"
    if state == prev && state != last { print(state); last = state }   // same answer twice: not a blip
    prev = state
    if getppid() == 1 { exit(0) }        // the server is gone
    Thread.sleep(forTimeInterval: 1)
}
