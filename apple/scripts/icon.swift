import AppKit
import Foundation

let output = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
let image = NSImage(size: NSSize(width: 1024, height: 1024))
image.lockFocus()
let ink = NSColor(red: 23/255, green: 21/255, blue: 59/255, alpha: 1)
let lime = NSColor(red: 204/255, green: 1, blue: 0, alpha: 1)
ink.setFill()
NSBezierPath(roundedRect: NSRect(x: 40, y: 40, width: 944, height: 944), xRadius: 210, yRadius: 210).fill()
lime.setFill()
let home = NSBezierPath()
home.move(to: NSPoint(x: 195, y: 510)); home.line(to: NSPoint(x: 512, y: 790)); home.line(to: NSPoint(x: 829, y: 510))
home.line(to: NSPoint(x: 750, y: 510)); home.line(to: NSPoint(x: 750, y: 260)); home.line(to: NSPoint(x: 570, y: 260))
home.line(to: NSPoint(x: 570, y: 460)); home.line(to: NSPoint(x: 440, y: 460)); home.line(to: NSPoint(x: 440, y: 260))
home.line(to: NSPoint(x: 274, y: 260)); home.line(to: NSPoint(x: 274, y: 510)); home.close(); home.fill()
NSColor(red: 0, green: 0.8, blue: 0.67, alpha: 1).setFill()
NSBezierPath(ovalIn: NSRect(x: 670, y: 155, width: 230, height: 230)).fill()
ink.setStroke()
let check = NSBezierPath(); check.lineWidth = 24; check.lineCapStyle = .round; check.lineJoinStyle = .round
check.move(to: NSPoint(x: 725, y: 270)); check.line(to: NSPoint(x: 770, y: 225)); check.line(to: NSPoint(x: 845, y: 310)); check.stroke()
image.unlockFocus()
func png(size: Int, name: String, opaque: Bool = false) throws {
    let alpha: CGImageAlphaInfo = opaque ? .noneSkipLast : .premultipliedLast
    let drawing = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: size * 4,
                            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: alpha.rawValue)!
    let context = NSGraphicsContext(cgContext: drawing, flipped: false)
    NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = context
    if opaque { ink.setFill(); NSBezierPath(rect: NSRect(x: 0, y: 0, width: size, height: size)).fill() }
    image.draw(in: NSRect(x: 0, y: 0, width: size, height: size)); NSGraphicsContext.restoreGraphicsState()
    let rep = NSBitmapImageRep(cgImage: drawing.makeImage()!)
    try rep.representation(using: .png, properties: [:])!.write(to: output.appendingPathComponent(name))
}
for base in [16, 32, 128, 256, 512] {
    try png(size: base, name: "icon_\(base)x\(base).png")
    try png(size: base * 2, name: "icon_\(base)x\(base)@2x.png")
}

for size in [20, 29, 40, 58, 60, 76, 80, 87, 120, 152, 167, 180, 1024] { try png(size: size, name: "ios_\(size).png", opaque: true) }
