# AutoAI Monitor

Xem **token, thời gian xử lý và đường gọi giữa Codex với Claude Code** theo từng project. Dashboard đọc log trên máy của bạn. Bạn có thể bật Chat để tiếp tục phiên, đọc mã nguồn và gửi tệp cho Agent.

## Chạy ngay bằng npx

Mở terminal tại thư mục project rồi chạy một lệnh.

```sh
npx -y github:cuongnguyengit/autoai-monitor#v1.1.0
```

Cần Node.js 18+ có npx, Git và Python 3.11+. Lệnh tải Monitor từ GitHub rồi mở trình duyệt. Giữ terminal mở và nhấn `Ctrl+C` để dừng. Monitor không tạo file cấu hình trong project.

Để dùng **Chat và gửi ảnh, PDF, Word, Excel**, cài và đăng nhập Codex CLI hoặc Claude Code trên máy đó. Từ thư mục dự án tin cậy, chạy lệnh này thay cho lệnh trên.

```sh
npx -y github:cuongnguyengit/autoai-monitor#v1.1.0 --chat --setup-uploads
```

Lần đầu, `--setup-uploads` dùng pip tải các bộ đọc tệp vào `~/.autoai-monitor/readers/`. Không cài thư viện vào project hay Python hệ thống. Lần sau có thể bỏ `--setup-uploads`. Nếu có nhiều Python, đặt biến môi trường `AUTOAI_MONITOR_PYTHON` thành đường dẫn tuyệt đối đến trình thông dịch bạn muốn dùng.

![Bản đồ một phiên Codex gọi Claude, agent review và các công cụ](docs/dashboard.png)

*Ảnh minh họa dùng dữ liệu giả lập.*

## Cài bằng apt trên Ubuntu và Debian

Cần bản phân phối có Python 3.11+ trong kho phần mềm, ví dụ Ubuntu 24.04 hoặc Debian 12. Tải [gói .deb mới nhất](https://github.com/cuongnguyengit/autoai-monitor/releases/latest/download/autoai-monitor.deb) rồi cài bằng apt. Cách này không cần Node.js.

```sh
curl -fLO https://github.com/cuongnguyengit/autoai-monitor/releases/latest/download/autoai-monitor.deb
sudo apt install ./autoai-monitor.deb
```

Sau đó, tại bất kỳ project nào, chạy bằng tài khoản thường để đọc đúng log của bạn.

```sh
autoai-monitor
```

Để dùng Chat với các bộ đọc tệp, cài thêm pip. Chạy Monitor bằng tài khoản thường.

```sh
sudo apt install python3-pip
autoai-monitor --chat --setup-uploads
```

Để cập nhật, tải và cài lại gói mới. Để gỡ, chạy `sudo apt remove autoai-monitor`. Gói cài trực tiếp từ GitHub Releases, không thêm nguồn vào apt.

## Bản một tệp cho Windows, macOS và Linux

Tải [autoai-monitor.pyz](https://github.com/cuongnguyengit/autoai-monitor/releases/latest/download/autoai-monitor.pyz). Chỉ cần Python 3.11+ cho dashboard. Tại thư mục dự án, thay đường dẫn bên dưới bằng vị trí tệp đã tải.

```powershell
python "$HOME\Downloads\autoai-monitor.pyz" --install .
python tools/autoai-monitor.pyz --chat --setup-uploads
```

Trên Windows, nhấp đúp `Open-AutoAI-Monitor.cmd` để mở riêng dashboard. Trên macOS và Linux có thể dùng `python3` thay cho `python`. Muốn chạy trực tiếp mà không chép tệp vào dự án, thay `--install .` bằng `--chat` hoặc `--check`. Để gỡ, chỉ xóa `Open-AutoAI-Monitor.cmd` và `tools/autoai-monitor.pyz` đã cài.

Nếu dự án đã có tệp cũ `AutoAI-Monitor.cmd`, Windows có thể ưu tiên nó khi gọi npx. Trong trường hợp đó, chạy `python tools/autoai-monitor.pyz --chat` sau khi cập nhật tệp .pyz.

## Cách dùng

- **Chọn phiên** theo tiêu đề, ID, agent hoặc model. Tìm tiếng Việt có dấu hoặc không dấu.
- **Projects** nhóm và ghim phiên. Có thể ghim dự án, phân biệt phiên gốc với Agent con, chọn nhiều phiên để chuyển nhóm, gắn hoặc gỡ phiên cha. Liên kết thủ công không sửa lịch sử CLI.
- **Bản đồ** có thể mở rộng, thu phóng, di chuyển và chọn từng nút để xem chi tiết. Giao diện hỗ trợ nền sáng và tối.
- **Chọn biểu tượng mắt xích** để xem phiên gọi chéo giữa hai CLI. Trong dòng thời gian, chọn **Agent / CLI** để xem từng lần gọi.
- **Chọn nút trên bản đồ** để xem token, công cụ, lỗi và thời lượng riêng của từng nhánh. Thời lượng tổng chỉ tính một lần các khoảng xử lý chồng nhau.
- **Kiểm tra dữ liệu thiếu** khi thấy dấu `—` hoặc “Chưa nối ID”. Lệnh không lưu phiên đích có thể chỉ có thời gian gọi. Không suy ra token của phiên đó từ thời lượng.
- **Chạy nhiều project** bằng cách mở một terminal cho mỗi project. Monitor thử cổng 8765 rồi tự chọn cổng trống. Tổng ngày, tuần và tháng dùng giờ Việt Nam (UTC+7).

| Tùy chọn | Tác dụng |
| --- | --- |
| `--root DIR` | Chọn thư mục project thay cho thư mục hiện tại. |
| `--chat` | Bật Chat cho một dự án. Mặc định tắt. |
| `--setup-uploads` | Cài bộ đọc tài liệu và ảnh cho Python đang dùng. Nếu chạy riêng, lệnh cài xong sẽ thoát. |
| `--claude-terminal` | Chỉ khi dùng CC Auto trên Windows, kết hợp với `--chat`. |
| `--check` | In số phiên, token và lỗi đọc rồi thoát. |
| `--no-open` | In địa chỉ dashboard và giữ máy chủ chạy, không tự mở trình duyệt. |
| `--port 8770` | Chọn cổng cố định để lưu dấu trang. |
| `--codex-home DIR`, `--claude-home DIR` | Chọn thư mục cấu hình tương ứng với CLI đang dùng. |

Với npx, thêm tùy chọn ở cuối lệnh, ví dụ `npx -y github:cuongnguyengit/autoai-monitor --check`.

## Dữ liệu trên máy

Monitor chỉ lắng nghe trên `127.0.0.1`. Không cần API key, hook hay tài khoản dịch vụ giám sát. Không có chức năng đồng bộ ra máy chủ khác. Nếu dùng máy chung, lưu ý rằng ứng dụng khác trên cùng máy cũng có thể truy cập địa chỉ cục bộ khi Monitor đang chạy.

Monitor đọc `CODEX_HOME` (mặc định `~/.codex`) và `CLAUDE_CONFIG_DIR` (mặc định `~/.claude`). Project được nhận diện theo thư mục làm việc trong log. Phiên ngoài project chỉ xuất hiện khi được liên kết bằng ID. Nếu chưa thấy dữ liệu, hãy thử `--check` và kiểm tra xem CLI có lưu phiên trong project đó hay không.

Dashboard hiển thị tiêu đề, ID, tên công cụ và số liệu. Tên tự đặt trên dashboard chỉ lưu trong trình duyệt đó. Tùy chỉnh dự án lưu trong `~/.autoai-monitor/projects/`. Bản phát hành cục bộ không cấu hình Tailscale, homelab hay Open Artifacts.

## Chat và quyền truy cập

- Chỉ bật Chat trên máy riêng cho dự án tin cậy. Trình duyệt được đọc hội thoại, mở tệp và yêu cầu chạy CLI khi Chat bật. Mỗi lượt gửi dùng hạn mức của tài khoản CLI và có thể được lưu trong lịch sử. Đợi lượt chạy trong terminal hoặc IDE kết thúc trước khi tiếp tục phiên từ Monitor.
- Mặc định **Chỉ đọc**. Chọn model, mức suy luận và quyền theo khả năng của CLI. Kiểm tra kỹ yêu cầu duyệt. **Toàn quyền** cần OTP thiết lập trực tiếp trên Windows và có thể cho Agent chạy lệnh ngoài dự án. Chỉ bật khi hiểu rõ tác động.
- Bấm **+** để chọn tệp, kéo thả hoặc dán ảnh. Gõ `@` để chọn mã nguồn trong dự án. Mỗi tin nhận tối đa 8 tệp từ thiết bị, 25 MiB mỗi tệp và 40 MiB tổng cộng. Tệp tải tạm vào RAM khi chọn. Agent nhận nội dung khi gửi. Bỏ tệp, gửi thành công hoặc để tệp chờ không hoạt động 2 giờ sẽ giải phóng bản tạm.
- Ảnh và HEIC được chuyển thành ảnh tối đa 2048 px mỗi chiều. PDF lấy chữ tối đa 100 trang đầu và gửi tối đa 4 trang quét dạng ảnh. Word, Excel, PowerPoint dùng văn bản và giá trị đã lưu. ZIP chỉ đọc tối đa 64 tệp văn bản và mã nguồn phù hợp. Giới hạn văn bản trích xuất là 64 KiB mỗi tệp và 160 KiB mỗi tin. Kiểm tra dữ liệu riêng tư trước khi gửi.
- Các bộ đọc đã kiểm thử trên Windows x64 và Ubuntu 24.04 x64. Nếu pip không tìm được bản phù hợp cho nền tảng của bạn, vẫn có thể dùng dashboard, Chat văn bản và tệp mã nguồn mà không có `--setup-uploads`.

## Chạy từ mã nguồn

```sh
python3 -I -S -X utf8 run_monitor.py --root /path/to/project
python3 -B -I -S -X utf8 -m unittest discover -s tests
```

Trên Windows, dùng `python` thay cho `python3`. Chạy `python3 scripts/build_deb.py` và `python3 scripts/build_pyz.py` để tạo các gói trong `dist/`. Dùng `npm pack` để đóng gói cho npm. Gói npx được phân phối qua GitHub.

Thư viện vẽ sơ đồ có [giấy phép Mermaid](sessionmap/web/mermaid-license.txt) và thông báo đi kèm bản phân phối. Mã QR dùng [QR Code generator của Project Nayuki](sessionmap/_qrcodegen.py).
