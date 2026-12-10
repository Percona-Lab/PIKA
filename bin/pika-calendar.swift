// pika-calendar: the next meetings from the Mac's Calendar app (Google accounts included,
// once added in System Settings > Internet Accounts). Run by PIKA's server, so macOS asks
// for and remembers the Calendars permission for PIKA (PIKA Background). Reads only.
//   pika-calendar status        {"access":"granted|denied|undetermined"}
//   pika-calendar request       asks macOS for access (shows the system prompt once)
//   pika-calendar next HOURS    {"access":"granted","events":[...]} timed events starting within HOURS
import AppKit
import EventKit
import Foundation

let store = EKEventStore()

// Run as "PIKA Calendar.app" (its own small app, so macOS can ask for Calendars), PIKA passes
// --out FILE and reads the answer from there.
let outFile: String? = {
    let a = CommandLine.arguments
    if let i = a.firstIndex(of: "--out"), i + 1 < a.count { return a[i + 1] }
    return nil
}()

func say(_ obj: [String: Any]) {
    guard let d = try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys]),
          let s = String(data: d, encoding: .utf8) else { return }
    if let f = outFile {
        FileManager.default.createFile(atPath: f, contents: (s + "\n").data(using: .utf8), attributes: [.posixPermissions: 0o600])
    } else {
        print(s)
    }
}

func access() -> String {
    let st = EKEventStore.authorizationStatus(for: .event)
    if #available(macOS 14.0, *) {
        switch st {
        case .fullAccess: return "granted"
        case .writeOnly, .denied, .restricted: return "denied"
        default: return "undetermined"
        }
    }
    switch st.rawValue {
    case 3: return "granted"                 // .authorized before macOS 14
    case 1, 2: return "denied"
    default: return "undetermined"
    }
}

let iso: ISO8601DateFormatter = {
    let f = ISO8601DateFormatter()
    f.formatOptions = [.withInternetDateTime]
    return f
}()
let videoLink = try! NSRegularExpression(
    pattern: "https://[\\w.-]*(zoom\\.us/(j|my|w)/|meet\\.google\\.com/|teams\\.microsoft\\.com/l/meetup|app\\.slack\\.com/huddle)[^\\s<>\"']*",
    options: .caseInsensitive)

func firstVideoLink(_ texts: [String?]) -> String {
    for t in texts.compactMap({ $0 }) {
        if let m = videoLink.firstMatch(in: t, range: NSRange(t.startIndex..., in: t)),
           let r = Range(m.range, in: t) { return String(t[r]) }
    }
    return ""
}

func email(_ p: EKParticipant) -> String {
    let u = p.url.absoluteString
    return u.lowercased().hasPrefix("mailto:") ? String(u.dropFirst(7)) : ""
}

func clean(_ s: String?, _ n: Int) -> String {
    let t = (s ?? "").split(whereSeparator: { $0.isNewline || $0 == "\t" }).joined(separator: " ")
    return String(t.prefix(n))
}

/// A Google account is set up in the Mac's Calendar (System Settings > Internet Accounts > Google).
func hasGoogle() -> Bool {
    guard access() == "granted" else { return false }
    return store.calendars(for: .event).contains { c in
        let src = (c.source?.title ?? "").lowercased()
        return src.contains("google") || src.contains("gmail") || src.hasSuffix("@percona.com")
            || (c.source?.sourceType == .calDAV && src.contains("@"))
    }
}

let args = CommandLine.arguments
switch args.count > 1 ? args[1] : "" {
case "status":
    say(["access": access(), "google": hasGoogle()])
case "request":
    if access() == "undetermined" {               // macOS only asks an app that can come to the front
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        NSApp.activate(ignoringOtherApps: true)
    }
    let done = DispatchSemaphore(value: 0)
    var ok = false, why = ""
    if #available(macOS 14.0, *) {
        store.requestFullAccessToEvents { g, e in ok = g; why = e.map { "\($0)" } ?? ""; done.signal() }
    } else {
        store.requestAccess(to: .event) { g, e in ok = g; why = e.map { "\($0)" } ?? ""; done.signal() }
    }
    _ = done.wait(timeout: .now() + 120)
    say(["access": ok ? "granted" : access(), "error": String(why.prefix(300))])
case "next":
    guard access() == "granted" else { say(["access": access(), "events": []]); exit(0) }
    let hours = Double(args.count > 2 ? args[2] : "24") ?? 24
    let now = Date()
    let pred = store.predicateForEvents(withStart: now.addingTimeInterval(-3 * 3600),
                                        end: now.addingTimeInterval(hours * 3600), calendars: nil)
    var out: [[String: Any]] = []
    for e in store.events(matching: pred).sorted(by: { $0.startDate < $1.startDate }) {
        if e.isAllDay || e.endDate <= now { continue }
        let people = e.attendees ?? []
        if people.contains(where: { $0.isCurrentUser && $0.participantStatus == .declined }) { continue }
        if e.availability == .free && people.isEmpty { continue }
        let link = firstVideoLink([e.url?.absoluteString, e.location, e.notes])
        out.append([
            "id": "\(e.calendarItemExternalIdentifier ?? e.eventIdentifier ?? "")@\(Int(e.startDate.timeIntervalSince1970))",
            "title": clean(e.title, 200),
            "start": iso.string(from: e.startDate),
            "end": iso.string(from: e.endDate),
            "calendar": clean(e.calendar?.title, 80),
            "organizer": clean(e.organizer?.name, 80) + (e.organizer.map { " <\(email($0))>" } ?? ""),
            "attendees": people.prefix(60).map { p in
                ["name": clean(p.name, 80), "email": email(p), "me": p.isCurrentUser] as [String: Any]
            },
            "video": link.isEmpty ? "" : String(link.prefix(300)),
        ])
        if out.count >= 30 { break }
    }
    say(["access": "granted", "events": out, "google": hasGoogle()])
default:
    FileHandle.standardError.write("usage: pika-calendar status | request | next HOURS\n".data(using: .utf8)!)
    exit(2)
}
