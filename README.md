# AutoAI Monitor

Xem **token, thời gian xử lý và đường gọi giữa Codex với Claude Code** theo từng project. Dashboard chạy trên máy của bạn và đọc log CLI đã có.

## Chạy ngay bằng npx

Mở terminal tại thư mục project rồi chạy một lệnh.

```sh
npx -y github:cuongnguyengit/autoai-monitor
```

Cần Node.js 18+ có npx, Git và Python 3.11+. Lệnh tải Monitor từ GitHub rồi mở trình duyệt. Giữ terminal mở và nhấn `Ctrl+C` để dừng. Monitor không tạo file cấu hình trong project.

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

Để cập nhật, tải và cài lại gói mới. Để gỡ, chạy `sudo apt remove autoai-monitor`. Gói cài trực tiếp từ GitHub Releases, không thêm nguồn vào apt.

## Cách dùng

- **Chọn phiên** theo tiêu đề, ID, agent hoặc model. Tìm tiếng Việt có dấu hoặc không dấu.
- **Chọn biểu tượng mắt xích** để xem phiên gọi chéo giữa hai CLI. Trong dòng thời gian, chọn **Agent / CLI** để xem từng lần gọi.
- **Chọn nút trên bản đồ** để xem token, công cụ, lỗi và thời lượng riêng của từng nhánh. Thời lượng tổng chỉ tính một lần các khoảng xử lý chồng nhau.
- **Kiểm tra dữ liệu thiếu** khi thấy dấu `—` hoặc “Chưa nối ID”. Lệnh không lưu phiên đích có thể chỉ có thời gian gọi. Không suy ra token của phiên đó từ thời lượng.
- **Chạy nhiều project** bằng cách mở một terminal cho mỗi project. Monitor thử cổng 8765 rồi tự chọn cổng trống. Tổng ngày, tuần và tháng dùng giờ Việt Nam (UTC+7).

| Tùy chọn | Tác dụng |
| --- | --- |
| `--root DIR` | Chọn thư mục project thay cho thư mục hiện tại. |
| `--check` | In số phiên, token và lỗi đọc rồi thoát. |
| `--no-open` | In địa chỉ dashboard và giữ máy chủ chạy, không tự mở trình duyệt. |
| `--port 8770` | Chọn cổng cố định để lưu dấu trang. |
| `--codex-home DIR`, `--claude-home DIR` | Chọn thư mục cấu hình tương ứng với CLI đang dùng. |

Với npx, thêm tùy chọn ở cuối lệnh, ví dụ `npx -y github:cuongnguyengit/autoai-monitor --check`.

## Dữ liệu trên máy

Monitor chỉ lắng nghe trên `127.0.0.1`. Không cần API key, hook hay tài khoản dịch vụ giám sát. Không có chức năng đồng bộ ra máy chủ khác. Nếu dùng máy chung, lưu ý rằng ứng dụng khác trên cùng máy cũng có thể truy cập địa chỉ cục bộ khi Monitor đang chạy.

Monitor đọc `CODEX_HOME` (mặc định `~/.codex`) và `CLAUDE_CONFIG_DIR` (mặc định `~/.claude`). Project được nhận diện theo thư mục làm việc trong log. Phiên ngoài project chỉ xuất hiện khi được liên kết bằng ID. Nếu chưa thấy dữ liệu, hãy thử `--check` và kiểm tra xem CLI có lưu phiên trong project đó hay không.

Trình duyệt nhận tiêu đề, ID, tên công cụ và số liệu. Nội dung prompt, đối số lệnh và kết quả thô không nằm trong phản hồi API. Tên tự đặt trên dashboard chỉ lưu trong trình duyệt đó.

## Chạy từ mã nguồn

```sh
python3 -I -S -X utf8 run_monitor.py --root /path/to/project
python3 -B -I -S -X utf8 -m unittest discover -s tests
```

Trên Windows, dùng `python` thay cho `python3`. Để tạo gói Debian từ mã nguồn, chạy `bash scripts/build-deb.sh` trên máy có `dpkg-deb`. Kết quả nằm ở `dist/autoai-monitor.deb`.
