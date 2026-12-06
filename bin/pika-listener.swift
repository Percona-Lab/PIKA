// PIKA Listener: the small app that keeps PIKA's local server running.
// macOS asks for Microphone and Screen & System Audio Recording on behalf of
// this app (its Info.plist explains why), and the server and capture run as
// its children.
//   --serve   run the server (what the login agent does; restarted if it dies)
//   no args   opened from Finder or Launchpad: if PIKA is already running, just
//             open the page signed in; otherwise run the server and open it.
import Foundation

let home = FileManager.default.homeDirectoryForCurrentUser.path
let python = home + "/.pika/venv/bin/python"
let server = home + "/.pika/bin/server.py"
let serve = CommandLine.arguments.contains("--serve")

func start(_ args: [String]) -> Process {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: python)
    p.arguments = ["-I", server] + args
    do { try p.run() } catch {
        FileHandle.standardError.write("PIKA Listener: cannot start \(server): \(error)\n".data(using: .utf8)!)
        exit(1)
    }
    return p
}

func serverUp() -> Bool {
    let s = socket(AF_INET, SOCK_STREAM, 0)
    defer { close(s) }
    var a = sockaddr_in()
    a.sin_family = sa_family_t(AF_INET)
    a.sin_port = in_port_t(8765).bigEndian
    a.sin_addr.s_addr = inet_addr("127.0.0.1")
    return withUnsafePointer(to: &a) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
            connect(s, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) == 0
        }
    }
}

if !serve && serverUp() {
    let p = start(["--open"])
    p.waitUntilExit()
    exit(0)
}

let child = start(serve ? ["--no-open"] : [])
// Pass stop signals on as SIGINT: the server finishes the line being spoken,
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
