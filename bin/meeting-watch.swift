// meeting-watch: tells PIKA's server when a call starts and ends.
// Prints one JSON line whenever the answer changes:
//   {"meeting":true,"app":"zoom","how":"mic"}   app: zoom | meet | slack
//   {"meeting":false}
// Signals (no audio and no window contents are read; nothing leaves this Mac):
//   zoom   the Zoom app has a microphone input running, or a "Zoom Meeting" window
//   slack  the Slack app has a microphone input running (a huddle)
//   meet   a browser has a microphone input running and a window titled for
//          Google Meet; it then counts until the browser lets go of the mic,
//          so switching tabs does not end the call
// Microphone use comes from Core Audio process objects (macOS 14.2+, no
// permission). Window titles need Screen & System Audio Recording, which PIKA has.
import CoreAudio
import CoreGraphics
import Foundation

func fourcc(_ s: String) -> UInt32 { s.utf8.reduce(0) { ($0 << 8) | UInt32($1) } }
let kProcList = fourcc("prs#"), kBundle = fourcc("pbid"), kRunIn = fourcc("piri")
let browsers = ["com.google.Chrome", "com.apple.WebKit", "com.apple.Safari", "company.thebrowser",
                "com.microsoft.edgemac", "com.brave.Browser", "org.mozilla.firefox", "com.vivaldi.Vivaldi",
                "com.operasoftware.Opera"]
let browserOwners = ["Google Chrome", "Safari", "Arc", "Microsoft Edge", "Brave Browser", "Firefox", "Vivaldi", "Opera"]

/// Bundle IDs of apps whose microphone input is running right now.
func micUsers() -> [String] {
    var addr = AudioObjectPropertyAddress(mSelector: kProcList, mScope: kAudioObjectPropertyScopeGlobal,
                                          mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size) == noErr,
          size > 0 else { return [] }
    var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
    guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids) == noErr
    else { return [] }
    var out: [String] = []
    for id in ids {
        var a = AudioObjectPropertyAddress(mSelector: kRunIn, mScope: kAudioObjectPropertyScopeGlobal,
                                           mElement: kAudioObjectPropertyElementMain)
        var on: UInt32 = 0
        var sz = UInt32(MemoryLayout<UInt32>.size)
        guard AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &on) == noErr, on != 0 else { continue }
        a.mSelector = kBundle
        var name: Unmanaged<CFString>?
        sz = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        if AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &name) == noErr,
           let bid = name?.takeRetainedValue() as String? { out.append(bid) }
    }
    return out
}

func windows() -> [(owner: String, title: String)] {
    guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
            as? [[String: Any]] else { return [] }
    return list.map { (($0[kCGWindowOwnerName as String] as? String) ?? "", ($0[kCGWindowName as String] as? String) ?? "") }
}

func isMeetTitle(_ t: String) -> Bool {
    t.hasPrefix("Meet - ") || t.hasPrefix("Meet – ") || t.contains("meet.google.com") || t.hasPrefix("Google Meet")
}

var meetLatched = false

func probe() -> (app: String, how: String)? {
    let mics = micUsers(), wins = windows()
    let has = { (p: String) in mics.contains { $0.hasPrefix(p) } }
    if has("us.zoom.") { return ("zoom", "mic") }
    if wins.contains(where: { $0.owner == "zoom.us" && ($0.title == "Zoom Meeting" || $0.title == "Zoom Webinar" || $0.title.hasPrefix("Zoom Meeting ")) }) {
        return ("zoom", "window")
    }
    if has("com.tinyspeck.slackmacgap") { return ("slack", "mic") }
    let browserMic = browsers.contains { has($0) }
    if !browserMic { meetLatched = false; return nil }
    if wins.contains(where: { browserOwners.contains($0.owner) && isMeetTitle($0.title) }) { meetLatched = true }
    return meetLatched ? ("meet", "mic") : nil
}

func encode(_ r: (app: String, how: String)?) -> String {
    guard let r = r else { return "{\"meeting\":false}" }
    return "{\"meeting\":true,\"app\":\"\(r.app)\",\"how\":\"\(r.how)\"}"
}

setvbuf(stdout, nil, _IOLBF, 0)
if CommandLine.arguments.contains("--once") {
    print(encode(probe()))
    if CommandLine.arguments.contains("--debug") { print("mic users:", micUsers()) }
    exit(0)
}
var last: String? = nil, prev: String? = nil
while true {
    let state = encode(probe())
    if state == prev && state != last { print(state); last = state }   // same answer twice: not a blip
    prev = state
    if getppid() == 1 { exit(0) }        // the server is gone
    Thread.sleep(forTimeInterval: 1)
}
