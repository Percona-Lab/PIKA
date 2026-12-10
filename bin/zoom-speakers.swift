// zoom-speakers: who is unmuted in a Zoom meeting, for naming PIKA's call voices.
// Prints one JSON line whenever the answer changes:
//   {"trusted":false}                                   no Accessibility permission yet
//   {"meeting":true,"unmuted":["Ana"],"people":["Ana","Bo",...]}
//   {"meeting":false}
//   {"chat":[{"from":"Ana","time":"5:27 PM","text":"...","reply_to":"Bo","replies":3}]}   new chat messages
// Chat is read from Zoom's chat panel (only while it is open), the same way.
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

var chatPanel = false        // Zoom's chat panel is open (set while reading it)
/// Zoom's chat messages on screen: each is a ZMTextMessageCellView with the sender's profile button,
/// a time, the text, and for thread replies "<sender>, replying to <who>".
func chatMessages(_ e: AXUIElement, _ depth: Int, _ out: inout [[String: Any]], _ budget: inout Int) {
    budget -= 1
    if depth > 40 || budget < 0 { return }
    let kids = attr(e, kAXChildrenAttribute) as? [AXUIElement] ?? []
    if !chatPanel, (attr(e, kAXRoleAttribute) as? String) == "AXTable",
       ((attr(e, kAXDescriptionAttribute) as? String) ?? "").hasPrefix("Chat list") {
        chatPanel = true
    }
    if (attr(e, "AXIdentifier") as? String) == "ZMTextMessageCellView" {
        var from = "", time = "", text = "", replyTo = "", replies = 0
        for c in kids {
            let role = attr(c, kAXRoleAttribute) as? String ?? ""
            let d = (attr(c, kAXDescriptionAttribute) as? String ?? "").trimmingCharacters(in: .whitespaces)
            let v = (attr(c, kAXValueAttribute) as? String ?? "").trimmingCharacters(in: .whitespaces)
            if role == "AXButton" {
                if from.isEmpty, !d.contains("emoji"), !d.hasSuffix("replies"), !d.hasSuffix("reply") {
                    from = d.hasSuffix(" Profile") ? String(d.dropLast(8)) : d
                } else if let n = Int(d.components(separatedBy: " ").first ?? ""), d.contains("repl") {
                    replies = n
                }
            } else if role == "AXStaticText", time.isEmpty, v.range(of: #"^\d{1,2}:\d\d([\s\x{202F}\x{00A0}]?[AP]M)?$"#, options: .regularExpression) != nil {
                time = v
            } else if let r = d.range(of: ", replying to ") {
                replyTo = String(d[r.upperBound...])
            } else if text.isEmpty, !v.isEmpty, v == d {
                text = v
            }
        }
        if !from.isEmpty && !text.isEmpty {
            var m: [String: Any] = ["from": from, "time": time, "text": String(text.prefix(2000))]
            if replies > 0 { m["replies"] = replies }              // a thread's first message
            else if !replyTo.isEmpty { m["reply_to"] = replyTo }   // Zoom names the thread's starter
            out.append(m)
        }
        return
    }
    for c in kids { chatMessages(c, depth + 1, &out, &budget) }
}

var chatSeen = Set<String>()
var chatHistory: [[String: Any]] = []     // every message seen this run, oldest first (threads scroll away)
var threadCounts: [String: Int] = [:]      // thread starter -> its "N replies", to see which thread a reply joined
func chatKey(_ m: [String: Any]) -> String { "\(m["from"] ?? "")|\(m["time"] ?? "")|\(m["text"] ?? "")" }
var chatOpen = false
/// The messages not seen before, each reply with the start of the message that began its thread.
func newMessages(_ msgs: [[String: Any]]) -> [[String: Any]] {
    // Threads whose reply count just went up: a new reply belongs to the one started by its person.
    var bumped: [[String: Any]] = []
    for m in msgs {                          // a message's first reply turns no count into "1 reply"
        let n = (m["replies"] as? Int) ?? 0, k = chatKey(m)
        if let old = threadCounts[k], n > old { bumped.append(m) }
        threadCounts[k] = n
    }
    var fresh: [[String: Any]] = []
    for (i, var m) in msgs.enumerated() {
        guard chatSeen.insert(chatKey(m)).inserted else { continue }
        if let to = m["reply_to"] as? String {
            let root = bumped.first { ($0["from"] as? String) == to }
                ?? msgs[..<i].last { ($0["from"] as? String) == to && $0["replies"] != nil }   // nearest thread above it
                ?? msgs[..<i].last { ($0["from"] as? String) == to && $0["reply_to"] == nil }
                ?? chatHistory.last { ($0["from"] as? String) == to && $0["replies"] != nil }   // scrolled away since
                ?? chatHistory.last { ($0["from"] as? String) == to && $0["reply_to"] == nil }
            if let r = root {
                m["reply_text"] = String((r["text"] as? String ?? "").prefix(300))
                m["reply_time"] = r["time"] as? String ?? ""
            }
        }
        fresh.append(m)
        chatHistory.append(m)
        if chatHistory.count > 3000 { chatHistory.removeFirst(500) }
    }
    return fresh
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
    if let zoom = zoomApp() {                    // and what the chat reader makes of it
        var msgs: [[String: Any]] = [], budget = 40000
        for w in (attr(AXUIElementCreateApplication(zoom.processIdentifier), kAXWindowsAttribute) as? [AXUIElement] ?? []) {
            chatMessages(w, 0, &msgs, &budget)
        }
        text += "CHAT " + json(["chat": newMessages(msgs)]) + "\n"
    }
    FileManager.default.createFile(atPath: CommandLine.arguments[2], contents: text.data(using: .utf8),
                                   attributes: [.posixPermissions: 0o600])
    print("wrote \(text.count) characters")
    exit(0)
}

var lastChatLook = Date.distantPast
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
    if inMeeting, let zoom = zoomApp(), Date().timeIntervalSince(lastChatLook) >= 2 {
        lastChatLook = Date()
        let app = AXUIElementCreateApplication(zoom.processIdentifier)
        var msgs: [[String: Any]] = [], budget = 40000
        chatPanel = false
        for w in (attr(app, kAXWindowsAttribute) as? [AXUIElement] ?? []) { chatMessages(w, 0, &msgs, &budget) }
        chatOpen = chatPanel
        let fresh = newMessages(msgs)
        if !fresh.isEmpty { say(["chat": fresh]) }
    }
    let msg: [String: Any] = inMeeting
        ? ["meeting": true, "unmuted": seen.filter { $0.value }.keys.sorted(), "people": seen.keys.sorted(), "chat_open": chatOpen]
        : ["meeting": false]
    let line = json(msg)                       // sorted keys: the same answer prints the same
    if line != last { print(line); last = line }
    RunLoop.current.run(until: Date(timeIntervalSinceNow: inMeeting ? 0.5 : 3))   // also keeps app info current
}
