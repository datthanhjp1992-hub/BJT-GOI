# Học từ vựng theo chữ Kanji — thiết kế

Dat duyệt 17/12/2026.

## Mục đích

Gom các từ rời rạc trong kho thành từng "họ" theo chữ kanji để dễ nhớ và hệ thống lại.
Bấm 会 → thấy chữ đứng trước (総, 面, 社…) và đứng sau (議, 員, 場…); bấm 議 → 会議, 会議室…

## Số liệu kho (đo 17/12/2026)

3.617 từ, 3.102 từ có kanji, 1.203 chữ khác nhau; 350 chữ chỉ có 1 từ; 73 chữ không có chữ kanji nào đứng sát.
会: 44 từ, 22 chữ trước, 13 chữ sau. Nhiều nhất một phía: 37 ô (一).

## Phạm vi

**Làm**
- Mục "Kanji" ở menu trái.
- Màn 1, danh sách chữ: lưới ô vuông, chữ nhiều từ xếp trước, ô tìm chữ, phân trang.
- Màn 2, trang một chữ: cột Đứng trước / chữ / Đứng sau. Ô nhiều từ xếp trước, phần dư gập lại.
- Bấm một ô → các từ chứa cặp chữ đó: cách đọc, Hán Việt, nghĩa, nút nghe, trạng thái học; có link sang trang của chữ vừa bấm.
- Nhóm "Từ khác có chữ này" cho từ mà chữ không có kanji nào đứng sát (飲み会, 立ち会わせる).
- Nút "Học các từ này" đưa nhóm từ đang xem vào flashcard hiện có, tiến độ tính chung.

**Không làm:** nghĩa riêng từng chữ, nét viết, bài kiểm tra kanji.

**Không được:** trang dài quá ~2 màn hình ở 1280×860, cuộn ngang ở 375px; lưu bản sao dữ liệu phải đồng bộ tay.

## Quy tắc

- "Đứng trước / đứng sau" = chữ kanji SÁT BÊN trong cùng một từ. Kana xen giữa thì không tính. 々 tính là kanji khi ghép cặp nhưng không có trang riêng.
- Một từ có thể nằm ở cả hai phía (定例会議: 例 đứng trước, 議 đứng sau).
- Chỉ tính từ chưa xoá mềm. Từ thêm/sửa trong kho tự xuất hiện.

## Cách làm đã cân nhắc

1. **Tính trực tiếp từ bảng từ vựng mỗi lần mở trang (chọn).** Không bảng mới, không lệch dữ liệu. Đọc cả kho ~0,2 giây khi chạy từ máy Dat; trang một chữ chỉ lọc các từ chứa chữ đó.
2. Bảng kanji + bảng nối: nhanh hơn khi kho rất lớn, nhưng phải đồng bộ ở mọi đường nhập từ. Chỉ đáng khi có nghĩa từng chữ.
3. Gửi cả kho về trình duyệt rồi tính bằng JavaScript: bấm tức thì nhưng trang nặng và tắt JS là hỏng.

## Để người làm tự quyết

Đường dẫn, số ô hiện trước khi gập, số chữ mỗi trang, chi tiết CSS theo 3 theme.

## Lưu ý dữ liệu

専務会, 次長会, 社長会, 頭取会 có vẻ thừa chữ 会 (cách đọc và nghĩa là của 専務, 次長, 社長, 頭取). Là việc sửa dữ liệu riêng, cần Dat đồng ý vì ghi vào database thật.
