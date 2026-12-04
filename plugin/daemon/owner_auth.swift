// peerlink's owner check on macOS: Touch ID, with the account password as fallback.
// Built by the daemon with swiftc from this source, never shipped as a binary.
// Usage: owner-auth "<reason shown in the prompt>"
// Exit: 0 yes, 1 no, 2 nobody answered in time, 3 this Mac can't ask (no Touch ID and no password policy).
import Foundation
import LocalAuthentication

let reason = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "peerlink asks for the owner"
let context = LAContext()
var error: NSError?
guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) else { exit(3) }

let done = DispatchSemaphore(value: 0)
var approved = false
context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason) { ok, _ in
    approved = ok
    done.signal()
}
if done.wait(timeout: .now() + 120) == .timedOut {
    context.invalidate()
    exit(2)
}
exit(approved ? 0 : 1)
