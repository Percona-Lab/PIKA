// zoom-speakers: who is unmuted in a Zoom meeting, for naming PIKA's call voices.
// Prints one JSON line whenever the answer changes:
//   {"trusted":false}                                   no Accessibility permission yet
//   {"meeting":true,"unmuted":["Ana"],"people":["Ana","Bo",...]}
//   {"meeting":false}
// Reads only the participant labels Zoom gives its video tiles ("Ana, Computer
// audio unmuted, Video on") through macOS Accessibility. No audio, no pictures;
// nothing leaves this Mac. In a big meeting people unmute to talk, so one other
// unmuted person while a call voice speaks is very likely that voice.
import Cocoa
import ApplicationServices

setvbuf(stdout, nil, _IOLBF, 0)

func attr(_ e: AXUIElement, _ a: String) -> AnyObject? {
    var v: AnyObject?
    return AXUIElementCopyAttributeValue(e, a as CFString, &v) == .success ? v : nil
}
func json(_ obj: [String: Any]) -> String {
    guard let d = try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys]) else { return "" }
    return String(data: d, encoding: .utf8) ?? ""
}
func say(_ obj: [String: Any]) { print(json(obj)) }

/// "<name>, Computer audio unmuted, Video on" (also Phone audio) -> (name, unmuted)
/// Zoom, asked fresh each time. NSWorkspace's list only refreshes while a run loop runs,
/// so this long-lived helper kept a stale list and never saw Zoom after Zoom restarted.
func zoomApp() -> NSRunningApplication? {
    NSRunningApplication.runningApplications(withBundleIdentifier: "us.zoom.xos").first { !$0.isTerminated }
}

func tile(_ label: String) -> (String, Bool)? {
    let parts = label.components(separatedBy: ", ")
    guard parts.count >= 2, let a = parts.dropFirst().first(where: { $0.lowercased().contains("audio") }) else { return nil }
    let name = parts[0].trimmingCharacters(in: .whitespaces)
    guard !name.isEmpty, name.count <= 80 else { return nil }
    let l = a.lowercased()
    if l.hasSuffix("unmuted") { return (name, true) }
    if l.hasSuffix("muted") { return (name, false) }
    return nil
}

func scan(_ e: AXUIElement, _ depth: Int, _ seen: inout [String: Bool], _ budget: inout Int) {
    budget -= 1
    if depth > 30 || budget < 0 { return }
    if let d = attr(e, kAXDescriptionAttribute) as? String, let (n, on) = tile(d) {
        seen[n] = (seen[n] ?? false) || on
    }
    for c in (attr(e, kAXChildrenAttribute) as? [AXUIElement] ?? []) { scan(c, depth + 1, &seen, &budget) }
}

// zoom-speakers --dump FILE: write every Zoom window's structure once (roles and labels),
// to see what else Zoom shows, such as a captions panel. Run on request only.
if CommandLine.arguments.count == 3 && CommandLine.arguments[1] == "--dump" {
    guard AXIsProcessTrusted() else { print("not trusted"); exit(1) }
    var text = ""
    func walk(_ e: AXUIElement, _ d: Int) {
        if d > 40 || text.count > 4_000_000 { return }
        func s(_ a: String) -> String { ((attr(e, a) as? String) ?? "").replacingOccurrences(of: "\n", with: " ") }
        text += String(repeating: " ", count: d) + [s(kAXRoleAttribute), s(kAXSubroleAttribute), "t=" + s(kAXTitleAttribute),
            "d=" + s(kAXDescriptionAttribute), "v=" + s(kAXValueAttribute), "id=" + s("AXIdentifier")].joined(separator: " | ") + "\n"
        for c in (attr(e, kAXChildrenAttribute) as? [AXUIElement] ?? []) { walk(c, d + 1) }
    }
    if let zoom = zoomApp() {
        for w in (attr(AXUIElementCreateApplication(zoom.processIdentifier), kAXWindowsAttribute) as? [AXUIElement] ?? []) { walk(w, 0) }
    }
    FileManager.default.createFile(atPath: CommandLine.arguments[2], contents: text.data(using: .utf8),
                                   attributes: [.posixPermissions: 0o600])
    print("wrote \(text.count) characters")
    exit(0)
}

var last = ""
var trustedSaid = false
while true {
    if !AXIsProcessTrusted() {
        if !trustedSaid { say(["trusted": false]); trustedSaid = true; last = "" }
        Thread.sleep(forTimeInterval: 10)
        continue
    }
    trustedSaid = false
    var seen: [String: Bool] = [:]
    var inMeeting = false
    if let zoom = zoomApp() {
        let app = AXUIElementCreateApplication(zoom.processIdentifier)
        for w in (attr(app, kAXWindowsAttribute) as? [AXUIElement] ?? []) {
            let id = attr(w, "AXIdentifier") as? String ?? ""
            let title = attr(w, kAXTitleAttribute) as? String ?? ""
            guard id.hasPrefix("zm.meeting") || title == "Zoom Meeting" else { continue }
            inMeeting = true
            var budget = 20000
            scan(w, 0, &seen, &budget)
        }
    }
    let msg: [String: Any] = inMeeting
        ? ["meeting": true, "unmuted": seen.filter { $0.value }.keys.sorted(), "people": seen.keys.sorted()]
        : ["meeting": false]
    let line = json(msg)                       // sorted keys: the same answer prints the same
    if line != last { print(line); last = line }
    RunLoop.current.run(until: Date(timeIntervalSinceNow: inMeeting ? 0.5 : 3))   // also keeps app info current
}
