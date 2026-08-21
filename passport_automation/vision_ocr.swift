import Foundation
import Vision

struct OCRLine: Codable {
    let text: String
    let confidence: Double
    let x: Double
    let y: Double
    let width: Double
    let height: Double
}

enum OCRToolError: Error {
    case missingArgument
    case invalidImageURL
}

let imagePath = CommandLine.arguments.dropFirst().first

guard let imagePath else {
    throw OCRToolError.missingArgument
}

let imageURL = URL(fileURLWithPath: imagePath)
guard FileManager.default.fileExists(atPath: imageURL.path) else {
    throw OCRToolError.invalidImageURL
}

let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["ru-RU", "en-US"]
request.usesLanguageCorrection = true
request.minimumTextHeight = 0.008

let handler = VNImageRequestHandler(url: imageURL, options: [:])
try handler.perform([request])

let observations = (request.results ?? []).compactMap { observation -> OCRLine? in
    guard let candidate = observation.topCandidates(1).first else {
        return nil
    }

    let box = observation.boundingBox
    return OCRLine(
        text: candidate.string,
        confidence: Double(candidate.confidence),
        x: Double(box.origin.x),
        y: Double(box.origin.y),
        width: Double(box.size.width),
        height: Double(box.size.height)
    )
}

let sorted = observations.sorted { lhs, rhs in
    let rowDiff = abs(lhs.y - rhs.y)
    if rowDiff > 0.02 {
        return lhs.y > rhs.y
    }
    return lhs.x < rhs.x
}

let encoder = JSONEncoder()
encoder.outputFormatting = [.prettyPrinted, .withoutEscapingSlashes]
let data = try encoder.encode(sorted)

if let json = String(data: data, encoding: .utf8) {
    print(json)
}
