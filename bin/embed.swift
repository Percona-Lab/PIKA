// PIKA's text embeddings, on this Mac: Apple's built-in contextual language model
// (NaturalLanguage, no download, nothing leaves the Mac).
// stdin:  one JSON object per line, {"id": "...", "text": "..."}
// stdout: one JSON object per line, {"id": "...", "v": "<base64 little-endian float32, L2-normalised>"}
import Foundation
import NaturalLanguage

guard let model = NLContextualEmbedding(language: .english) else {
    FileHandle.standardError.write("no English embedding model on this Mac\n".data(using: .utf8)!); exit(2)
}
if !model.hasAvailableAssets {
    FileHandle.standardError.write("the embedding model is not on this Mac yet\n".data(using: .utf8)!); exit(3)
}
do { try model.load() } catch {
    FileHandle.standardError.write("could not load the embedding model: \(error)\n".data(using: .utf8)!); exit(4)
}
let dim = model.dimension

func embed(_ text: String) -> [Float] {
    var sum = [Double](repeating: 0, count: dim)
    var n = 0.0
    let s = String(text.prefix(2000))
    if let r = try? model.embeddingResult(for: s, language: .english) {
        r.enumerateTokenVectors(in: s.startIndex..<s.endIndex) { v, _ in
            for i in 0..<min(v.count, dim) { sum[i] += v[i] }
            n += 1
            return true
        }
    }
    var out = sum.map { Float($0 / max(n, 1)) }
    let norm = sqrt(out.reduce(0) { $0 + $1 * $1 })
    if norm > 0 { out = out.map { $0 / norm } }
    return out
}

setvbuf(stdout, nil, _IOLBF, 0)
while let line = readLine() {
    guard let data = line.data(using: .utf8),
          let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
    let id = obj["id"].map { "\($0)" } ?? ""
    let text = (obj["text"] as? String) ?? ""
    var v = embed(text)
    let b64 = Data(bytes: &v, count: v.count * MemoryLayout<Float>.size).base64EncodedString()
    let out = try! JSONSerialization.data(withJSONObject: ["id": id, "v": b64])
    print(String(data: out, encoding: .utf8)!)
}
