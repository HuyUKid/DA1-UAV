# Đối chiếu tài liệu và mã nguồn — 10/12/2026

Phiên rà soát này giữ dự án gốc trong `controller/`, `simulation/` và bản
gateway được cung cấp trong `uav-gateway-review/`. Phần viết lại để học
`rebuild/`, các bài học trong đó và trang minh họa ARM đã được xóa.
Mã điều khiển gốc, tham số trên bo và thuật toán gateway không thay đổi.

## Tài liệu được giữ trên Git

- [README chính](../README.md): cấu trúc, lệnh và hướng dẫn chọn tài liệu.
- [Setup Pi](../controller/docs/HARDWARE_SETUP.md),
  [GPS](../controller/docs/GPS_MISSION_FLOW.md),
  [status/log](../controller/docs/LOGGING.md), [FSM](FLIGHT_STATES.md).
- [Sơ đồ draw.io](UAV_diagram.drawio) và
  [sequence](UAV_sequence_diagram.txt) của dự án gốc.
- [Setup mô phỏng](../simulation/docs/SETUP.md), tài liệu nguồn/binary/license
  và các báo cáo thử nghiệm có ngày trong `simulation/docs/` và `logs/`.
- [Báo cáo đồ án của tác giả](ĐA1%20Nguyễn%20Quang%20Huy%20202414729.docx),
  được chép nguyên nội dung từ file người dùng chọn; SHA-256 khớp bản nguồn.

Các bản khung báo cáo, bản chương 1–2, Word lưu đồ riêng, ZIP và thư mục
SVG/PNG xuất rời đang có trên máy được giữ cục bộ và loại khỏi Git bằng
các đường dẫn cụ thể trong `.gitignore`. Chúng trùng nội dung báo cáo
được chọn hoặc không cần cho việc triển khai dự án gốc.

## Kết quả đối chiếu hành vi

Đã đọc nội dung báo cáo Word, kiểm tra các hình kiến trúc/lưu đồ lệnh và
đối chiếu các tài liệu kỹ thuật với các điểm vào mã sau:

| Nội dung | Mã nguồn đối chiếu | Kết luận |
|---|---|---|
| Web, bảy nút và tuyến GPS | `control/protocol.py`, `control/monitor.py`, `flight/commands.py` | MQTT chỉ vào Control Service; JSON IPC chuyển tới Flight Service. Web có ARM/TAKEOFF, không có local FLY hoặc force DISARM. |
| ARM, TAKEOFF và LAND | `flight/offboard_control.py` | ARM không cất cánh; TAKEOFF dùng mốc local chụp trước cất cánh; LAND cần mẫu ON_GROUND và armed=false mới để về IDLE. ACK chưa phải hoàn tất. |
| Tuyến nhiều điểm | `flight/gps_mission.py` | Tối đa 50 điểm, một MissionRaw chứa lệnh tốc độ rồi các waypoint; HOLD ở cuối, không tự LAND. |
| Pause, resume, cancel và return-home | `flight/gps_mission.py` | Resume dùng Mission còn lưu; Cancel xóa sau xác nhận HOLD; return-home về GPS cất cánh ở độ cao hiện tại, không gọi PX4 RTL. GPS_PAUSED phải hủy xác nhận trước khi về. |
| Mốc độ cao | `flight/gps_mission.py`, `observability/web_altitude.py`, gateway `telemetry_reading.py` | Waypoint dùng MSL quy đổi từ launch local NED. Code 28 của gateway ưu tiên launch, dự phòng Home; web chưa phân biệt hai nguồn. Đã sửa mô tả GPS cũ. |
| Local FLY sau Cancel | `flight/offboard_control.py` | Giữ Z/yaw của đích HOLD gần nhất, không luôn dùng lại Z lúc TAKEOFF. Đã sửa tài liệu FSM. |
| Tốc độ | `flight/service.py`, `flight/gps_mission.py`, các file `.params` | Mặc định Pi và hai overlay cơ sở là 1 m/s; Pi cho phép cấu hình tới 20 m/s, overlay HITL 20 m/s là tùy chọn. Tốc độ yêu cầu vẫn bị chặn theo min của giới hạn Pi/PX4. |
| Status, log và pin | `observability/`, `flight/pixhawk.py`, các overlay | Snapshot tối đa 2 Hz, metrics 5 s; Pi giám sát pin và cảnh báo thêm 15%, hành động pin thuộc PX4 theo cấu hình trên bo. |

Đường dẫn trong bảng tính từ `controller/pi/`, trừ gateway trong
`uav-gateway-review/`. Bản gateway chỉ được đọc để đối chiếu.

Các hướng dẫn hiện tại và lưu đồ dự án gốc đã được sửa tại những chỗ
khác mã nguồn được phát hiện. Báo cáo Word mô tả nhánh GPS; việc không
trình bày local NED và force DISARM trong báo cáo không có nghĩa mã gốc
không hỗ trợ các công cụ kỹ thuật này.

## Phân biệt kết quả lịch sử và cấu hình hiện tại

Báo cáo Word nêu các lần bay thực địa ngày 14/11, 21/11 và giai đoạn mở
dải tốc độ 0,1–20 m/s, với tốc độ đặt cao nhất đã thử là 10 m/s. Chính
báo cáo nói chưa định lượng tốc độ thực đạt cao nhất và mức giảm độ cao
khi hãm. Phiên này không tải hoặc phân tích lại video/Drive/ULog của các
lần thử đó, nên giữ chúng là kết quả do tác giả báo cáo, không ghi thành
kết quả kiểm chứng mới của repository.

Báo cáo HITL ngày 26/10 dùng giới hạn 0,5 m/s. Các file `.params` liên
kết từ báo cáo đã được cập nhật về sau; đã thêm chú thích lịch sử thay
vì thay số đo cũ. Unit test, kiểm tra tĩnh và báo cáo cũ không xác nhận
cấu hình đang được nạp trên UAV hiện nay.

## Kiểm tra trong phiên này

Môi trường: Windows, Python 3.13; không có WSL/Gazebo/Pixhawk kết nối.

- Các file Python đang theo dõi được phân tích cú pháp bằng `ast.parse`.
- Liên kết file tương đối trong tài liệu Markdown/text được kiểm tra;
  XML draw.io và cấu trúc ZIP/CRC báo cáo Word đọc được.
- `python -B simulation/x500/check_setup.py --static`: `static_ok=true`.
  Gazebo/runtime và thiết bị không được xác nhận.
- Controller unittest: 31 bài đạt; 6 module không import được do thiếu
  `fcntl`/`resource` của Linux. Không kết luận toàn bộ suite đạt.
- Simulation unittest: 28/30 bài đạt; 2 bài launcher không đạt do cách
  Windows diễn giải đường dẫn `/dev`. Không sửa mã Linux để che lỗi môi trường.
- Gateway reader: 6 unittest dùng dữ liệu giả đạt; không thay đổi file gateway.

Để xác nhận đầy đủ, chạy lại hai suite theo README trên Linux. Việc kiểm
tra cú pháp và đọc tài liệu không xác nhận hành vi SDK native, kết nối
Pi/TELEM2, broker/web, chính sách pin thực tế hoặc chất lượng bay.
