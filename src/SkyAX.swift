import AppKit
import ApplicationServices
import Security

typealias Record = [String: Any]
func finish(_ data: Record) -> Never {
  FileHandle.standardOutput.write(
    try! JSONSerialization.data(withJSONObject: data, options: [.sortedKeys]))
  exit(0)
}
func fail(_ code: String) -> Never { finish(["error": code]) }
let command = CommandLine.arguments.dropFirst().first ?? "status"
let input =
  (try? JSONSerialization.jsonObject(with: FileHandle.standardInput.readDataToEndOfFile()))
  as? Record ?? [:]
let bundleID = "com.openai.sky.dive"
let location = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(
  ".codex/skydive/Skydive.app")
let spec =
  #"anchor apple generic and identifier "com.openai.sky.dive" and certificate leaf[subject.OU] = "2DC432GLL2""#
var constraint: SecRequirement?
guard SecRequirementCreateWithString(spec as CFString, [], &constraint) == errSecSuccess,
  let requirement = constraint
else { fail("certificate_check_unavailable") }
func installedApp() -> Bool {
  var code: SecStaticCode?
  return Bundle(url: location)?.bundleIdentifier == bundleID
    && SecStaticCodeCreateWithPath(location as CFURL, [], &code) == errSecSuccess
    && code.map { SecStaticCodeCheckValidity($0, [], requirement) == errSecSuccess } == true
}
let installed = installedApp()
let trusted = AXIsProcessTrusted()
func foreground() -> pid_t {
  RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.015))
  return NSWorkspace.shared.frontmostApplication?.processIdentifier ?? -1
}
func bringForward(_ a: NSRunningApplication) {
  if foreground() == a.processIdentifier { return }
  _ = AXUIElementSetAttributeValue(appRoot(a), "AXFrontmost" as CFString, kCFBooleanTrue)
  for _ in 0..<12 {
    if foreground() == a.processIdentifier { return }
    usleep(50000)
  }
}
func get(_ e: AXUIElement, _ key: String) -> CFTypeRef? {
  var value: CFTypeRef?
  guard AXUIElementCopyAttributeValue(e, key as CFString, &value) == .success else { return nil }
  return value
}
func string(_ e: AXUIElement, _ key: String) -> String { get(e, key) as? String ?? "" }
func appRoot(_ app: NSRunningApplication) -> AXUIElement {
  let element = AXUIElementCreateApplication(app.processIdentifier)
  AXUIElementSetMessagingTimeout(element, 0.45)
  return element
}
func walk(_ root: AXUIElement, limit: Int = 90, _ matches: (AXUIElement) -> Bool) -> AXUIElement? {
  var queue = [root]
  var i = 0
  while i < queue.count && i < limit {
    let e = queue[i]
    i += 1
    if matches(e) { return e }
    if queue.count < limit, let nodes = get(e, "AXChildren") as? [AXUIElement] {
      queue.append(contentsOf: nodes.prefix(limit - queue.count))
    }
  }
  return nil
}
func verifyApp(_ app: NSRunningApplication) {
  guard app.bundleIdentifier == bundleID,
    app.bundleURL?.standardizedFileURL == location.standardizedFileURL
  else { fail("unexpected_skydive_app") }
  var code: SecCode?
  guard
    SecCodeCopyGuestWithAttributes(
      nil, [kSecGuestAttributePid: app.processIdentifier] as CFDictionary, [], &code)
      == errSecSuccess,
    let code, SecCodeCheckValidity(code, [], requirement) == errSecSuccess
  else { fail("unverified_skydive_signature") }
}
func current() -> NSRunningApplication? {
  let apps = NSRunningApplication.runningApplications(withBundleIdentifier: bundleID)
  if apps.count > 1 { fail("ambiguous_skydive_instances") }
  if let a = apps.first { verifyApp(a) }
  return apps.first
}
func launcher(_ root: AXUIElement) -> AXUIElement? {
  guard let windows = get(root, "AXWindows") as? [AXUIElement] else { fail("window_query_failed") }
  return windows.first { string($0, "AXTitle") == "Skydive Launcher" }
}
func isEditor(_ e: AXUIElement) -> Bool {
  string(e, "AXRole") == "AXTextArea"
    && (string(e, "AXDescription") == "Instructions"
      || string(e, "AXPlaceholderValue") == "Control computer")
}
func editor(_ root: AXUIElement, _ w: AXUIElement) -> AXUIElement? {
  if let f = get(root, "AXFocusedUIElement") {
    let e = f as! AXUIElement
    if isEditor(e), let win = get(e, "AXWindow"), CFEqual(win, w) { return e }
  }
  return walk(w, isEditor)
}
func stopButton(_ w: AXUIElement) -> AXUIElement? {
  walk(w) {
    string($0, "AXRole") == "AXButton"
      && [string($0, "AXDescription"), string($0, "AXTitle")].contains("Stop Skydive")
  }
}
func working(_ w: AXUIElement) -> Bool {
  walk(w) { [string($0, "AXDescription"), string($0, "AXTitle")].contains("Working") } != nil
}
func voice(_ w: AXUIElement) -> Bool {
  walk(w) { e in
    let names = [string(e, "AXDescription"), string(e, "AXTitle")]
    return names.contains {
      ["Listening", "Mute", "Mute microphone", "Stop listening", "Disconnect voice"].contains($0)
    }
  } != nil
}
func state(_ a: NSRunningApplication) -> Record {
  var r: Record = [
    "pid": a.processIdentifier, "open": false, "working": false, "active": a.isActive,
    "draft": false, "voice": false,
  ]
  let root = appRoot(a)
  guard let w = launcher(root) else { return r }
  let text = editor(root, w).flatMap { get($0, "AXValue") as? String }
  r["open"] = true
  r["working"] = working(w)
  r["voice"] = voice(w)
  r["draft"] = !(text?.isEmpty ?? true)
  r["editor"] = text != nil
  r["stop_button"] = stopButton(w) != nil
  return r
}
if command == "status" {
  var response: Record = [
    "trusted": trusted, "installed": installed, "running": false, "open": false, "working": false,
  ]
  if let a = current() {
    response["running"] = true
    if trusted { response.merge(state(a)) { _, value in value } }
  }
  finish(response)
}
guard trusted else { fail("accessibility_required") }
if command == "target" {
  guard let bundle = input["app"] as? String, !bundle.isEmpty, bundle != bundleID else {
    fail("invalid_target")
  }
  let apps = NSRunningApplication.runningApplications(withBundleIdentifier: bundle).filter {
    $0.activationPolicy == .regular
  }
  guard apps.count == 1, let a = apps.first else { fail("open_one_target_app_first") }
  if let id = input["pid"] as? Int32, id != a.processIdentifier { fail("target_changed") }
  if input["activate"] as? Bool == true && !a.isActive {
    bringForward(a)
    guard foreground() == a.processIdentifier else { fail("target_not_foreground") }
  }
  let root = appRoot(a)
  guard let window = get(root, "AXFocusedWindow") ?? get(root, "AXMainWindow") else {
    fail("no_target_window")
  }
  var result: Record = ["pid": a.processIdentifier, "name": a.localizedName ?? bundle]
  if let expected = input["expected"] as? String, !expected.isEmpty {
    let visible = walk(window as! AXUIElement, limit: 750) { e in
      guard !["AXSecureTextField", "AXPasswordField"].contains(string(e, "AXSubrole")),
        ["AXStaticText", "AXButton", "AXTextField", "AXTextArea", "AXWindow", "AXHeading"].contains(
          string(e, "AXRole"))
      else { return false }
      return ["AXTitle", "AXValue"].contains { string(e, $0).contains(expected) }
    }
    result["match"] = visible != nil
  }
  finish(result)
}
if command == "hide" {
  guard let a = current(), a.processIdentifier == input["pid"] as? Int32 else {
    fail("session_changed")
  }
  let s = state(a)
  guard s["working"] as? Bool == false, s["draft"] as? Bool == false, s["voice"] as? Bool == false,
    s["editor"] as? Bool == true, let menu = get(appRoot(a), "AXMenuBar")
  else { fail("not_idle") }
  let bar = menu as! AXUIElement
  guard
    let session = (get(bar, "AXChildren") as? [AXUIElement])?.first(where: {
      string($0, "AXTitle") == "Session"
    }),
    let hide = walk(
      session, { string($0, "AXTitle") == "Hide Composer" && string($0, "AXRole") == "AXMenuItem" })
  else { fail("no_hide_item") }
  finish(["hide_sent": AXUIElementPerformAction(hide, "AXPress" as CFString) == .success])
}
if command == "stop" {
  guard let a = current(), a.processIdentifier == input["pid"] as? Int32,
    let w = launcher(appRoot(a))
  else { fail("session_changed") }
  guard working(w), let button = stopButton(w) else { fail("no_active_task") }
  guard AXUIElementPerformAction(button, "AXPress" as CFString) == .success else {
    fail("stop_failed")
  }
  finish(["stop_pressed": true])
}
guard command == "submit", let text = input["text"] as? String, !text.isEmpty,
  text.utf8.count < 8192,
  let target = input["pid"] as? Int32
else { fail("invalid_request") }
guard installed else { fail("setup_skydive_in_chatgpt_first") }
// Use the lease held by the parent, including when an older MCP process is still alive.
let runtime = URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath()
  .deletingLastPathComponent()
let lease = runtime.appendingPathComponent("desktop.lock")
func leaseID() -> String? { try? String(contentsOf: lease, encoding: .utf8) }
guard let job = leaseID(), job.range(of: "^[0-9a-f]{24}$", options: .regularExpression) != nil
else { fail("missing_job") }
let cancelPath = runtime.appendingPathComponent("cancel-" + job)
if let supplied = input["cancel_path"] as? String,
  URL(fileURLWithPath: supplied).standardizedFileURL != cancelPath.standardizedFileURL
{
  fail("session_changed")
}
func cancelled() -> Bool {
  leaseID() != job || FileManager.default.fileExists(atPath: cancelPath.path)
}
if cancelled() { fail("cancelled_before_submit") }
if let a = current() {
  let s = state(a)
  if s["working"] as? Bool == true || s["voice"] as? Bool == true { fail("skydive_busy") }
  if s["draft"] as? Bool == true { fail("existing_draft") }
}
if input["fixture"] as? Bool == true, let a = NSRunningApplication(processIdentifier: target),
  a.executableURL?.lastPathComponent == "SkydiveFixture"
{
  bringForward(a)
}
guard foreground() == target else { fail("target_not_foreground") }
// Ask Launch Services to reopen the installed app, equivalent to selecting its Dock icon.
let open = Process()
open.executableURL = URL(fileURLWithPath: "/usr/bin/open")
open.arguments = [location.path]
do {
  try open.run()
  open.waitUntilExit()
} catch { fail("open_failed") }
guard open.terminationStatus == 0 else { fail("open_failed") }
for _ in 0..<45 {
  if cancelled() { fail("cancelled_before_submit") }
  usleep(100000)
  RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.01))
  guard let a = current(), foreground() == a.processIdentifier, let w = launcher(appRoot(a)) else {
    continue
  }
  let root = appRoot(a)
  if working(w) || voice(w) { fail("skydive_busy") }
  guard let field = editor(root, w) else { continue }
  guard let value = get(field, "AXValue") as? String, value.isEmpty else { fail("existing_draft") }
  if get(field, "AXFocused") as? Bool != true {
    _ = AXUIElementSetAttributeValue(field, "AXFocused" as CFString, kCFBooleanTrue)
    usleep(80000)
  }
  func isFocused() -> Bool {
    guard let focused = get(root, "AXFocusedUIElement") else { return false }
    return CFEqual(field, focused) && foreground() == a.processIdentifier && !a.isTerminated
      && !working(w) && !voice(w)
  }
  guard isFocused(), get(field, "AXValue") as? String == "" else { fail("unsafe_focus") }
  if cancelled() { fail("cancelled_before_submit") }
  guard AXUIElementSetAttributeValue(field, "AXValue" as CFString, text as CFString) == .success
  else { fail("cannot_set_prompt") }
  usleep(150000)
  guard isFocused(), get(field, "AXValue") as? String == text else {
    fail("draft_changed_not_submitted")
  }
  if cancelled() {
    _ = AXUIElementSetAttributeValue(field, "AXValue" as CFString, "" as CFString)
    fail("cancelled_before_submit")
  }
  // Only Return goes to this PID. No pasteboard, global keystroke, or mouse movement.
  for down in [true, false] {
    guard let event = CGEvent(keyboardEventSource: nil, virtualKey: 36, keyDown: down) else {
      fail("return_unavailable")
    }
    event.flags = []
    event.postToPid(a.processIdentifier)
    usleep(30000)
  }
  finish(["submitted": true, "pid": a.processIdentifier])
}
fail("skydive_editor_unavailable")
