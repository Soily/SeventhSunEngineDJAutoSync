import Foundation
import Vision

let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false
request.recognitionLanguages = ["en-US"]
request.minimumTextHeight = 0.005
let url = URL(fileURLWithPath: CommandLine.arguments[1])
try VNImageRequestHandler(url: url, options: [:]).perform([request])
var rows = [[String: Any]]()
for item in request.results ?? [] {
    guard let candidate = item.topCandidates(1).first else { continue }
    rows.append(["text": candidate.string, "confidence": candidate.confidence,
                 "width": item.boundingBox.width, "height": item.boundingBox.height,
                 "x": item.boundingBox.midX, "y": 1 - item.boundingBox.midY])
}
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: rows))
