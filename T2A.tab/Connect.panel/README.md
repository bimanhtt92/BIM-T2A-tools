# Shop Checker: kiểm tra shopdrawing bằng AI (pyRevit)

## Cài đặt
1. Chép thư mục `ShopChecker.pushbutton` vào một panel trong extension pyRevit của bạn, ví dụ:
   `...\T2A.extension\T2A.tab\QAQC.panel\ShopChecker.pushbutton`
2. Trong Revit bấm **pyRevit > Reload**.
3. Chạy được trên Revit 2023 trở lên, engine IronPython mặc định của pyRevit.

## Cách dùng
1. **Bản vẽ cần kiểm tra**: tick các sheet (hoặc chọn sheet ở Project Browser trước khi mở tool, tool sẽ tự tick).
2. **Tham chiếu**:
   - *File PDF*: thêm 1 hoặc nhiều PDF. Tool tự ghép theo số hiệu sheet có trong tên file
     (`A-101_rev2.pdf` với sheet `A-101`). Nếu chỉ có 1 PDF nhiều trang, AI tự tìm trang có số hiệu tương ứng.
   - *Sheet mẫu trong Revit*: chọn 1 sheet đã làm đúng.
3. **Kiểu so sánh**:
   - *Cùng bản vẽ*: so nội dung (kích thước, cao độ, ghi chú, tag, khung tên, revision...).
   - *Sheet mẫu chuẩn*: chỉ so quy cách trình bày (khung tên điền đủ, ghi chú bắt buộc, view title, tỉ lệ...).
4. **Kết nối AI**: chọn Claude, OpenAI (hoặc server tương thích OpenAI) hoặc Gemini, nhập model và API key.
   Để trống key thì tool đọc biến môi trường `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`.
5. Bấm **KIỂM TRA**. Tab **Kết quả** hiện:
   - danh sách sheet kèm số điểm phát hiện,
   - bảng Thiếu / Thừa / Sai (lọc được theo loại),
   - ảnh sheet có khung màu đánh số đúng thứ tự trong bảng (cam = Thiếu, tím = Thừa, đỏ = Sai).
     Bấm một dòng để làm nổi khung tương ứng; nháy đúp ảnh để mở ảnh gốc.
   - **Mở sheet này trong Revit**, **Xuất CSV**, **Mở thư mục ảnh và báo cáo** (có `report.json` và câu trả lời gốc của AI).

## Kết nối Claude Desktop (không cần API key)
Dùng gói Claude Pro/Max đang có, không tốn phí API. Claude Desktop không cho chương trình khác gọi trực tiếp,
nên tool trao đổi qua một thư mục:
1. **Một lần đầu:** trong Claude Desktop vào *Settings > Extensions*, cài extension **Filesystem**
   và thêm thư mục job (mặc định `Documents\T2A_ShopCheck`) vào danh sách thư mục được phép.
2. Trong tool chọn nhà cung cấp **Claude Desktop (không cần API key)**, kiểm tra ô *Thư mục job*.
3. Bấm **KIỂM TRA**. Tool xuất ảnh, dữ liệu, chép PDF vào `ShopCheck_<ngày giờ>` và tạo `JOB.md`,
   đồng thời copy sẵn lời nhắn vào clipboard.
4. Mở Claude Desktop, **Ctrl+V** rồi gửi. Claude đọc từng sheet và ghi `results\<số hiệu sheet>.json`.
5. Tool tự nhận kết quả mỗi 3 giây (để cửa sổ tool mở). Nếu Claude chỉ in JSON ra khung chat,
   copy khối JSON đó và bấm **Dán kết quả từ clipboard**.

Lưu ý: nên chạy khoảng 3 đến 5 sheet mỗi lần vì một cuộc chat Claude Desktop có giới hạn độ dài;
tắt "Chia ô ảnh" nếu chat bị đầy nhanh.

## Tool gửi gì cho AI
- Ảnh toàn sheet và các ô ảnh chi tiết (2x2, hoặc 3x2 ở 6000 px) để AI đọc được chữ nhỏ.
- Dữ liệu Revit (nếu tick): tham số sheet và khung tên, revision, text note, tag, giá trị kích thước,
  bảng thống kê trên sheet, viewport (tên, tỉ lệ, số hiệu, vị trí trên sheet), số lượng đối tượng theo category.
  Phần dữ liệu này giúp AI đọc chính xác chữ/số và giảm việc AI đọc sai từ ảnh.
- File PDF tham chiếu (hoặc ảnh + dữ liệu của sheet mẫu).

## Lưu ý
- **Model**: tên model mặc định chỉ là gợi ý, hãy sửa theo model tài khoản của bạn đang có.
  Cần model đọc được ảnh và PDF.
- **Giới hạn file**: PDF tối đa 30 MB mỗi lần gửi (Claude giới hạn 32 MB và 100 trang; Gemini giới hạn khoảng 20 MB cho dữ liệu gửi kèm).
  PDF lớn nên tách theo sheet, vừa nhanh vừa rẻ hơn.
- **Chi phí**: mỗi sheet là 1 lần gọi AI. Với Claude, file PDF tham chiếu dùng chung được cache nên các sheet sau rẻ hơn.
- **Bảo mật**: API key lưu dạng chữ thường ở `%APPDATA%\pyRevit\ShopDrawingChecker\config.json`
  (bỏ tick "Lưu API key trên máy" nếu không muốn). Bản vẽ được gửi lên dịch vụ AI đã chọn,
  hãy kiểm tra quy định bảo mật dự án trước khi dùng.
- **Độ tin cậy**: AI có thể bỏ sót hoặc báo nhầm, nhất là với bản vẽ dày đặc. Xem cột *Tin cậy* và
  coi kết quả là danh sách gợi ý để người kiểm tra xác nhận, không thay cho bước kiểm tra cuối.
- Vị trí khung đỏ trên ảnh là ước lượng của AI, có thể lệch.
