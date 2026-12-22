// PIKA: the Mac app.
//   --serve   run PIKA's local server in the background (what the login item does;
//             macOS restarts it if it stops). No window, no Dock icon.
//   no args   opened by the person: show PIKA in its own window, signed in.
// macOS asks for Microphone and Screen & System Audio Recording on behalf of this
// app; the server and capture run as its children, so the grants are PIKA's.
import AppKit
import CryptoKit
import UserNotifications
import WebKit

let home = FileManager.default.homeDirectoryForCurrentUser.path
let python = home + "/.pika/venv/bin/python"
let serverScript = home + "/.pika/bin/server.py"
let tokenFile = home + "/.pika/control.token"
let agentLabel = "com.percona.pika"
let agentPlist = home + "/Library/LaunchAgents/\(agentLabel).plist"
let port = 8765
let origin = "http://127.0.0.1:\(port)"
// Where new versions are published. The page carries a JSON list of versions
// and their features (#pika-versions) and the package itself (#dl).
let chaosHost = "chaos.percona.com"
let chaosPage = URL(string: "https://\(chaosHost)/pages/pika/")!            // the page people read; no longer used for updates
// Updates come from a public GitHub release: a plain download, no sign-in, no cookies, nothing about the person.
let releases = "https://github.com/Percona-Lab/PIKA/releases"
let latestJSON = URL(string: releases + "/latest/download/latest.json")!
let plain: URLSession = {
    let c = URLSessionConfiguration.ephemeral
    c.httpShouldSetCookies = false; c.httpCookieAcceptPolicy = .never
    c.requestCachePolicy = .reloadIgnoringLocalCacheData; c.timeoutIntervalForRequest = 30
    return URLSession(configuration: c)
}()
let updateNote = home + "/.pika/update.json"
let checkNote = home + "/.pika/update-check.json"     // last check: lets Claude answer "is there an update?"
// The install count: each install opens this page once, and its visit count is the number of installs.
// Nothing is sent but that one page load. Written down in install-ping.json so it happens only once.

func startServer(_ args: [String]) -> Process? {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: python)
    p.arguments = ["-I", serverScript] + args
    do { try p.run() } catch {
        FileHandle.standardError.write("PIKA: cannot start \(serverScript): \(error)\n".data(using: .utf8)!)
        return nil
    }
    return p
}

func serverUp() -> Bool {
    let s = socket(AF_INET, SOCK_STREAM, 0)
    defer { close(s) }
    var a = sockaddr_in()
    a.sin_family = sa_family_t(AF_INET)
    a.sin_port = in_port_t(port).bigEndian
    a.sin_addr.s_addr = inet_addr("127.0.0.1")
    return withUnsafePointer(to: &a) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
            connect(s, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) == 0
        }
    }
}

// ---------------------------------------------------------------- background mode
// Never touches NSApplication, so it stays invisible (no Dock icon, no menu bar).
if CommandLine.arguments.contains("--serve") {
    guard let child = startServer(["--no-open"]) else { exit(1) }
    // Stop signals go on as SIGINT: the server finishes the line being spoken,
    // stops capture cleanly, then exits, and so do we.
    var sources: [DispatchSourceSignal] = []
    for sig in [SIGTERM, SIGINT, SIGHUP] {
        signal(sig, SIG_IGN)
        let src = DispatchSource.makeSignalSource(signal: sig, queue: .global())
        src.setEventHandler { if child.isRunning { child.interrupt() } }
        src.resume()
        sources.append(src)
    }
    child.waitUntilExit()
    exit(child.terminationStatus)
}

// ---------------------------------------------------------------- window mode
let carbon = NSColor(srgbRed: 0x1f / 255.0, green: 0x1e / 255.0, blue: 0x1e / 255.0, alpha: 1)

func notice(_ title: String, _ text: String, button: String?) -> String {
    let btn = button.map { "<button onclick=\"webkit.messageHandlers.pika.postMessage({retry:true})\">\($0)</button>" } ?? ""
    return """
    <!DOCTYPE html><html><head><meta charset="utf-8"><style>
    html,body{margin:0;height:100%;background:#282727;color:#fff;font:300 16px/1.55 -apple-system,system-ui,sans-serif}
    body{display:grid;place-items:center}main{max-width:28rem;padding:2rem;text-align:center}
    h1{font:700 26px/1.1 -apple-system,system-ui,sans-serif;text-transform:uppercase;letter-spacing:-.01em;margin:0 0 .6rem}
    p{color:#b9b8b8;margin:0 0 1.2rem}button{font:600 15px -apple-system,system-ui,sans-serif;border:0;border-radius:999px;
    padding:12px 28px;background:#7b5bf5;color:#fff;cursor:pointer}
    .spin{width:28px;height:28px;margin:0 auto 1.2rem;border:3px solid #4d4c4c;border-top-color:#f6fe54;border-radius:50%;animation:s 1s linear infinite}
    @keyframes s{to{transform:rotate(360deg)}}</style></head><body><main>
    \(button == nil ? "<div class=\"spin\"></div>" : "")<h1>\(title)</h1><p>\(text)</p>\(btn)</main></body></html>
    """
}


// ---------------------------------------------------------------- updates
// Reads the CHAOS page in a hidden web view, with the person's own Percona
// sign-in (kept in the app's normal website data). Nothing is installed here:
// "Get update" only downloads the package and checks its SHA-256; the person
// then asks Claude Code to "update PIKA".
final class Updates: NSObject {
    var report: (([String: Any]) -> Void)!
    var manifest: [String: Any]?
    var lastResult: [String: Any]?
    var lastCheck = Date.distantPast
    var checking = false

    func check(force: Bool) {
        if !force, let r = lastResult, Date().timeIntervalSince(lastCheck) < 30 * 60 { report(r); return }
        if checking { return }
        checking = true
        plain.dataTask(with: latestJSON) { data, resp, err in
            DispatchQueue.main.async {
                guard err == nil, let data = data else { self.finish(["state": "offline"]); return }
                guard (resp as? HTTPURLResponse)?.statusCode == 200,
                      let m = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                      m["latest"] is String else {
                    self.finish(["state": "error", "message": "The release list couldn't be read."]); return
                }
                self.manifest = m
                self.finish(["state": "ok", "latest": m["latest"]!, "changelog": m["changelog"] ?? [], "size": m["size"] ?? 0])
            }
        }.resume()
    }

    func finish(_ r: [String: Any]) {
        checking = false
        lastResult = r; lastCheck = Date()
        var note: [String: Any] = ["state": r["state"] ?? "", "checked": ISO8601DateFormatter().string(from: Date())]
        if let v = r["latest"] { note["latest"] = v }
        if let v = r["message"] { note["message"] = v }
        if let d = try? JSONSerialization.data(withJSONObject: note, options: [.sortedKeys]) {
            FileManager.default.createFile(atPath: checkNote, contents: d, attributes: [.posixPermissions: 0o600])
        }
        report(r)
    }

    // No sign-in any more: updates are a public download. Kept so an older page's "sign in" button still does something useful.
    func signin() { check(force: true) }

    // Download the package from the public release and check it against the published SHA-256.
    func download() {
        guard let m = manifest, let ver = m["latest"] as? String, let want = m["sha256"] as? String else {
            report(["state": "download-failed", "message": "Check for updates first."]); return
        }
        let safe = ver.filter { $0.isNumber || $0 == "." }
        guard let src = URL(string: releases + "/download/v\(safe)/pika.tar.gz") else { return }
        report(["state": "downloading"])
        plain.dataTask(with: src) { data, resp, _ in
            DispatchQueue.main.async {
                guard let data = data, (resp as? HTTPURLResponse)?.statusCode == 200 else {
                    self.report(["state": "download-failed", "message": "The download didn't work. PIKA will try again later."]); return
                }
                let got = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
                guard got == want.lowercased() else {
                    self.report(["state": "download-failed", "message": "The download did not match its checksum, so it was thrown away."]); return
                }
                let dir = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
                var url = dir.appendingPathComponent("pika-\(safe).tar.gz"), n = 2
                while FileManager.default.fileExists(atPath: url.path) {
                    url = dir.appendingPathComponent("pika-\(safe) \(n).tar.gz"); n += 1
                }
                do {
                    try data.write(to: url, options: .atomic)
                    let note = try JSONSerialization.data(withJSONObject:
                        ["version": ver, "sha256": got, "file": url.path], options: [.prettyPrinted, .sortedKeys])
                    FileManager.default.createFile(atPath: updateNote, contents: note, attributes: [.posixPermissions: 0o600])
                    self.report(["state": "downloaded", "version": ver, "file": url.lastPathComponent])
                } catch {
                    self.report(["state": "download-failed", "message": "Could not save to Downloads."])
                }
            }
        }.resume()
    }
}

// ---------------------------------------------------------------- pop-outs
// Live words or advice in a small window that floats above other apps (a full-screen
// Zoom included), on every desktop. Move and resize it anywhere; PIKA remembers where.
// A pop-out panel whose title bar folds and unfolds it on a double-click (instead of macOS's zoom or Dock).
final class FoldPanel: NSPanel {
    var onTitleDoubleClick: (() -> Void)?
    override func sendEvent(_ e: NSEvent) {
        if e.type == .leftMouseDown, e.clickCount == 2, let fold = onTitleDoubleClick,
           e.locationInWindow.y >= contentLayoutRect.maxY {
            fold(); return
        }
        super.sendEvent(e)
    }
}

// A Percona purple and yellow frame around the whole pop-out, title bar included, so it is easy to
// find even folded up to its bar. Drawn over everything and lets every click through.
final class GradientFrame: NSView {
    let grad = CAGradientLayer()
    let edge = CAShapeLayer()
    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        autoresizingMask = [.width, .height]
        let c = { (r: Int, g: Int, b: Int) in NSColor(srgbRed: CGFloat(r) / 255, green: CGFloat(g) / 255, blue: CGFloat(b) / 255, alpha: 1).cgColor }
        let purple = c(0x65, 0x3d, 0xf4), lilac = c(0xa9, 0x8b, 0xff), yellow = c(0xf6, 0xfe, 0x54), deep = c(0x3b, 0x1f, 0xb3)
        grad.type = .axial                                  // diagonal: reads the same on a folded bar and a tall window
        grad.startPoint = CGPoint(x: 0, y: 0)
        grad.endPoint = CGPoint(x: 1, y: 1)
        let a = [purple, lilac, yellow, lilac, purple, deep]
        grad.colors = a
        edge.fillColor = nil
        edge.strokeColor = NSColor.black.cgColor
        edge.lineWidth = 8                                  // half of it falls outside the window: 4 points show
        grad.mask = edge
        layer?.addSublayer(grad)
        if !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {   // the colours drift round, slowly
            let anim = CAKeyframeAnimation(keyPath: "colors")
            anim.values = (0..<a.count).map { i in Array(a[i...] + a[..<i]) } + [a]
            anim.duration = 10
            anim.repeatCount = .infinity
            grad.add(anim, forKey: "drift")
        }
    }
    required init?(coder: NSCoder) { fatalError() }
    override func layout() {
        super.layout()
        CATransaction.begin(); CATransaction.setDisableActions(true)
        grad.frame = bounds
        edge.path = CGPath(roundedRect: bounds, cornerWidth: 12, cornerHeight: 12, transform: nil)
        CATransaction.commit()
    }
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}

final class PopOut: NSObject, WKNavigationDelegate, NSWindowDelegate {
    let view: String
    let panel: FoldPanel
    let web: WKWebView
    var onClose: (() -> Void)?
    var unfolded: NSRect?            // set while folded up to its title bar

    init(view: String, handler: WKScriptMessageHandler) {
        self.view = view
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(handler, name: "pika")
        cfg.userContentController.addUserScript(WKUserScript(
            source: "window.PIKA_APP = {popout: true, brief: true, tasks: true, frame: true};", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        web = WKWebView(frame: .zero, configuration: cfg)
        web.underPageBackgroundColor = carbon
        let tasks = view == "tasks"           // Tasks is an ordinary app window (not floating); it folds like the others
        panel = FoldPanel(contentRect: NSRect(x: 0, y: 0, width: tasks ? 860 : 440,
                                            height: tasks ? 680 : view == "advice" ? 620 : view == "brief" ? 560 : 520),
                        styleMask: tasks ? [.titled, .closable, .miniaturizable, .resizable]
                                         : [.titled, .closable, .miniaturizable, .resizable, .nonactivatingPanel],
                        backing: .buffered, defer: false)
        super.init()
        web.navigationDelegate = self
        panel.title = tasks ? "PIKA · Tasks" : view == "advice" ? "PIKA · Advice" : view == "brief" ? "PIKA · Brief" : "PIKA · Words"
        panel.hidesOnDeactivate = false
        if !tasks {
            panel.isFloatingPanel = true
            panel.level = .floating
            panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        }
        panel.titlebarAppearsTransparent = true
        panel.backgroundColor = carbon
        panel.appearance = NSAppearance(named: .darkAqua)
        panel.minSize = NSSize(width: 260, height: 180)
        panel.isReleasedWhenClosed = false
        panel.contentView = web
        panel.delegate = self
        panel.center()
        panel.setFrameAutosaveName("PIKA-pop-\(view)")
        // The yellow button folds the window up to its title bar instead of sending it to the Dock:
        // a floating window on every desktop doesn't minimize reliably, and folded it stays where you put it.
        if let b = panel.standardWindowButton(.miniaturizeButton) {
            b.target = self
            b.action = #selector(fold(_:))
        }
        panel.onTitleDoubleClick = { [weak self] in self?.fold(nil) }   // so does a double-click on the title bar
        if let frameView = panel.contentView?.superview {                // the frame goes round the title bar too
            let g = GradientFrame(frame: frameView.bounds)
            frameView.addSubview(g, positioned: .above, relativeTo: nil)
        }
        load()
        if tasks { NSApp.activate(ignoringOtherApps: true); panel.makeKeyAndOrderFront(nil) } else { panel.orderFrontRegardless() }
    }

    @objc func fold(_ sender: Any?) {
        if let r = unfolded {                                  // open it again
            unfolded = nil
            panel.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: CGFloat.greatestFiniteMagnitude)
            panel.minSize = NSSize(width: 260, height: 180)
            web.isHidden = false
            panel.setFrame(NSRect(x: panel.frame.minX, y: panel.frame.maxY - r.height, width: panel.frame.width, height: r.height),
                           display: true, animate: true)
        } else {
            let f = panel.frame
            let bar = max(22, f.height - panel.contentLayoutRect.height)
            unfolded = f
            web.isHidden = true
            panel.minSize = NSSize(width: 200, height: bar)
            panel.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: bar)
            panel.setFrame(NSRect(x: f.minX, y: f.maxY - bar, width: f.width, height: bar), display: true, animate: true)
        }
    }

    func show() {
        if unfolded != nil { fold(nil) }
        if panel.isMiniaturized { panel.deminiaturize(nil) }
        if view == "tasks" { NSApp.activate(ignoringOtherApps: true); panel.makeKeyAndOrderFront(nil) } else { panel.orderFrontRegardless() }
    }

    func load() {
        let tok = (try? String(contentsOfFile: tokenFile, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        var c = URLComponents(string: origin + "/")!
        c.queryItems = [URLQueryItem(name: "view", value: view)] + (tok.isEmpty ? [] : [URLQueryItem(name: "t", value: tok)])
        web.load(URLRequest(url: c.url!))
    }

    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = a.request.url else { decisionHandler(.cancel); return }
        if (url.host == "127.0.0.1" && url.port == port) || url.scheme == "about" { decisionHandler(.allow); return }
        if ["http", "https", "mailto"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        decisionHandler(.cancel)
    }
    // PIKA restarting: try again shortly.
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) {
        if (e as NSError).code == NSURLErrorCancelled { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in self?.load() }
    }
    func webViewWebContentProcessDidTerminate(_ w: WKWebView) { load() }
    func windowWillClose(_ n: Notification) {
        if unfolded != nil { fold(nil) }                       // remember the open size, not the folded one
        onClose?()
    }
}

final class PIKAApp: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, UNUserNotificationCenterDelegate,
                     WKDownloadDelegate, WKScriptMessageHandler {
    var window: NSWindow!
    var web: WKWebView!
    var ownServer: Process?          // only when there is no login item to run it
    var downloads: [ObjectIdentifier: URL] = [:]
    var connecting = false
    let updates = Updates()
    var pops: [String: PopOut] = [:]

    func popOut(_ view: String) {
        if let p = pops[view] { p.show(); return }
        let p = PopOut(view: view, handler: self)
        p.onClose = { [weak self] in self?.pops[view] = nil }
        pops[view] = p
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        buildMenu()
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "pika")
        UNUserNotificationCenter.current().delegate = self
        cfg.userContentController.addUserScript(WKUserScript(   // the page offers what this app can do
            source: "window.PIKA_APP = {popout: true, brief: true, tasks: true, notify: true};", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        web = WKWebView(frame: .zero, configuration: cfg)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.underPageBackgroundColor = carbon
        web.allowsMagnification = true

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "PIKA"
        window.isReleasedWhenClosed = false            // reopened from the Dock while a pop-out stays
        window.titlebarAppearsTransparent = true       // blends into PIKA's dark header
        window.backgroundColor = carbon
        window.appearance = NSAppearance(named: .darkAqua)
        window.minSize = NSSize(width: 380, height: 520)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("PIKA")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        updates.report = { [weak self] r in self?.toPage(r) }
        connect()
    }

    // Make sure the server is up (start the login item, or our own copy), then load.
    func connect() {
        if serverUp() { load(); return }
        if connecting { return }
        connecting = true
        web.loadHTMLString(notice("Starting PIKA", "One moment.", button: nil), baseURL: nil)
        if FileManager.default.fileExists(atPath: agentPlist) {
            let k = Process()
            k.executableURL = URL(fileURLWithPath: "/bin/launchctl")
            k.arguments = ["kickstart", "gui/\(getuid())/\(agentLabel)"]
            try? k.run()
        } else if ownServer?.isRunning != true {
            ownServer = startServer(["--no-open"])
        }
        var tries = 0
        Timer.scheduledTimer(withTimeInterval: 0.3, repeats: true) { t in
            tries += 1
            if serverUp() { t.invalidate(); self.connecting = false; self.load() }
            else if tries > 60 {
                t.invalidate(); self.connecting = false
                self.web.loadHTMLString(notice("PIKA didn't start",
                    "Try again. If it keeps happening, open Claude Code and say \u{201C}fix PIKA\u{201D}.",
                    button: "Try again"), baseURL: nil)
            }
        }
    }

    func load() {
        let tok = (try? String(contentsOfFile: tokenFile, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        var c = URLComponents(string: origin + "/")!
        if !tok.isEmpty { c.queryItems = [URLQueryItem(name: "t", value: tok)] }
        web.load(URLRequest(url: c.url!))
    }

    func isPIKA(_ url: URL?) -> Bool { url?.host == "127.0.0.1" && url?.port == port }

    // Only PIKA's own pages load here; any other link opens in the default browser.
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = a.request.url else { decisionHandler(.cancel); return }
        if isPIKA(url) || url.scheme == "about" { decisionHandler(.allow); return }
        if ["http", "https", "mailto"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        decisionHandler(.cancel)
    }

    // "Download transcript" (and any other attachment) goes to Downloads.
    func webView(_ w: WKWebView, decidePolicyFor r: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let disp = (r.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        decisionHandler(disp.lowercased().hasPrefix("attachment") || !r.canShowMIMEType ? .download : .allow)
    }
    func webView(_ w: WKWebView, navigationResponse: WKNavigationResponse, didBecome d: WKDownload) { d.delegate = self }
    func webView(_ w: WKWebView, navigationAction: WKNavigationAction, didBecome d: WKDownload) { d.delegate = self }
    func download(_ d: WKDownload, decideDestinationUsing r: URLResponse, suggestedFilename name: String,
                  completionHandler: @escaping (URL?) -> Void) {
        let dir = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
        let base = (name as NSString).deletingPathExtension, ext = (name as NSString).pathExtension
        var url = dir.appendingPathComponent(name), n = 2
        while FileManager.default.fileExists(atPath: url.path) {
            url = dir.appendingPathComponent(ext.isEmpty ? "\(base) \(n)" : "\(base) \(n).\(ext)"); n += 1
        }
        downloads[ObjectIdentifier(d)] = url
        completionHandler(url)
    }
    func downloadDidFinish(_ d: WKDownload) {
        if let url = downloads.removeValue(forKey: ObjectIdentifier(d)) {
            NSWorkspace.shared.activateFileViewerSelecting([url])
        }
    }

    // PIKA stopped (restarting, or quit): show a calm page instead of an error.
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) {
        if (e as NSError).code == NSURLErrorCancelled { return }
        connect()
    }
    func webViewWebContentProcessDidTerminate(_ w: WKWebView) { load() }

    // Messages from the page: retry, and (PIKA's own pages only) copy and updates.
    func userContentController(_ u: WKUserContentController, didReceive m: WKScriptMessage) {
        guard let body = m.body as? [String: Any] else { return }
        if body["retry"] != nil { connect(); return }
        guard m.frameInfo.isMainFrame, m.frameInfo.securityOrigin.host == "127.0.0.1",
              m.frameInfo.securityOrigin.port == port else { return }
        if let text = body["copy"] as? String {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(text, forType: .string)
        }
        if let force = body["checkUpdates"] { updates.check(force: (force as? Bool) ?? false) }
        if body["signin"] != nil { updates.signin() }
        if body["getUpdate"] != nil { updates.download() }
        if let v = body["popout"] as? String, ["words", "advice", "brief", "tasks"].contains(v) { popOut(v) }
        if let n = body["notify"] as? [String: Any] { notify(n) }
        if body["notifyPermission"] != nil {
            UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in self.notifyState() }
        }
        if body["notifyStatus"] != nil { notifyState() }
        if let cur = body["chooseArchive"] { chooseArchive(current: cur as? String ?? "") }
        if body["openUpdatePage"] != nil { NSWorkspace.shared.open(chaosPage) }
        if body["showDownload"] != nil, let file = body["showDownload"] as? String {
            let url = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
                .appendingPathComponent((file as NSString).lastPathComponent)
            if FileManager.default.fileExists(atPath: url.path) { NSWorkspace.shared.activateFileViewerSelecting([url]) }
        }
    }

    // Mac notifications for the page (a web view has no browser notifications of its own).
    var notifyCats = Set<UNNotificationCategory>()   // notification button sets registered so far
    func notify(_ n: [String: Any]) {
        let c = UNMutableNotificationContent()
        c.title = String((n["title"] as? String ?? "PIKA").prefix(200))
        c.body = String((n["body"] as? String ?? "").prefix(600))
        c.sound = .default
        let tag = String((n["tag"] as? String ?? "").prefix(80))
        var info: [String: Any] = ["tag": tag]
        // Buttons (up to 2): {"id","title"}. "join" opens the meeting link right away; any other button
        // opens PIKA and tells the page which one was pressed.
        let acts = (n["actions"] as? [[String: Any]] ?? []).prefix(2).compactMap { a -> (String, String)? in
            guard let i = a["id"] as? String, let t = a["title"] as? String, !i.isEmpty, !t.isEmpty else { return nil }
            return (String(i.prefix(20)), String(t.prefix(30)))
        }
        if let u = n["url"] as? String, u.hasPrefix("https://"), u.count < 2000 { info["url"] = u }
        if !acts.isEmpty {
            let cat = "pika." + acts.map { $0.0 }.joined(separator: ".")
            if !notifyCats.contains(where: { $0.identifier == cat }) {
                let buttons = acts.map { a in
                    UNNotificationAction(identifier: a.0, title: a.1, options: a.0 == "join" ? [] : [.foreground])
                }
                notifyCats.insert(UNNotificationCategory(identifier: cat, actions: buttons, intentIdentifiers: [], options: []))
                UNUserNotificationCenter.current().setNotificationCategories(notifyCats)
            }
            c.categoryIdentifier = cat
        }
        c.userInfo = info
        let id = tag.isEmpty ? UUID().uuidString : tag
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: id, content: c, trigger: nil))
    }
    func notifyState() {
        UNUserNotificationCenter.current().getNotificationSettings { s in
            let st: String
            switch s.authorizationStatus {
            case .authorized, .provisional: st = "granted"
            case .denied: st = "denied"
            default: st = "default"
            }
            DispatchQueue.main.async { self.toPage(["state": st], "pikaNotifyPerm") }
        }
    }
    func userNotificationCenter(_ c: UNUserNotificationCenter, willPresent n: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) {
        done([.banner, .sound])                     // the page only sends one when you aren't looking at PIKA
    }
    func userNotificationCenter(_ c: UNUserNotificationCenter, didReceive r: UNNotificationResponse,
                                withCompletionHandler done: @escaping () -> Void) {
        let info = r.notification.request.content.userInfo
        let tag = info["tag"] as? String ?? ""
        let action = r.actionIdentifier
        if action == UNNotificationDismissActionIdentifier { done(); return }
        if action == "join" {                         // Join: straight to the meeting, PIKA stays where it is
            if let s = info["url"] as? String, s.hasPrefix("https://"), let u = URL(string: s) {
                DispatchQueue.main.async { NSWorkspace.shared.open(u) }
            }
            done(); return
        }
        DispatchQueue.main.async {
            NSApp.activate(ignoringOtherApps: true)
            self.window.makeKeyAndOrderFront(nil)
            var msg: [String: Any] = ["tag": tag]
            if action != UNNotificationDefaultActionIdentifier { msg["action"] = action }
            self.toPage(msg, "pikaNotifyClick")
        }
        done()
    }

    func toPage(_ r: [String: Any], _ fn: String = "pikaUpdate") {
        guard isPIKA(web.url), let d = try? JSONSerialization.data(withJSONObject: r),
              let json = String(data: d, encoding: .utf8) else { return }
        web.evaluateJavaScript("window.\(fn) && window.\(fn)(\(json))", completionHandler: nil)
    }

    // "Save transcripts to…": the person picks a folder; the page tells the server.
    func chooseArchive(current: String) {
        let p = NSOpenPanel()
        p.canChooseDirectories = true
        p.canChooseFiles = false
        p.canCreateDirectories = true
        p.allowsMultipleSelection = false
        p.prompt = "Save here"
        p.message = "Choose a folder for your PIKA transcripts. PIKA keeps one file per session there, updated as you talk."
        p.directoryURL = current.isEmpty ? FileManager.default.homeDirectoryForCurrentUser
                                         : URL(fileURLWithPath: current)
        p.beginSheetModal(for: window) { r in
            guard r == .OK, let url = p.url else { return }
            self.toPage(["dir": url.path], "pikaArchivePicked")
        }
    }

    // Links that ask for a new window open in the browser; alerts and confirms as sheets.
    func webView(_ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction,
                 windowFeatures f: WKWindowFeatures) -> WKWebView? {
        if let url = a.request.url {
            if isPIKA(url) { w.load(a.request) } else { NSWorkspace.shared.open(url) }
        }
        return nil
    }
    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage msg: String,
                 initiatedByFrame f: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert(); a.messageText = msg; a.addButton(withTitle: "OK")
        a.beginSheetModal(for: window) { _ in completionHandler() }
    }
    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage msg: String,
                 initiatedByFrame f: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert(); a.messageText = msg; a.addButton(withTitle: "OK"); a.addButton(withTitle: "Cancel")
        a.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }

    // Closing the main window quits PIKA unless a pop-out is still open.
    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { pops.isEmpty }
    func applicationShouldHandleReopen(_ s: NSApplication, hasVisibleWindows v: Bool) -> Bool {
        if !window.isVisible { window.makeKeyAndOrderFront(nil) }
        return true
    }
    func applicationWillTerminate(_ n: Notification) { if ownServer?.isRunning == true { ownServer?.interrupt() } }

    @objc func reloadPage() { if serverUp() { load() } else { connect() } }
    @objc func zoomIn() { web.pageZoom = min(web.pageZoom + 0.1, 2.0) }
    @objc func zoomOut() { web.pageZoom = max(web.pageZoom - 0.1, 0.6) }
    @objc func zoomReset() { web.pageZoom = 1.0 }
    @objc func openTasks() { popOut("tasks") }

    func buildMenu() {
        let main = NSMenu()
        func sub(_ title: String, _ items: [NSMenuItem]) {
            let host = NSMenuItem(); let m = NSMenu(title: title)
            items.forEach { m.addItem($0) }; host.submenu = m; main.addItem(host)
        }
        func item(_ t: String, _ s: Selector?, _ k: String, _ mods: NSEvent.ModifierFlags = .command,
                  target: AnyObject? = nil) -> NSMenuItem {
            let i = NSMenuItem(title: t, action: s, keyEquivalent: k)
            i.keyEquivalentModifierMask = mods; i.target = target; return i
        }
        sub("PIKA", [item("About PIKA", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), ""),
                     .separator(),
                     item("Hide PIKA", #selector(NSApplication.hide(_:)), "h"),
                     item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
                     item("Show All", #selector(NSApplication.unhideAllApplications(_:)), ""),
                     .separator(),
                     item("Quit PIKA", #selector(NSApplication.terminate(_:)), "q")])
        sub("Edit", [item("Undo", Selector(("undo:")), "z"),
                     item("Redo", Selector(("redo:")), "z", [.command, .shift]),
                     .separator(),
                     item("Cut", #selector(NSText.cut(_:)), "x"),
                     item("Copy", #selector(NSText.copy(_:)), "c"),
                     item("Paste", #selector(NSText.paste(_:)), "v"),
                     item("Select All", #selector(NSText.selectAll(_:)), "a")])
        sub("View", [item("Reload", #selector(reloadPage), "r", target: self),
                     .separator(),
                     item("Actual Size", #selector(zoomReset), "0", target: self),
                     item("Zoom In", #selector(zoomIn), "+", target: self),
                     item("Zoom Out", #selector(zoomOut), "-", target: self)])
        sub("Window", [item("Tasks", #selector(openTasks), "t", [.command, .shift], target: self),
                       .separator(),
                       item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
                       item("Zoom", #selector(NSWindow.performZoom(_:)), ""),
                       item("Close", #selector(NSWindow.performClose(_:)), "w")])
        NSApp.mainMenu = main
    }
}

let app = NSApplication.shared
let delegate = PIKAApp()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
