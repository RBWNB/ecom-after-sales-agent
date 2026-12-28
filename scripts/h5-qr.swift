// 在本机生成二维码，避免把局域网入口交给第三方服务。
import CoreImage
import AppKit

let url = try Data(contentsOf: URL(fileURLWithPath: "url.txt"))
let code = CIFilter(name: "CIQRCodeGenerator", parameters: [
    "inputMessage": url, "inputCorrectionLevel": "M"
])!.outputImage!
let box = code.extent.insetBy(dx: -4, dy: -4)
let paper = CIImage(color: .white).cropped(to: box)
let image = code.composited(over: paper).transformed(by: CGAffineTransform(scaleX: 12, y: 12))
let result = CIContext(options: [.useSoftwareRenderer:true]).createCGImage(image, from:image.extent)!
let png = NSBitmapImageRep(cgImage: result).representation(using:.png,properties:[:])!
let scanner = CIDetector(ofType: CIDetectorTypeQRCode, context:nil, options:nil)!
let scanned = scanner.features(in: CIImage(data:png)!).first as? CIQRCodeFeature
precondition(scanned?.messageString == String(data:url,encoding:.utf8))
try png.write(to: URL(fileURLWithPath:"youying.png"), options:.atomic)
