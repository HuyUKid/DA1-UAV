# Hướng dẫn làm việc với dự án UAV

Tài liệu này hướng dẫn người hoặc agent sửa mã nguồn, kiểm thử và cập nhật
tài liệu trong repository. Thực hiện theo yêu cầu hiện tại của người dùng;
các quy ước dưới đây mô tả cấu trúc và hành vi đang dùng của dự án.

## Đọc trước khi thay đổi

- [README.md](README.md): kiến trúc, triển khai Pi và lệnh vận hành.
- [HARDWARE_SETUP.md](controller/docs/HARDWARE_SETUP.md): Pi/USB/QGC,
  service, triển khai, tốc độ và pin.
- [GPS_MISSION_FLOW.md](controller/docs/GPS_MISSION_FLOW.md): thuật toán GPS và giao thức web.
- [LOGGING.md](controller/docs/LOGGING.md): status/log và mốc độ cao.
- [FLIGHT_STATES.md](docs/FLIGHT_STATES.md): FSM, điều kiện chuyển trạng thái,
  ACK, timeout và các trường status.
- [SETUP.md](simulation/docs/SETUP.md): model X500, nguồn upstream và quy trình
  cài/chạy mô phỏng trên PC riêng.
- [Đối chiếu tài liệu ngày 10/12/2026](docs/DOCUMENTATION_REVIEW_2026-12-10.md):
  phân biệt cấu hình hiện tại, báo cáo đồ án và kết quả thử lịch sử.
- Báo cáo trong `logs/YYYY-MM-DD/`: bằng chứng log, kết luận và vấn đề chưa xác định.

Không coi mô tả trong tài liệu là bằng chứng code đã thực hiện đúng; đối
chiếu với mã nguồn, test và dữ liệu thực tế khi sửa lỗi.

## Giữ cấu trúc thư mục

`uav-gateway-review/` là bản sao gateway do người khác phụ trách. Theo
yêu cầu người dùng, giữ nguyên nội dung; chỉ đọc để đối chiếu, không sửa
hoặc tích hợp thay đổi vào thư mục này nếu chưa có chỉ dẫn mới rõ ràng.

| Thư mục | Nội dung |
|---|---|
| `controller/pi/control/` | MQTT chỉ nhận `control`, kiểm tra bản tin, cấu hình có allowlist |
| `controller/pi/flight/` | Một chủ MAVSDK/Pixhawk, FSM GPS/local NED, policy và validation |
| `controller/pi/ipc/`, `observability/` | Socket nội bộ, JSONL log và metrics Pi |
| `controller/pi/flight/client.py` | Terminal kỹ thuật qua Flight Service; không mở MAVSDK |
| `controller/pi/console.py` | Công cụ kết nối trực tiếp, không chạy cùng Flight Service trên cùng cổng |
| `controller/tests/` | Unit test phần Pi, dùng mock, không điều khiển thiết bị |
| `controller/tools/` | Chẩn đoán Pi, build MAVSDK, phân tích ULog |
| `controller/params/` | Overlay giao tiếp cho UAV thật |
| `simulation/` | Toàn bộ model, công cụ, test, tham số và tài liệu mô phỏng |
| `docs/` | FSM và sơ đồ |
| `logs/YYYY-MM-DD/` | Log gốc, kết quả phân tích và báo cáo theo ngày |

Giữ một README chính ở gốc. Đặt nội dung dài vào tài liệu chuyên biệt và
liên kết từ README. Không tạo thêm thư mục `uav/` lồng trong gốc dự án.
Phần `simulation/` phải có thể chép sang PC khác mà không cần code Pi.

## Các quy tắc điều khiển cần bảo toàn

- Pixhawk/PX4 chạy estimator và mọi vòng điều khiển bay. Pi gửi mục tiêu,
  quản lý FSM và giám sát điều kiện tới đích; không tự thêm PID trên Pi.
- Console hiện dùng local NED: x Bắc, y Đông, z xuống, đơn vị mét. Không
  diễn giải x/y là kinh/vĩ độ hoặc quãng đường tương đối.
- TAKEOFF chụp mốc cất cánh: `z_target = z_launch - height`; giữ x/y đã
  chụp. FLY giữ z của HOLD gần nhất (sau Cancel là z tại chỗ).
  Không dời đích theo vị trí đang trôi.
- Nhánh local NED dùng `arm`, `takeoff`, `fly x y`, `land`, `disarm`;
  `pause`/`resume` giữ và tiếp tục đúng đích FLY cũ, `cancel` bỏ đích và
  HOLD tại vị trí/độ cao hiện tại. Không thêm lệnh HOLD/KILL riêng.
- Nhánh GPS dùng `gps-plan`, `gps-start` và các lệnh chung
  `pause`/`resume`/`cancel`: từ đất TAKEOFF/HOLD rồi bay tới A trước B; sau Cancel
  giữ HOLD tại chỗ và có thể lập A/B/độ cao/tốc độ mới từ trên không.
  Xem `controller/docs/GPS_MISSION_FLOW.md`.
  Terminal dùng một bộ `pause`, `resume`, `cancel` cho cả local FLY và GPS
  Mission, chọn theo trạng thái hiện tại. Web nhiều điểm dùng start → wp1…wpN
  → end (`wpcount` là số điểm trung gian, tối đa 48); terminal gps-plan
  giữ hai điểm. Kiểm tra toàn bộ tuyến trước khi ARM/upload; nhiệm vụ phải
  có di chuyển ngang (không nhận toàn bộ điểm trùng nhau trong xy_tolerance
  để đổi độ cao tại chỗ). Chỉ báo
  hoàn thành tại điểm cuối. Sau khi Cancel/hoàn tất đích cũ, hoặc tự Cancel GPS_PAUSED rồi xác nhận HOLD,
  `return-home` tạo waypoint GPS tại điểm TAKEOFF ở độ cao hiện tại, rồi HOLD; không gọi
  PX4 RTL và không tự LAND.
  Mission GPS kết thúc ở điểm cuối tại độ cao được chọn; chỉ `return-height` mới
  yêu cầu về độ cao TAKEOFF tại x/y hiện tại. Sau GPS Cancel, nhận `fly x y`.
  Terminal `flight/client.py` gửi các lệnh này qua IPC tới cùng Flight Service
  đang phục vụ web; không cần dừng service để thử NED/GPS. Service MQTT nhận sáu
  trường (có thêm wpcount và các cặp wpN khi nhiều điểm) trong cùng bản
  tin nhiệm vụ web `control` hoặc một trong bảy nút
  `d:arm`, `d:takeoff`, `d:pause`, `d:resume`, `d:abort`, `d:rtl`, `d:land`
  trên cùng topic. ARM/TAKEOFF web dùng cùng FSM/điều kiện như terminal;
  TAKEOFF dùng `--height` của service, mặc định 2 m.
  Đường web qua hai service đã được thử trong HITL trên PC ngày 11/11/2026;
  xem `logs/2026-11-11/WEB_HITL.md`. Đường Pi UART chưa được thử
  với bản mã này.
- Luồng sản phẩm chính là web → MQTT → `control/service.py` → Unix IPC →
  `flight/service.py` → `flight/gps_mission.py`. Flight service là chủ MAVSDK duy
  nhất; callback MQTT không gọi MAVSDK. `fly x y` chỉ là công cụ local-NED thử
  nghiệm trong console và không được thêm vào API web.
- Client kỹ thuật không kết nối MQTT/MAVSDK. Payload web `control` phải đi
  qua Control Service rồi IPC; `command` chỉ cho phép lệnh web, còn
  `local_command` cho phép `arm`, `takeoff`, `fly`, `gps_plan`, `gps_start`
  cùng các lệnh chung. Không mở console trực tiếp song song Flight Service.
- TAKEOFF/FLY khóa đích đang thực hiện. LAND/DISARM đi qua khóa đích khi
  console xử lý lệnh; không tuyên bố ưu tiên này là bảo đảm thời gian thực.
- Một lệnh `disarm` hiện dùng force-stop cả trên đất và trên không, nội bộ
  gọi `Action.kill()`; có thể làm UAV rơi. Không âm thầm đổi nghĩa lệnh này.
- LAND gửi yêu cầu hạ cánh trước teardown; giữ SDK/plugin trong đường LAND
  bình thường. Không dùng `Offboard.stop()` để thay thế LAND.
- Phản hồi IPC không đồng nghĩa thực hiện xong. Chờ telemetry mới xác nhận mode,
  armed và landed state; LAND/DISARM chỉ trả IDLE khi disarmed và ON_GROUND.
- Dữ liệu cũ, NaN/Inf hoặc mẫu lặp không được hoàn thành dwell. Status có
  thể biểu diễn dữ liệu lỗi bằng null nhưng không sửa cache thành tọa độ 0.
- Không tự ARM, tiếp tục mục tiêu hoặc giành lại Offboard sau mất liên kết/
  đổi mode ngoài ý muốn. Giữ hành vi EXTERNAL/TERMINATION theo FSM.

## Tham số, model và thiết bị

- Flight service trên PC dùng profile `hitl` với `udpin://127.0.0.1:14540` qua
  bridge Gazebo giữ USB. Profile `hardware` trên Pi cũng nhận UDP loopback
  khi MAVLink Router giữ USB Pixhawk và chuyển tiếp tới QGC trên PC.
  Không chạy console, flight service và observer cùng chiếm UDP 14540.
- Trước reset/nạp tham số, bản sao phải được xác minh giá trị và kiểu,
  không chỉ đếm đủ PARAM_VALUE. Với frame MAVLink 2, không giả định
  `get_payload()` của parser v1 bỏ đúng header; kiểm tra bytes từ frame
  đầy đủ theo magic/header và đối chiếu tham số mẫu trước khi thay đổi bo.

- Luồng cài mặc định cho PC là `simulation/install_classic.sh`: dùng plugin
  đã build tại `simulation/prebuilt/ubuntu-22.04-x86_64/`, không clone/build
  PX4. Bộ binary chỉ dành cho Ubuntu 22.04 x86_64/Classic 11; cài Gazebo và
  Python dependency riêng. `setup_classic.sh` là lựa chọn build từ source
  cho người bảo trì, không phải bước bắt buộc cho người dùng bộ binary.
- Khi thay binary, dùng `simulation/tools/package_classic.py`, giữ license,
  manifest/checksum và mô tả đúng nguồn build. Kiểm tra bằng `prebuilt.py`,
  test và SDF trên bản simulation chép riêng. Không ghi runtime/HIL đã đạt
  khi mới kiểm tra loader hoặc file; không chép venv/cache/build đầy đủ lên Git.

- `hardware` dùng SYS_HITL=0; `hitl` dùng SYS_HITL=1. Không đổi tham số
  trên bo chỉ để vượt kiểm tra profile.
- Hai file `.params` là overlay một phần, không phải cấu hình UAV đầy đủ.
  File HITL có tốc độ/hover của model đã bay thử; file thật chỉ có giới hạn
  chuyển động chậm dạng ứng viên và phục hồi kiểm tra an toàn khỏi HITL. Bỏ một dòng khỏi overlay không phục hồi giá trị trên Pixhawk.
- Tốc độ nhiệm vụ ngang thật hiện là 1 m/s: `MPC_XY_VEL_MAX` và
  `MPC_XY_CRUISE` trong hardware overlay; `--gps-max-speed` của Pi mặc định
  1.0. HITL cũng đặt hai giới hạn ngang 1 m/s để thử mô phỏng trước;
  kết quả HITL cũ ở 0.5 m/s không xác nhận cấu hình mới. Pi chặn tốc độ nhiệm vụ vượt min của
  giới hạn Pi và PX4; không âm thầm giảm tốc độ payload. Giữ giới hạn đứng
  riêng, không tự tăng theo tốc độ ngang.
- Web độ cao cần `height_above_launch_m` theo launch local NED;
  `position.relative_altitude_m` của Flight Service là theo Home PX4,
  không kẹp dấu âm. Helper `observability/web_altitude.py` chỉ đọc socket status,
  trả null nếu thiếu launch/kết nối/local mới. Gateway/backend riêng cần
  tích hợp tách trường theo `controller/docs/LOGGING.md`; helper chưa tự publish.
  Bản `uav-gateway-review/telemetry_reading.py` tự đọc socket, ưu tiên launch
  height vào `altitude_relative` (code 28), rồi dùng Home nếu thiếu giá trị hợp
  lệ; nó chưa dùng helper hoặc truyền cờ phân biệt hai mốc đo cho web.
- Giữ tuning mô phỏng tách khỏi UAV thật. Không thêm giá trị PID/hover/
  failsafe chưa được xác thực chỉ để làm hết cảnh báo hoặc giúp ARM thành công.
- X500 hiện là bản port từ `gz_x500` sang Classic. Tham khảo provenance và
  SETUP; thay plugin/sensor có thể làm khác động lực học dù thông số cơ học
  được giữ. Không gọi bản port là mô hình đã xác thực của UAV thật.
- Không sửa tay dữ liệu nguồn gốc để tạo cảm giác đã kiểm chứng: giữ
  revision/hash lịch sử, ghi riêng kết quả đối chiếu mới và giới hạn của nó.
- Review, unit test và kiểm tra tĩnh không được tự mở phiên điều khiển
  hoặc phát lệnh motor. Thử trên thiết bị thực hiện theo phạm vi đã được
  người vận hành cho phép; thử motor trên bàn cần tháo cánh.
- Không suy ra lỗi GPS chỉ từ x/y/z khác 0. Không kết luận nguyên nhân Pi
  tắt hoặc motor quay khi reboot nếu thiếu dữ liệu của chính sự kiện đó.

## Kiểm tra sau thay đổi

Chạy từ gốc repository, chọn kiểm tra phù hợp phần đã sửa:

```bash
python3 -B -m unittest discover -s controller/tests -p 'test_*.py'
python3 -B -m unittest discover -s simulation/tests -p 'test_*.py'
python3 simulation/x500/check_setup.py --static
bash -n controller/tools/build_mavsdk_pi.sh simulation/x500/stop_gazebo.sh
```

Khi sửa FSM/transport, thêm hồi quy cho lỗi thực tế và xác nhận không tự
ARM, không làm mất quyền LAND/DISARM, không nhận nhầm ACK/dữ liệu cũ.
Khi sửa mô phỏng, kiểm tra tài nguyên, motor mapping, world và khả năng
chạy test khi chỉ chép riêng `simulation/`. Smoke test HITL là bài tích
hợp riêng, không ghép vào unittest mặc định.

Sửa tài liệu thuần túy cần kiểm tra liên kết, đường dẫn và cú pháp lệnh;
không cần chạy lại toàn bộ unit test nếu code không thay đổi. Đồng bộ FSM,
sequence/draw.io và hướng dẫn khi thay đổi hành vi. Không ghi số test cố
định mà không kiểm tra lại nếu vừa thêm hoặc xóa test.

## Log và báo cáo kết quả

- Terminal status dùng renderer gọn, giữ NED/GPS position; `status --json`
  và IPC giữ schema đầy đủ. `--check` tiếp tục xuất JSON. Log/terminal dùng
  tiếng Anh ngắn gọn, không đồng nhất ACK với xác nhận thực hiện.
- Flow log trong `observability/flight_log.py` ghi snapshot tối đa 2 Hz,
  host metrics mỗi 5 s, SDK/PX4 text và quan sát waypoint. Callback chỉ
  chẩn đoán, không gửi lệnh bay; lỗi unsubscribe observer không chặn LAND.
  Giữ nguyên ULog PX4 và không giả định Mission progress là waypoint reached.
- Chưa triển khai MQTT debug/config/OTA. Pin chỉ được giám sát/đọc tham số;
  overlays thật/HITL đặt low30%, critical7%, emergency5%, action LAND=2.
  Pi cảnh báo thêm RESERVE_LOW ở 15%, không gọi LAND theo pin. Chưa nạp/
  kiểm chứng trên bo; xem HARDWARE_SETUP.md.

Giữ nguyên ULog gốc. Dùng `controller/tools/analyze_logs.py` để tái lập
số liệu; không sửa `analysis.json` thủ công để khớp kết luận. Phân biệt
sai số theo estimator với vị trí vật lý, và đoạn Offboard với đoạn RTL.

Ghi rõ việc đã sửa, kiểm tra đã chạy, kết quả và phần chưa xác thực.
Phân biệt unit test/mock, kiểm tra model tĩnh, chạy Gazebo/HITL và bay thật.
Không khẳng định lỗi phần cứng đã hết dựa trên test phần mềm.

Không đưa venv, cache, session log, token hoặc ULog lên Git ngoài ý muốn.
Repository công khai `DA1-UAV` có chủ ý lưu bốn ULog tại `logs/2026-10-24/` để tái
lập phân tích trên máy khác; giữ nguyên các file đó và mặc định bỏ qua
ULog phát sinh ở thư mục khác.
Giữ license của model và cập nhật README khi thêm file cần theo dõi.
