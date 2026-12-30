// Offline fallback on Macs with the Xcode command line tools.
import CoreImage
import Foundation

let input = FileHandle.standardInput.readDataToEndOfFile()
guard let filter = CIFilter(name: "CIQRCodeGenerator"), input.count <= 1900 else { exit(1) }
filter.setValue(input, forKey: "inputMessage")
filter.setValue("M", forKey: "inputCorrectionLevel")
guard let qr = filter.outputImage else { exit(1) }
let paper = CIImage(color: .white).cropped(to: qr.extent.insetBy(dx: -5, dy: -5))
let image = qr.composited(over: paper).transformed(by: .init(scaleX: 10, y: 10))
let context = CIContext(options: [.useSoftwareRenderer: true])
guard let png = context.pngRepresentation(of: image, format: .RGBA8,
    colorSpace: CGColorSpaceCreateDeviceRGB()) else { exit(1) }
FileHandle.standardOutput.write(png)
