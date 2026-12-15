import AppKit
import Darwin

// A local test target, independent of the process driving the UI.
struct Observation: Encodable {
  let value: String
  let timestamp: String

  init?(_ input: String) {
    guard input.utf8.count <= 36,
      input.range(of: #"\ASKY-[A-Za-z0-9-]{1,32}\z"#, options: .regularExpression) != nil
    else { return nil }
    value = input
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    timestamp = formatter.string(from: Date())
  }
}

@MainActor
final class Fixture: NSObject, NSApplicationDelegate, NSTextFieldDelegate {
  private let directory: URL
  private let events: FileHandle
  private let field = NSTextField()
  private let status = NSTextField(labelWithString: "Waiting for input")
  private var windows: [NSWindow] = []
  private var lastInteraction = ProcessInfo.processInfo.systemUptime
  private let ink = NSColor(srgbRed: 0.10, green: 0.16, blue: 0.24, alpha: 1)
  private let blue = NSColor(srgbRed: 0.09, green: 0.31, blue: 0.78, alpha: 1)

  init?(directory: URL) {
    let fm = FileManager.default
    guard let attrs = try? fm.attributesOfItem(atPath: directory.path),
      attrs[.type] as? FileAttributeType == .typeDirectory,
      (attrs[.ownerAccountID] as? NSNumber)?.uint32Value == getuid(),
      let mode = (attrs[.posixPermissions] as? NSNumber)?.intValue, mode & 0o077 == 0,
      !fm.fileExists(atPath: directory.appendingPathComponent("result.json").path)
    else { return nil }
    let fd = Darwin.open(
      directory.appendingPathComponent("events.jsonl").path,
      O_WRONLY | O_APPEND | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
    guard fd >= 0 else { return nil }
    self.directory = directory
    self.events = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    super.init()
  }

  func applicationDidFinishLaunching(_ notification: Notification) {
    NSApp.appearance = NSAppearance(named: .aqua)
    let menu = NSMenu()
    let appMenu = NSMenu()
    appMenu.addItem(
      withTitle: "Quit", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    menu.addItem(withTitle: "", action: nil, keyEquivalent: "").submenu = appMenu
    let editMenu = NSMenu(title: "Edit")
    editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
    editMenu.addItem(
      withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
    menu.addItem(withTitle: "Edit", action: nil, keyEquivalent: "").submenu = editMenu
    NSApp.mainMenu = menu

    guard let mainScreen = NSScreen.main else {
      NSApp.terminate(nil)
      return
    }
    for screen in NSScreen.screens {
      let primary = screen == mainScreen
      let window = NSWindow(
        contentRect: .zero,
        styleMask: primary ? [.titled, .closable] : [.borderless],
        backing: .buffered, defer: false)
      window.isReleasedWhenClosed = false
      window.title = "Skydive Bridge · macOS test window"
      window.backgroundColor = NSColor(srgbRed: 0.94, green: 0.96, blue: 0.99, alpha: 1)
      window.setFrame(screen.visibleFrame, display: true)
      windows.append(window)
      if primary {
        NotificationCenter.default.addObserver(
          self, selector: #selector(quit),
          name: NSWindow.willCloseNotification, object: window)
        buildPanel(in: window.contentView!)
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(field)
      } else {
        window.orderFront(nil)
      }
    }
    NSApp.activate()
    Timer.scheduledTimer(
      timeInterval: 0.25, target: self, selector: #selector(checkExit),
      userInfo: nil, repeats: true)
  }

  private let verdict = NSTextField(labelWithString: "Waiting for a click")
  private let receipt = NSTextField(labelWithString: "Pending")
  private let resultLabel = NSTextField(labelWithString: "Pending")
  private let duration = NSTextField(labelWithString: "—")
  private var received: String?
  private var displayedResult = false

  private func buildPanel(in root: NSView) {
    let panel = NSView()
    root.addSubview(panel)
    panel.translatesAutoresizingMaskIntoConstraints = false
    NSLayoutConstraint.activate([
      panel.centerXAnchor.constraint(equalTo: root.centerXAnchor),
      panel.centerYAnchor.constraint(equalTo: root.centerYAnchor),
      panel.widthAnchor.constraint(equalToConstant: 956),
      panel.heightAnchor.constraint(equalToConstant: 454),
    ])
    let navy = NSColor(srgbRed: 0.055, green: 0.1, blue: 0.20, alpha: 1)
    let slate = NSColor(srgbRed: 0.32, green: 0.38, blue: 0.48, alpha: 1)
    let muted = NSColor(srgbRed: 0.70, green: 0.76, blue: 0.86, alpha: 1)
    func color(_ view: NSView, _ fill: NSColor, _ radius: CGFloat = 0) {
      view.wantsLayer = true
      view.layer?.backgroundColor = fill.cgColor
      view.layer?.cornerRadius = radius
    }
    func label(
      _ view: NSView, _ item: NSTextField, _ x: CGFloat, _ y: CGFloat, _ width: CGFloat,
      _ size: CGFloat, _ weight: NSFont.Weight, _ color: NSColor, mono: Bool = false
    ) {
      item.font =
        mono
        ? .monospacedSystemFont(ofSize: size, weight: weight)
        : .systemFont(ofSize: size, weight: weight)
      item.textColor = color
      item.frame = NSRect(x: x, y: y, width: width, height: size * 1.4)
      item.lineBreakMode = .byTruncatingTail
      view.addSubview(item)
    }
    let icon = NSImageView(frame: NSRect(x: 0, y: 383, width: 58, height: 58))
    icon.image = NSImage(
      systemSymbolName: "arrow.up.forward.app.fill", accessibilityDescription: nil)
    icon.symbolConfiguration = NSImage.SymbolConfiguration(pointSize: 42, weight: .medium)
    icon.contentTintColor = blue
    panel.addSubview(icon)
    label(panel, NSTextField(labelWithString: "Skydive Bridge"), 70, 384, 462, 37, .bold, ink)
    let route = NSTextField(labelWithString: "Codex   →   Skydive   →   macOS")
    route.alignment = .right
    label(panel, route, 505, 392, 449, 19, .medium, slate)
    let left = NSView(frame: NSRect(x: 0, y: 8, width: 453, height: 342))
    let right = NSView(frame: NSRect(x: 475, y: 8, width: 481, height: 342))
    color(left, .white, 20)
    color(right, navy, 20)
    panel.addSubview(left)
    panel.addSubview(right)
    label(
      left, NSTextField(labelWithString: "01   /   TEST WINDOW"), 32, 279, 375, 15, .semibold, blue,
      mono: true)
    label(
      left, NSTextField(labelWithString: "Enter the test code"), 32, 219, 388, 29, .semibold, ink)
    field.placeholderString = "Test code"
    field.setAccessibilityLabel("Test code")
    field.font = .monospacedSystemFont(ofSize: 24, weight: .medium)
    field.alignment = .center
    field.textColor = ink
    field.controlSize = .large
    field.usesSingleLineMode = true
    field.delegate = self
    field.frame = NSRect(x: 32, y: 161, width: 389, height: 44)
    left.addSubview(field)
    let button = NSButton(title: "Verify", target: self, action: #selector(verify))
    button.controlSize = .large
    button.bezelStyle = .rounded
    button.bezelColor = blue
    button.contentTintColor = .white
    button.font = .systemFont(ofSize: 19, weight: .semibold)
    button.attributedTitle = NSAttributedString(
      string: "Verify",
      attributes: [
        .foregroundColor: NSColor.white, .font: NSFont.systemFont(ofSize: 19, weight: .semibold),
      ])
    button.frame = NSRect(x: 25, y: 88, width: 403, height: 55)
    left.addSubview(button)
    status.alignment = .center
    label(left, status, 16, 34, 421, 17, .medium, slate, mono: true)
    label(
      right, NSTextField(labelWithString: "02   /   MCP RESULT"), 32, 279, 410, 15, .semibold,
      muted, mono: true)
    label(right, verdict, 32, 216, 426, 29, .semibold, .white)
    for (i, pair) in [
      ("Button receipt", receipt), ("verified", resultLabel), ("Elapsed", duration),
    ].enumerated() {
      let y = CGFloat(151 - 57 * i)
      let line = NSView(frame: NSRect(x: 32, y: y + 39, width: 417, height: 1))
      color(line, .white.withAlphaComponent(0.16))
      right.addSubview(line)
      label(right, NSTextField(labelWithString: pair.0), 32, y, 198, 17, .medium, muted, mono: true)
      pair.1.alignment = .right
      label(right, pair.1, 232, y, 215, 18, .semibold, .white, mono: true)
    }
  }

  // The fixture records the click. Only the test client knows the expected code.
  private func readResponse() {
    guard !displayedResult,
      let data = try? Data(contentsOf: directory.appendingPathComponent("response.json")),
      let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
      let verified = obj["verified"] as? Bool, let matched = obj["receipt"] as? Bool,
      let ms = obj["elapsed_ms"] as? Int
    else { return }
    displayedResult = true
    let pass = verified && matched && received != nil
    let tint = NSColor(srgbRed: 0.40, green: 0.93, blue: 0.73, alpha: 1)
    verdict.stringValue = pass ? "Verification passed" : "Check the result"
    verdict.textColor = pass ? tint : .systemOrange
    resultLabel.stringValue = verified ? "true" : "false"
    resultLabel.textColor = pass ? tint : .systemOrange
    duration.stringValue = String(format: "%.2f s", Double(ms) / 1000)
  }

  func controlTextDidChange(_ notification: Notification) {
    lastInteraction = ProcessInfo.processInfo.systemUptime
    status.stringValue = "Waiting for input"
    status.textColor = .secondaryLabelColor
    guard let sample = Observation(field.stringValue) else { return }
    do {
      var data = try JSONEncoder().encode(sample)
      data.append(10)
      try events.write(contentsOf: data)
    } catch {
      status.stringValue = "Could not record the input"
      status.textColor = .systemRed
    }
  }

  @objc private func verify() {
    lastInteraction = ProcessInfo.processInfo.systemUptime
    guard let sample = Observation(field.stringValue) else {
      status.stringValue = "Check the test code"
      status.textColor = .systemRed
      return
    }
    do {
      try JSONEncoder().encode(sample).write(
        to: directory.appendingPathComponent("result.json"),
        options: .atomic)
      received = sample.value
      receipt.stringValue = sample.value
      verdict.stringValue = "Click recorded"
      status.stringValue = "Received " + sample.value
      status.textColor = NSColor(srgbRed: 0.01, green: 0.44, blue: 0.31, alpha: 1)
    } catch {
      status.stringValue = "Could not record the result"
      status.textColor = .systemRed
    }
  }

  @objc private func quit() { NSApp.terminate(nil) }

  @objc private func checkExit() {
    readResponse()
    if ProcessInfo.processInfo.systemUptime - lastInteraction >= 120
      || FileManager.default.fileExists(atPath: directory.appendingPathComponent("quit").path)
    {
      quit()
    }
  }
}

MainActor.assumeIsolated {
  let app = NSApplication.shared
  guard CommandLine.arguments.count == 2,
    let fixture = Fixture(
      directory: URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true))
  else {
    fputs("Usage: SkydiveFixture <fresh private directory from mktemp -d>\n", stderr)
    exit(64)
  }
  app.setActivationPolicy(.regular)
  app.delegate = fixture
  withExtendedLifetime(fixture) { app.run() }
}
