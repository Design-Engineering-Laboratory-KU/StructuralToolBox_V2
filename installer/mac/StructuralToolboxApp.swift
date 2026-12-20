// Structural Toolbox for macOS: shows the GUI in its own window.
//
// The GUI is a local web page served by `stb gui`. Opening it in Chrome puts
// Chrome's icon in the Dock, so this small app starts the server itself and
// shows the page in a WebKit view. Closing the window stops the server.

import Cocoa
import WebKit

let guiHost = "127.0.0.1"
let guiPort: UInt16 = 8765
let guiURL = URL(string: "http://\(guiHost):\(guiPort)/")!

func installFolder() -> URL {
    if let override = ProcessInfo.processInfo.environment["STB_INSTALL_DIR"], !override.isEmpty {
        return URL(fileURLWithPath: override)
    }
    return FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/StructuralToolbox")
}

func portIsOpen() -> Bool {
    let fd = socket(AF_INET, SOCK_STREAM, 0)
    if fd < 0 { return false }
    defer { close(fd) }
    var addr = sockaddr_in()
    addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
    addr.sin_family = sa_family_t(AF_INET)
    addr.sin_port = guiPort.bigEndian
    addr.sin_addr.s_addr = inet_addr(guiHost)
    return withUnsafePointer(to: &addr) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
            connect(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) == 0
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate,
    WKUIDelegate, WKNavigationDelegate, WKDownloadDelegate, WKScriptMessageHandler {

    var server: Process?
    var stopping = false
    var mainWindow: NSWindow?
    var windows: [NSWindow] = []
    var logURL: URL?

    // MARK: start

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        if portIsOpen() {
            // A server is already running (for example the debug launcher): just show it.
            openMainWindow()
            return
        }
        guard startServer() else { return }
        waitForServer(attempt: 0)
    }

    func startServer() -> Bool {
        let root = installFolder()
        let stb = root.appendingPathComponent(".venv/bin/stb")
        guard FileManager.default.isExecutableFile(atPath: stb.path) else {
            fail("初回セットアップがまだです。ターミナルで次を実行してください:\nbash \"\(root.path)/Install_once.command\"")
            return false
        }
        let logs = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Logs/StructuralToolbox")
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        let log = logs.appendingPathComponent("stb_gui.log")
        if let size = (try? FileManager.default.attributesOfItem(atPath: log.path))?[.size] as? Int,
           size > 5 * 1024 * 1024 {
            let old = logs.appendingPathComponent("stb_gui.log.1")
            try? FileManager.default.removeItem(at: old)
            try? FileManager.default.moveItem(at: log, to: old)
        }
        if !FileManager.default.fileExists(atPath: log.path) {
            FileManager.default.createFile(atPath: log.path, contents: nil)
        }
        logURL = log

        // Another Python on this Mac must not leak into the bundled one.
        var env = ProcessInfo.processInfo.environment
        for name in ["PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE", "VIRTUAL_ENV"] {
            env.removeValue(forKey: name)
        }
        env["PYTHONNOUSERSITE"] = "1"
        env["PYTHONUNBUFFERED"] = "1"

        let process = Process()
        process.executableURL = stb
        // This app owns the server: no browser, and it stops when the app quits.
        process.arguments = ["gui", "--no-browser", "--no-exit-with-browser"]
        process.currentDirectoryURL = root
        process.environment = env
        process.standardInput = FileHandle.nullDevice
        if let handle = try? FileHandle(forWritingTo: log) {
            handle.seekToEndOfFile()
            let formatter = DateFormatter()
            formatter.locale = Locale(identifier: "en_US_POSIX")
            formatter.dateFormat = "yyyy-MM-dd HH:mm:ss"
            let stamp = formatter.string(from: Date())
            handle.write("\n===== \(stamp) Structural Toolbox GUI =====\n".data(using: .utf8)!)
            process.standardOutput = handle
            process.standardError = handle
        }
        process.terminationHandler = { [weak self] finished in
            DispatchQueue.main.async { self?.serverStopped(code: finished.terminationStatus) }
        }
        do {
            try process.run()
        } catch {
            fail("Structural Toolbox を起動できませんでした。\n\(error.localizedDescription)")
            return false
        }
        server = process
        return true
    }

    func waitForServer(attempt: Int) {
        if stopping { return }
        if portIsOpen() {
            openMainWindow()
            return
        }
        if attempt > 240 {  // 60 seconds
            fail("Structural Toolbox のサーバーが起動しませんでした。\nログ: \(logURL?.path ?? "")")
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { self.waitForServer(attempt: attempt + 1) }
    }

    func serverStopped(code: Int32) {
        server = nil
        if stopping { return }
        fail("Structural Toolbox のサーバーが止まりました（終了コード \(code)）。\nログ: \(logURL?.path ?? "")")
    }

    func fail(_ message: String) {
        stopping = true
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "Structural Toolbox"
        alert.informativeText = message
        alert.runModal()
        NSApp.terminate(nil)
    }

    // MARK: windows

    func makeConfiguration() -> WKWebViewConfiguration {
        let configuration = WKWebViewConfiguration()
        // WebKit has no window.print(); hand it to the app.
        let script = "window.print = function () { window.webkit.messageHandlers.stbPrint.postMessage(null); };"
        configuration.userContentController.addUserScript(
            WKUserScript(source: script, injectionTime: .atDocumentStart, forMainFrameOnly: false))
        configuration.userContentController.add(self, name: "stbPrint")
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = true
        return configuration
    }

    @discardableResult
    func makeWindow(configuration: WKWebViewConfiguration, main: Bool) -> WKWebView {
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let frame = main ? screen : screen.insetBy(dx: screen.width * 0.12, dy: screen.height * 0.08)
        let window = NSWindow(
            contentRect: frame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        window.title = "Structural Toolbox"
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.minSize = NSSize(width: 640, height: 480)
        if main { window.setFrameAutosaveName("StructuralToolboxMain") }

        let view = WKWebView(frame: window.contentLayoutRect, configuration: configuration)
        view.autoresizingMask = [.width, .height]
        view.uiDelegate = self
        view.navigationDelegate = self
        view.allowsBackForwardNavigationGestures = false
        window.contentView = view
        window.setFrame(frame, display: true)
        window.makeKeyAndOrderFront(nil)
        windows.append(window)
        if main { mainWindow = window }
        return view
    }

    func openMainWindow() {
        let view = makeWindow(configuration: makeConfiguration(), main: true)
        view.load(URLRequest(url: guiURL))
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowWillClose(_ notification: Notification) {
        guard let window = notification.object as? NSWindow else { return }
        windows.removeAll { $0 === window }
        if window === mainWindow {
            mainWindow = nil
            NSApp.terminate(nil)
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        mainWindow?.makeKeyAndOrderFront(nil)
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopping = true
        stopServer()
    }

    func stopServer() {
        guard let process = server, process.isRunning else { return }
        process.terminate()
        let deadline = Date().addingTimeInterval(3)
        while process.isRunning && Date() < deadline { usleep(50_000) }
        if process.isRunning { kill(process.processIdentifier, SIGKILL) }
    }

    func window(for webView: WKWebView) -> NSWindow? { webView.window ?? mainWindow }

    // MARK: page dialogs, new windows, printing

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = "Structural Toolbox"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.runModal()
        completionHandler()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = "Structural Toolbox"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "キャンセル")
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = "Structural Toolbox"
        alert.informativeText = prompt
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 24))
        field.stringValue = defaultText ?? ""
        alert.accessoryView = field
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "キャンセル")
        alert.window.initialFirstResponder = field
        completionHandler(alert.runModal() == .alertFirstButtonReturn ? field.stringValue : nil)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        completionHandler(panel.runModal() == .OK ? panel.urls : nil)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        // window.open(): the page writes into, or navigates, the view returned here.
        return makeWindow(configuration: configuration, main: false)
    }

    func webViewDidClose(_ webView: WKWebView) {
        webView.window?.close()
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if let title = webView.title, !title.isEmpty { webView.window?.title = title }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "stbPrint", let view = message.webView, let window = view.window else { return }
        let info = NSPrintInfo.shared.copy() as! NSPrintInfo
        info.horizontalPagination = .fit
        info.isHorizontallyCentered = false
        info.isVerticallyCentered = false
        let operation = view.printOperation(with: info)
        operation.view?.frame = view.bounds
        operation.runModal(for: window, delegate: nil, didRun: nil, contextInfo: nil)
    }

    // MARK: links and downloads

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if navigationAction.shouldPerformDownload {
            decisionHandler(.download)
            return
        }
        if let url = navigationAction.request.url, let scheme = url.scheme?.lowercased(),
           scheme == "http" || scheme == "https", url.host != guiHost, url.host != "localhost",
           navigationAction.navigationType == .linkActivated {
            // Links to other sites belong in the user's browser.
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if let response = navigationResponse.response as? HTTPURLResponse,
           let disposition = response.value(forHTTPHeaderField: "Content-Disposition"),
           disposition.lowercased().hasPrefix("attachment") {
            decisionHandler(.download)
            return
        }
        decisionHandler(navigationResponse.canShowMIMEType ? .allow : .download)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        panel.canCreateDirectories = true
        guard panel.runModal() == .OK, let url = panel.url else {
            completionHandler(nil)
            return
        }
        // The save panel already asked about replacing; WebKit refuses to overwrite.
        try? FileManager.default.removeItem(at: url)
        completionHandler(url)
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        let alert = NSAlert()
        alert.messageText = "Structural Toolbox"
        alert.informativeText = "保存できませんでした。\n\(error.localizedDescription)"
        alert.runModal()
    }

    // MARK: tools

    @objc func openInstallFolder(_ sender: Any?) {
        NSWorkspace.shared.open(installFolder())
    }

    @objc func openLog(_ sender: Any?) {
        let log = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Logs/StructuralToolbox/stb_gui.log")
        if FileManager.default.fileExists(atPath: log.path) {
            NSWorkspace.shared.open(log)
        } else {
            NSWorkspace.shared.open(log.deletingLastPathComponent())
        }
    }

    /// Stop this app's server, hand over to a script of the install folder, and quit.
    func handOver(to scriptName: String) {
        let script = installFolder().appendingPathComponent(scriptName)
        guard FileManager.default.fileExists(atPath: script.path) else {
            let alert = NSAlert()
            alert.messageText = "Structural Toolbox"
            alert.informativeText = "見つかりません: \(script.path)"
            alert.runModal()
            return
        }
        stopping = true
        stopServer()
        NSWorkspace.shared.open(script)
        NSApp.terminate(nil)
    }

    @objc func reopenInDebugMode(_ sender: Any?) {
        // The debug script runs the server in Terminal on the same port.
        handOver(to: "Start Structural Toolbox (debug).command")
    }

    @objc func uninstall(_ sender: Any?) {
        // The script asks for confirmation itself.
        handOver(to: "Uninstall.command")
    }

    // MARK: menu

    func buildMenu() {
        let main = NSMenu()

        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Structural Toolbox を隠す", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(.separator())
        // The Applications folder holds only this app, so its tools are reached from here.
        appMenu.addItem(withTitle: "インストール先のフォルダを開く", action: #selector(openInstallFolder(_:)), keyEquivalent: "")
        appMenu.addItem(withTitle: "ログを表示", action: #selector(openLog(_:)), keyEquivalent: "")
        appMenu.addItem(withTitle: "debug モードで開き直す（ターミナル）", action: #selector(reopenInDebugMode(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "アンインストール…", action: #selector(uninstall(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Structural Toolbox を終了", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        main.addItem(appItem)

        // Without an Edit menu, copy and paste shortcuts do nothing in a web view.
        let editItem = NSMenuItem()
        let edit = NSMenu(title: "編集")
        edit.addItem(withTitle: "取り消す", action: Selector(("undo:")), keyEquivalent: "z")
        let redo = edit.addItem(withTitle: "やり直す", action: Selector(("redo:")), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(.separator())
        edit.addItem(withTitle: "カット", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "コピー", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "ペースト", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "すべてを選択", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        main.addItem(editItem)

        let windowItem = NSMenuItem()
        let window = NSMenu(title: "ウインドウ")
        window.addItem(withTitle: "しまう", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        window.addItem(withTitle: "閉じる", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowItem.submenu = window
        main.addItem(windowItem)
        NSApp.windowsMenu = window

        NSApp.mainMenu = main
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
