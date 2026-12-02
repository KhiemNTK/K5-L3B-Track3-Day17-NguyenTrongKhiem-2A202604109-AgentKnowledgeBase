# Báo cáo Lab Day 17 — Agent Knowledge Base

> Sao chép tệp này thành `REPORT.md` ở gốc repo. Tối đa 4 trang. Mỗi nhận định nên dẫn về một con số hoặc một câu hỏi cụ thể (`q11`, `q14`…).

**Họ tên:** Nguyễn Trọng Khiêm · **MSSV:**2A202604109 · **Provider / model:** `LLM_PROVIDER=bedrock`, `MODEL_STRONG=global.anthropic.claude-sonnet-4-6`, `MODEL_FAST=global.anthropic.claude-haiku-4-5-20251001-v1:0`

## 0. Đọc repo (mục 0.1)

1. Sáu hệ thống dùng cùng 25 câu, model trả lời và quy tắc chấm. Các hệ thống truy hồi dùng chung `generate()`, còn `closed_book` dùng prompt riêng với câu hỏi và không có ngữ cảnh. `run_one()` tách số token của phần chấm khỏi số token của hệ thống. Mỗi worker giữ bộ đếm `Usage` riêng, rồi `llm.imap()` gộp số liệu về luồng cha dưới khóa.
2. Front matter gồm `url`, `title`, `section`, `prev`, `next`, `links`, `symbols`. `read_page()` lấy thêm `slug` từ tên file và phần thân `markdown`. `follow_links` dùng `links` và `next`. Graph dùng `section`, `next`, `links`, `symbols` để dựng các cạnh điều hướng và thực thể. `prev` được lưu từ bước crawl, còn cạnh `NEXT` được dựng từ `next`.
3. Bộ câu hỏi gồm 13 `single_hop`, 4 `multi_hop`, 3 `cross_component`, 2 `aggregation`, 2 `unanswerable` và 1 `conflict`. Dự đoán trước khi chạy: …

## 1. Khám phá corpus

| Section | Số trang |
|---|---|
| about | 5 |
| basics | 8 |
| best-practices | 7 |
| examples | 13 |
| features | 12 |
| graph-nexus | 3 |
| installing | 10 |
| integrations | 6 |
| site | 1 |
| timeline-js | 24 |
| timeline-react | 21 |
| **Tổng** | **110** |

Trang dài nhất / ngắn nhất: `graph-nexus-timeline-js-api` (41.246 ký tự) / `examples-teammessages` (105 ký tự) · Trang gần trùng được ánh xạ: 16 (Jaccard trên cụm 5 từ, ngưỡng 0,5) · Top symbol: `Chart.load` (12 trang), `Chart.layout` (10 trang), `Chart.foreground` (8 trang).

Dẫn chứng để nhận xét: corpus có 16 trang gần trùng theo cách đo trên, gồm cặp trang accessibility của Timeline React và JavaScript. `q11` cần đối chiếu thông tin PDF nằm ở nhiều trang, còn `q14` cần lần theo trang migration của cả React và JavaScript.

## 2. Chunking, BM25, flat RAG

| Câu hỏi | Gold page | `fixed` top-6 có gold? | `heading` top-6 có gold? |
|---|---|---|---|
| `q01` | `graph-nexus-integrations-webgl` | 1/1 | 1/1 |
| `q04` | `graph-nexus-basics-combos`, `graph-nexus-basics-layout-basics` | 2/2 | 2/2 |
| `q06` | `graph-nexus-features-self-links`, `graph-nexus-features-graph-centrality` | 2/2 | 2/2 |
| `q07` | `graph-nexus-features-graph-centrality` | 1/1 | 1/1 |
| `q11` | `graph-nexus-features-pdf-export`, `graph-nexus-about-security`, `graph-nexus-integrations-third-party-libraries` | 2/3 | 3/3 |
| `q14` | `graph-nexus-timeline-react-migration`, `graph-nexus-timeline-js-migration` | 2/2 | 2/2 |

BM25, top 6 chunk. Truy hồi đủ trang nguồn trên 23 câu có gold page: `fixed` 19/23, `heading` 20/23.

Breadcrumb đưa tên trang và chuỗi heading vào từng chunk, ví dụ `PDF Export > Dependencies`, để đoạn chỉ ghi “None” vẫn có từ khóa khớp câu hỏi. Tokenizer giữ tên API đầy đủ và tách `webGLSupport` thành các từ `web`, `gl`, `support`. BM25 vì vậy có thể khớp cả tên API lẫn câu hỏi viết bằng từ rời.

## 3. Agentic loop

| Câu | Số bước | Chuỗi hành động | Dừng vì |
|---|---|---|---|
| q01 | 1 | `answer` | `sufficient` |
| q25 | 4 | `search` → `search` → `open_page` → `follow_links` | `step_limit` |
| q24 | 4 | `search` → `search` → `search` → `search` | `no_new_evidence` |

q24 · Agentic: 5 lời gọi, 6026 token vào / 266 token ra. Flat: 1 lời gọi, 1049 token vào / 10 token ra.

## 4. Compiled wiki

- Dòng từ `data/wiki/_lint.md`: CONFLICT: PDF export requires PDFKit and optionally SVG-to-PDFKit as third-party plugins that must be imported [graph-nexus-about-security] [graph-nexus-integrations-third-party-libraries] vs. the PDF writer is built into Nexus and PDF export requires no dependencies or additional installation [graph-nexus-features-pdf-export].
- Đối chiếu trang gốc: `features-pdf-export` ghi bộ ghi PDF tích hợp sẵn, không cần cài thêm. `about-security` ghi phải import PDFKit và SVG-to-PDFKit là tùy chọn. `integrations-third-party-libraries` cũng ghi dùng PDFKit và có thể dùng thêm SVG-to-PDFKit. Wiki đã nhận diện đúng hai vế mâu thuẫn.
- Chi phí index wiki: 132 lời gọi, 221.034 token vào / 71.005 token ra. Chi phí ước tính theo cấu hình: 0,5924 USD.

## 5. Knowledge graph

| Loại node / quan hệ | Số lượng | Lớp |
|---|---|---|
| Node | 398 | deterministic |
| Node | 640 | llm |
| Cạnh | 1242 | deterministic |
| Cạnh | 1025 | llm |
| Cạnh | 2036 | derived |

- Tỉ lệ triple bị loại trên 1026 ứng viên: sai ontology 0,00%, sai evidence 0,10%. Giữ 1025 triple.
- Ba triple có bằng chứng: `map mode → REQUIRES → Leaflet.js` (`basics-map-mode`), `3D view → INCOMPATIBLE_WITH → map mode` (`features-3d-view`), `PDF export → REQUIRES → PDFKit` (`about-security`, một vế của mâu thuẫn).
- Triple sai lọt qua: `PDF export → REQUIRES → SVG-to-PDFKit` (`about-security`). Đoạn nguồn có từ *optionally*. `evidence_ok()` xác nhận đoạn chữ xuất hiện trên trang, còn kiểm tra ontology chấp nhận nhãn `REQUIRES`. Hai bước đó chưa xác minh đoạn nguồn có diễn đạt quan hệ bắt buộc hay không.

## 6. GraphRAG

- q11: subgraph có 226 node, 475 cạnh, 54 trang và 3/3 trang chuẩn (graph-nexus-about-security, graph-nexus-features-pdf-export, graph-nexus-integrations-third-party-libraries). BM25 flat, top 6 chunk, có 3/3 trang chuẩn.
- Bỏ hub cut-off: subgraph có 438 node, 1364 cạnh và 97 trang. Điểm judge trên q11: có cut-off 0.5/1, bỏ cut-off 0.5/1.

## 7. Benchmark

Kết quả tổng hợp từ `out/benchmark.md`.

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 20% | 0% | 4.51 | 1.0 | 52 / 145 | 0.0016 | 0 |
| flat | 94% | 93% | 3.76 | 1.0 | 1144 / 124 | 0.0035 | 0 |
| agentic | 96% | 92% | 9.41 | 2.4 | 2381 / 311 | 0.0034 | 0 |
| wiki | 78% | 96% | 4.03 | 1.0 | 2390 / 135 | 0.0061 | 0 |
| graph | 86% | 90% | 3.96 | 1.0 | 3110 / 119 | 0.0074 | 0 |
| hybrid | 90% | 98% | 3.97 | 1.0 | 3188 / 128 | 0.0077 | 0 |

1. **Theo loại câu.** `flat` và `agentic` cùng đạt 100% ở `single_hop` và `cross_component`. Ở `multi_hop`, `agentic`, `wiki`, `graph` và `hybrid` cùng đạt 100% theo judge, so với 87,5% của `flat`. Cả năm hệ thống truy hồi đạt 75% ở `aggregation` vì đều được 0,5 ở `q07` và 1 ở `q21`. Cả năm đều từ chối đúng hai câu `unanswerable`.
2. **Recall và điểm trả lời.** `q11` là câu `conflict` duy nhất. `flat` và `wiki` đều lấy đủ ba trang chuẩn. `flat` chọn vế yêu cầu PDFKit và được 0,5, còn `wiki` nêu cả hai vế mâu thuẫn và được 1. `graph/q19` có recall 100% nhưng câu trả lời vẫn thiếu nguyên nhân thay đổi UMD/ESM từ 6.10 và phương án giữ tệp `graph-nexus.d.ts` cũ.
3. **Hòa vốn.** Gọi `c` là chi phí mỗi câu. Với mẫu số dương, số câu hòa vốn là `chi phí index / (c_flat − c_indexed)`. Lấy trung bình từ kết quả thô, `flat` tốn 0,003532 USD/câu, `wiki` 0,006134 USD/câu và `graph` 0,007410 USD/câu. Wiki và graph có chi phí index lần lượt là 0,5924 và 1,0793 USD. Do chi phí truy vấn của cả hai cao hơn `flat`, không có điểm hòa vốn theo chi phí truy vấn trong lần đo này.
4. **Rà lại năm câu.** Cột rà độc lập là điểm do trợ lý chấm theo đáp án của lab và các trang nguồn.

| Cặp hệ thống/câu | Judge | Rà độc lập | Lý do |
|---|---|---|---|
| `flat/q11` | 0,5 | 0,5 | Nêu đúng vế PDFKit, bỏ sót vế không cần thư viện. |
| `graph/q14` | 0 | 0 | Từ chối dù trang migration của React nói các thay đổi giống bản JavaScript. |
| `agentic/q18` | 1 | 0,5 | Nêu lần phát hành major và báo trước sáu tháng, thiếu tần suất phát hành khoảng mỗi năm. |
| `graph/q19` | 0 | 0,5 | Có ví dụ wildcard import đúng như trang Upgrading, còn thiếu hai ý trong đáp án. |
| `flat/q24` | 1 | 1 | Từ chối đúng vì tài liệu không có giá giấy phép theo số người dùng. |

Kết quả rà độc lập khớp judge **3/5**. Trong mẫu này, judge bỏ qua một ý thiếu ở `q18` và bỏ qua một ý đã trả lời đúng ở `q19`. Generator và judge dùng cùng model, nên vẫn cần đối chiếu với trang nguồn khi câu trả lời nghe hợp lý hoặc chấm thiếu một phần đúng.

**Giới hạn.** Benchmark có 25 câu, chạy một lần và chỉ có một ca mâu thuẫn. Giá dùng để ước tính là 2/10 USD cho 1 triệu token vào/ra ở tier `strong` và 0,1/0,5 USD ở tier `fast`. Chi phí mỗi câu trong bảng chưa gồm lượt chấm của judge.

## 8. Khuyến nghị

Với bộ tài liệu SDK tương tự, phương án mặc định là `flat` với `heading_chunks` vì đạt 94% và có độ trễ trung bình thấp nhất trong lần chạy, 3,76 giây/câu. Có thể thử chuyển sang `agentic` khi ngữ cảnh ban đầu thiếu bằng chứng cho câu hỏi nhiều bước. Trong lần đo, `agentic` đạt 96% tổng thể và 9,41 giây/câu, nên việc chuyển có chọn lọc giúp tránh trả thêm độ trễ cho câu đơn giản. Với tài liệu có nhiều nguồn mâu thuẫn, `wiki` đáng thử thêm vì đã nêu đủ hai vế ở `q11`. Cần đo thêm trên nhiều câu mâu thuẫn trước khi quyết định duy trì wiki cho cả corpus.
