# Task 01 — Luồng chat của Karen

Ba việc trong hội thoại dùng làm kịch bản minh họa. Các ngày trong kịch bản dùng giờ Việt Nam.

Gửi `/add <tên việc>` để hẹn việc cho hôm nay hoặc `/add <tên việc> | <YYYY-MM-DD>` để chọn ngày. Gửi `/list` để mở danh sách việc.

## 13/12/2026 — Thêm việc sẽ còn dang dở

**Bạn** gửi `/add Kiểm tra ma trận yêu cầu RFP`.

> **Karen**
>
> Mình đã thêm **Kiểm tra ma trận yêu cầu RFP** cho hôm nay, **13/12/2026**.

Hôm đó bạn để việc này mở.

## 14/12/2026 — Thêm việc cho hôm nay

**Bạn** gửi `/add Rà bảng tổng hợp báo cáo Tuần 7`.

> **Karen**
>
> Mình đã thêm **Rà bảng tổng hợp báo cáo Tuần 7** cho hôm nay, **14/12/2026**.

**Bạn** gửi `/list`.

> **Karen**
>
> **Hôm nay**
>
> - Rà bảng tổng hợp báo cáo Tuần 7 · 14/12/2026 · [Xong]
>
> **Sắp tới**
>
> Chưa có việc.
>
> **Còn dang dở**
>
> - Kiểm tra ma trận yêu cầu RFP · 13/12/2026 · [Xong]

## 14/12/2026 — Thêm việc cho ngày khác

**Bạn** gửi `/add Đối chiếu bằng chứng Gate G1 | 2026-12-16`.

> **Karen**
>
> Mình đã thêm **Đối chiếu bằng chứng Gate G1** cho ngày **16/12/2026**.

**Bạn** gửi `/list`.

> **Karen**
>
> **Hôm nay**
>
> - Rà bảng tổng hợp báo cáo Tuần 7 · 14/12/2026 · [Xong]
>
> **Sắp tới**
>
> - Đối chiếu bằng chứng Gate G1 · 16/12/2026 · [Xong]
>
> **Còn dang dở**
>
> - Kiểm tra ma trận yêu cầu RFP · 13/12/2026 · [Xong]

## 14/12/2026 — Hoàn thành việc còn dang dở

**Bạn** bấm **Xong** ở dòng **Kiểm tra ma trận yêu cầu RFP** trong **Còn dang dở**.

**Karen** báo “Đã hoàn thành **Kiểm tra ma trận yêu cầu RFP**”, rồi cập nhật ngay tin nhắn danh sách đang mở. Dòng việc vừa hoàn thành biến mất.

> **Hôm nay**
>
> - Rà bảng tổng hợp báo cáo Tuần 7 · 14/12/2026 · [Xong]
>
> **Sắp tới**
>
> - Đối chiếu bằng chứng Gate G1 · 16/12/2026 · [Xong]
>
> **Còn dang dở**
>
> Chưa có việc.

## 16/12/2026 — Mở danh sách khi đến ngày

**Bạn** gửi `/list`.

> **Karen**
>
> **Hôm nay**
>
> - Đối chiếu bằng chứng Gate G1 · 16/12/2026 · [Xong]
>
> **Sắp tới**
>
> Chưa có việc.
>
> **Còn dang dở**
>
> - Rà bảng tổng hợp báo cáo Tuần 7 · 14/12/2026 · [Xong]

## Nhập sai

**Bạn** gửi `/add Đối chiếu bằng chứng Gate G1 | 2026-12-32`.

> **Karen**
>
> Ngày `2026-12-32` không hợp lệ. Bạn gửi lại với một ngày có thật theo dạng `YYYY-MM-DD`, ví dụ `2026-12-18`. Mình chưa thêm việc.

**Bạn** gửi `/add`.

> **Karen**
>
> Bạn nhập tên việc sau `/add` nhé. Ví dụ `/add Rà bảng tổng hợp báo cáo Tuần 7`. Mình chưa thêm việc.

## Nhắc một lần

Gửi /start trong chat riêng để bật nhận tin. Dùng /list ids để lấy mã việc,
sau đó gửi `/remind 8 2027-01-02 16:30` (thay bằng ngày giờ tương lai).
Xem mã nhắc bằng /reminders và hủy bằng `/cancelreminder 1`.
Khi có Gemini, thử “Nhắc mình nộp bài trước hạn 30 phút, hạn 17h ngày mai”.
Dùng /move ID YYYY-MM-DD để dời ngày và các nhắc đang chờ cùng nhau.

## Trợ lý hằng ngày

Sau khi gửi `/start` một lần trong chat riêng, bạn có thể nói chuyện bằng tiếng Việt khi có Gemini.

- “Mỗi thứ Hai lúc 8 giờ nhắc mình họp nhóm.” Khi nhận tin, thử “Hoãn họp nhóm 15 phút nhé.”
- “Dời riêng buổi họp ngày mai sang thứ Tư. Lần nhắc kế tiếp là khi nào?” Bạn có thể dời một kỳ đã có trong danh sách việc.
- “Mỗi sáng 7 giờ gửi lịch cho mình. Tối 9 giờ chỉ tổng kết nếu còn việc.”
- “Đặt giờ yên tĩnh từ 22 giờ đến 7 giờ sáng.” “Mình đang bật những bản tin nào?” “Tắt tổng kết tối nhé.”

Khi cần, dùng lệnh và nút dự phòng.

1. Gửi `/repeat 2 08:00 Họp nhóm`. Thứ Hai tới, bấm **Hoãn 15 phút**. Lần sau vẫn bắt đầu lúc 08:00. Dùng `/repeat` để xem mã chuỗi và `/stoprepeat ID` để dừng.
2. **Bỏ lần này** bỏ một kỳ của chuỗi. Với lời nhắc đơn, nút này bỏ lời nhắc và giữ việc đang mở.
3. Bật `/briefing morning 07:00` và `/briefing evening 21:00 open`. Bỏ `open` nếu muốn nhận tổng kết cả ngày trống. Nút dời chỉ áp dụng cho việc đã chọn trong ngày gửi bản tin.
4. `/quiet 22:00 07:00` chặn bản tin ban đêm. Các lời nhắc đặt giờ rõ ràng vẫn gửi. Xem thiết lập bằng `/briefing`, `/quiet`. Tắt riêng bằng `/briefing evening off`, `/briefing morning off`, `/quiet off`.

## Trò chuyện đồng hành

- Nhắn “Gọi mình là Hiếu, nói ngắn gọn. Tối nay mình chỉ muốn trò chuyện.”
  Karen chuyển sang tâm sự ngay. Kiểm tra tên và phong cách sẽ gửi cho Gemini rồi
  trả lời “Đồng ý” trong 10 phút để lưu, hoặc “Hủy” để giữ cách xưng hô cũ.
- Trong lúc tâm sự, Karen không đưa danh sách việc vào yêu cầu AI, không cấp
  công cụ và vẫn nhận lệnh cục bộ. Nhắn “Quay lại làm việc” để bắt đầu phiên
  mới. Chế độ này không tự hết hạn vào nửa đêm. Để ngừng gửi tin cho Gemini,
  hãy bật chế độ riêng tư.
- Khi nhận ra lời tâm sự trong lúc làm việc, Karen tách mạch trò chuyện đó
  khỏi phiên công việc. Ví dụ “Hôm nay mình mệt quá”, rồi “Vì chuyện hôm qua ấy”.
  Yêu cầu rõ như “Nhắc mình học lúc 8 giờ mai” sẽ trở về luồng công việc.
  Câu tự do có thể không được nhận ra. Dùng /chat để chủ động tách phiên.
- Gửi /start một lần rồi nhắn “Mỗi tối lúc 9 giờ hỏi thăm mình nhé”. Có thể
  nhắn “Tạm dừng hỏi thăm 7 ngày”, “Tắt hỏi thăm” hoặc bấm nút trên tin.
  Giờ yên tĩnh chặn hỏi thăm. Lời nhắc có giờ riêng vẫn được gửi.

## Mục tiêu và thói quen

1. Gửi “Mình rảnh mỗi ngày từ 19h đến 21h”. Xem lại bằng “Xem giờ rảnh”.
2. Gửi “Chia kế hoạch học FastAPI thành 14 buổi, mỗi buổi 60 phút, nhắc khi bắt đầu”.
   Karen xếp theo thứ tự vào các khoảng trống, có thể có nhiều buổi trong một ngày.
   Bản nháp cho biết số buổi thiếu chỗ. Nếu không có Gemini, Karen đánh số từng buổi.
3. Nói “Bỏ buổi 2”, xem lịch mới rồi “Duyệt kế hoạch” hoặc “Hủy bản nháp”.
   Vào /list để bấm Xong. Nói “Đặt ưu tiên cho việc Ôn bài thành 1” để sửa theo tên.
4. Nói “Tạo thói quen đọc sách lúc 20:00 mỗi thứ Hai, Tư và Sáu”.
   “Tuần này mình làm được gì?” hiển thị tiến độ. “Đề xuất lịch học bù” chỉ tạo bản nháp.
   “Bật báo cáo tuần lúc 21:00” bật báo cáo Chủ nhật. Lịch này mặc định tắt.
