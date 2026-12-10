import AppKit
import UniformTypeIdentifiers

guard CommandLine.arguments.count == 2 else { exit(1) }

let application = NSApplication.shared
application.setActivationPolicy(.accessory)
application.activate(ignoringOtherApps: true)

let panel = NSOpenPanel()
panel.title = "选择原谱 PDF"
panel.prompt = "选择"
panel.allowedContentTypes = [.pdf]
panel.canChooseDirectories = false
panel.allowsMultipleSelection = false
panel.resolvesAliases = true

guard panel.runModal() == .OK, let original = panel.url else { exit(2) }
let access = original.startAccessingSecurityScopedResource()
defer {
    if access { original.stopAccessingSecurityScopedResource() }
}

let folder = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let copy = folder.appendingPathComponent(UUID().uuidString).appendingPathExtension("pdf")
do {
    try FileManager.default.copyItem(at: original, to: copy)
    let result = try JSONSerialization.data(withJSONObject: [
        "name": original.lastPathComponent,
        "copy": copy.path,
    ])
    FileHandle.standardOutput.write(result)
} catch {
    FileHandle.standardError.write(Data(error.localizedDescription.utf8))
    exit(1)
}
