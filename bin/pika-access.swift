// pika-access: which macOS permissions PIKA has, as one JSON line.
//   {"microphone":"granted|denied|undetermined","screen":true,"accessibility":false}
// Run by PIKA's server, so macOS answers for PIKA (PIKA Background), not for this
// helper. Asks for nothing and changes nothing; the page uses it to walk people
// through setup.
import AVFoundation
import ApplicationServices
import CoreGraphics
import Foundation
import ScreenCaptureKit

/// Screen & System Audio Recording, asked the way capture asks (listing shareable
/// content; nothing is recorded). CGPreflightScreenCaptureAccess can answer for the
/// outer PIKA app rather than PIKA Background, which is what capture uses.
func screenAllowed() -> Bool {
    let done = DispatchSemaphore(value: 0)
    var ok = false
    SCShareableContent.getExcludingDesktopWindows(false, onScreenWindowsOnly: true) { content, error in
        ok = (error == nil && content != nil)
        done.signal()
    }
    return done.wait(timeout: .now() + 5) == .success ? ok : CGPreflightScreenCaptureAccess()
}

let mic: String
switch AVCaptureDevice.authorizationStatus(for: .audio) {
case .authorized: mic = "granted"
case .denied, .restricted: mic = "denied"
default: mic = "undetermined"
}
let out: [String: Any] = ["microphone": mic, "screen": screenAllowed(),
                          "accessibility": AXIsProcessTrusted()]
if let d = try? JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]) {
    print(String(data: d, encoding: .utf8) ?? "{}")
}
