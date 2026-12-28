# AutoAI Monitor

Xem **token, thời gian xử lý và đường gọi giữa Codex với Claude Code** theo từng project. Dashboard đọc log trên máy của bạn. Bạn có thể bật Chat để tiếp tục phiên, đọc mã nguồn và gửi tệp cho Agent.

## Cài Chat, bộ đọc tệp và Open Artifacts

Trong thư mục dự án tin cậy, dùng Python 3.11+ có pip, Node.js 22.18+ có npm và npx, Git và CLI đã đăng nhập. Nếu đang chạy bản cũ, hãy dừng Monitor rồi chạy lệnh sau tại thư mục gốc.

```sh
npx -y github:cuongnguyengit/autoai-monitor#v1.4.4 --setup --chat
```

Các lần sau chỉ cần `--chat`. Dùng `--setup-artifacts --chat` nếu đã cài bộ đọc. Với bản apt hoặc Python, thay phần trước các tùy chọn bằng `autoai-monitor` hoặc `python tools/autoai-monitor.pyz`. Trên Linux, chạy lệnh thiết lập bằng tài khoản thường.

### Tiếp tục phiên và chọn quyền mặc định

Trong **Toàn quyền**, Claude có thể gọi Agent con và nhận kết quả tác vụ nền. Khi bạn yêu cầu Codex, Monitor hướng dẫn Claude dùng lệnh Codex trên máy nguồn vì chế độ an toàn không nạp Agent của plugin. Nếu công cụ đã bắt đầu chạy rồi lượt chat bị dừng, hãy kiểm tra **Hoạt động** trước khi bấm **Lấy lại bản nháp**. Nút này chỉ điền lại ô soạn. Nó không gửi tin hay hoàn tác thao tác đã chạy.

Với lệnh chạy lâu, Chat chờ kết quả của lệnh và nhận tín hiệu tiến độ từ Claude Code. Nếu lượt kết thúc mà công cụ chưa trả kết quả, thẻ sẽ ghi **Chưa rõ kết quả**. Nếu phiên đang bận, bấm **Kiểm tra lại** để kiểm tra trạng thái mà vẫn giữ bản nháp.

Nếu Windows dùng CC Auto, thêm `--claude-terminal` khi chạy `--chat`. Với chế độ `native_fork` của CC Auto, Monitor chọn tự động cho phiên mới. Khi nhắn tiếp, Monitor hỏi CC Auto hồ sơ nào khớp tài khoản và tổ chức gốc của phiên rồi dùng hồ sơ đó. Nếu không xác nhận được, Monitor dừng trước khi gửi và giữ bản nháp. Monitor không tự chuyển lịch sử sang tài khoản khác hay tạo bản sao như tính năng của VS Code.

Đợi lượt đang chạy kết thúc rồi dừng Monitor cũ. Tại thư mục dự án, chạy `npx -y github:cuongnguyengit/autoai-monitor#v1.4.4 --chat` hoặc cập nhật [gói apt](#cài-bằng-apt-trên-ubuntu-và-debian) rồi chạy `autoai-monitor --chat`. Mở lại phiên và kiểm tra lịch sử trước khi gửi bản nháp. Monitor không tự gửi lại. Khởi động lại Chat kết thúc các lần xác thực OTP tạm thời.

Monitor kiểm tra hoạt động gần đây khi lịch sử ghi phiên chưa kết thúc. Nếu Agent vẫn đang xử lý, hãy chờ lượt đó xong. Khi Codex Desktop giữ quyền ghi phiên gốc ở chế độ Toàn quyền mặc định, bạn có thể chọn **Tiếp tục ở nhánh mới**. Thao tác này tạo một phiên Codex riêng có ngữ cảnh cũ và gửi bản nháp đến đó. Để tiếp tục đúng phiên gốc, hãy để ứng dụng đang giữ phiên nhả quyền ghi rồi mở lại phiên trong Monitor.

**Chỉ bật Toàn quyền mặc định trên máy và dự án tin cậy.** Bản cài mới bắt đầu ở **Chỉ đọc** và yêu cầu OTP khi mở Toàn quyền. Để bỏ OTP cho Chat, chạy một lần ngay trên máy nguồn trong thư mục dự án bằng tài khoản chạy Monitor.

```sh
npx -y github:cuongnguyengit/autoai-monitor#v1.4.4 --chat --default-permission full
```

Với gói apt, chạy `autoai-monitor --chat --default-permission full`. Lựa chọn được lưu theo tài khoản và đường dẫn dự án. Lần sau chỉ cần `--chat`. Mọi phiên Chat của dự án, cả mới và cũ, mở ở **Toàn quyền**. Bạn có thể chọn quyền thấp hơn trong từng phiên. Để khôi phục **Chỉ đọc** và yêu cầu OTP, dừng Monitor khi rảnh rồi chạy lại với `--chat --default-permission read`.

Bất kỳ ai truy cập được Chat đều có thể cho Agent chạy lệnh, truy cập mạng, sửa hoặc xóa tệp cả ngoài dự án bằng quyền của tài khoản máy nguồn mà không cần xác nhận thêm. Chính sách bắt buộc của CLI vẫn áp dụng. Codex ghi vào phiên và có thể lưu thiết lập quyền của lượt khi mở lại ở ứng dụng khác. Với Toàn quyền cấp qua OTP, Codex vẫn dùng nhánh tạm. Mở khóa thư mục bị chặn trong trình xem tệp vẫn cần OTP riêng.

### OTP trên Ubuntu và Windows

Dừng Monitor cũ, mở terminal tại thư mục gốc của dự án rồi chạy bằng **cùng tài khoản** dùng cho Chat. Với npx, dùng lệnh sau.

```sh
npx -y github:cuongnguyengit/autoai-monitor#v1.4.4 --setup-otp --chat
```

Trên Ubuntu Desktop, nếu muốn dùng cửa sổ QR, cài `sudo apt install python3-tk`. Nếu dùng gói apt của Monitor, có thể cập nhật và thiết lập như sau.

```sh
curl -fL https://github.com/cuongnguyengit/autoai-monitor/releases/download/v1.4.4/autoai-monitor.deb -o /tmp/autoai-monitor.deb
sudo apt install /tmp/autoai-monitor.deb python3-tk
autoai-monitor --setup-otp --chat
```

- **Có giao diện đồ họa** · Bấm **Tạo mã QR** trong cửa sổ trên máy nguồn. Khi Chat đang chạy, bạn cũng có thể bấm **Thiết lập OTP** cạnh **Phiên mới** hoặc **OTP** trên thanh Chat, rồi chọn **Mở cửa sổ thiết lập**. Windows cần Python có Tcl/Tk.
- **Linux không có màn hình hoặc thiếu Tk** · Chạy lệnh có `--setup-otp` trong terminal riêng, tối thiểu 50 cột × 24 dòng. QR hiện trực tiếp tại đó. Tránh chia sẻ, ghi hình hoặc ghi log terminal vì mã chứa khóa bí mật. Trình thiết lập từ chối chuyển hướng đầu vào hoặc đầu ra.
- **Xác nhận** · Dùng ứng dụng xác thực quét QR và nhập 6 số vào cửa sổ hoặc terminal vừa mở. Đợi mã kế tiếp rồi chọn **Toàn quyền** trong Chat. Chọn **Một lượt** (dùng trong 5 phút), **4 giờ**, **6 giờ** hoặc **8 giờ** rồi nhập mã mới. Thời hạn tính từ lúc xác thực. Thao tác này chưa gửi tin nhắn. Bấm **Khóa ngay** để kết thúc sớm.

Mỗi dự án có khóa riêng. Trình thiết lập giữ nguyên khóa đã có. QR được tạo ngoại tuyến trên máy nguồn và không truyền qua trình duyệt. Windows dùng DPAPI. Linux lưu khóa trong cơ sở dữ liệu quyền `0600` bên dưới `${XDG_STATE_HOME:-~/.local/state}/autoai-monitor/otp/` (thư mục `0700`). Khóa trên Linux không được mã hóa riêng. Tiến trình cùng tài khoản hoặc root có thể đọc khóa. Không chạy Monitor bằng sudo. macOS chưa hỗ trợ OTP.

### Open Artifacts cho Codex và Claude Code

- Trình cài dùng npm với phiên bản và mã toàn vẹn đã ghim cho `@openartifactsai/cli@0.28.6`. Thư viện riêng theo dự án, bộ chạy và cấu hình cổng nằm trong `~/.autoai-monitor/artifacts/`. Không cần giữ thư mục tạm npx.
- Cả `.agents/skills/artifact/` và `.claude/skills/artifact/` nhận cùng skill. Trình cài thêm MCP `open-artifacts` vào `.codex/config.toml` và `.mcp.json`, giữ các máy chủ khác, sao lưu tệp sắp thay đổi dưới thư mục người dùng và dừng nếu phát hiện cấu hình trùng tên khác. Kiểm tra các đường dẫn tuyệt đối của máy trước khi chia sẻ cấu hình qua Git.
- Mở lại hai CLI ở gốc dự án. [Codex cần dự án được tin cậy](https://learn.chatgpt.com/docs/extend/mcp?surface=cli). Claude Code có thể yêu cầu duyệt máy chủ của dự án. Chỉ xác nhận nếu bạn tin cậy dự án. Kiểm tra bằng `codex mcp get open-artifacts` và `claude mcp get open-artifacts`.
- Trong Codex, gõ `$artifact`. Trong Claude Code, gõ `/artifact`. Trong Monitor, bấm **Artifacts** hoặc chọn quyền **Cho sửa** rồi bắt đầu yêu cầu bằng `/artifact` tại phiên ở gốc dự án. Ví dụ, `/artifact Tạo một trang tổng hợp các mốc phát hành`. Khi Claude chạy trong chế độ an toàn của Monitor, lệnh gọi công cụ cục bộ vẫn qua quy trình duyệt.
- Sửa Page và xem trước ngay trong Monitor. Với Docs, bấm **Sửa trong Docs** để vào trình soạn thảo gốc. Mở thư viện đầy đủ để dùng các loại khác. Các tệp mặc định nằm trong `artifacts/` của dự án. Không xóa thư mục này khi cập nhật. Bản local không có dịch vụ chuyển bình luận vào phiên đang chạy trên homelab.

## Chạy riêng dashboard bằng npx

Mở terminal tại thư mục project rồi chạy một lệnh.

```sh
npx -y github:cuongnguyengit/autoai-monitor#v1.4.4
```

Cần Node.js 18+ có npx, Git và Python 3.11+. Lệnh tải Monitor từ GitHub rồi mở trình duyệt. Giữ terminal mở và nhấn `Ctrl+C` để dừng. Chế độ dashboard này không tạo tệp cấu hình trong dự án.

Để dùng **Chat và gửi ảnh, PDF, Word, Excel**, cài và đăng nhập Codex CLI hoặc Claude Code trên máy đó. Từ thư mục dự án tin cậy, chạy lệnh này thay cho lệnh trên.

```sh
npx -y github:cuongnguyengit/autoai-monitor#v1.4.4 --chat --setup-uploads
```

Lần đầu, `--setup-uploads` dùng pip tải các bộ đọc tệp vào `~/.autoai-monitor/readers/`. Không cài thư viện vào project hay Python hệ thống. Lần sau có thể bỏ `--setup-uploads`. Nếu có nhiều Python, đặt biến môi trường `AUTOAI_MONITOR_PYTHON` thành đường dẫn tuyệt đối đến trình thông dịch bạn muốn dùng.

![Bản đồ một phiên Codex gọi Claude, agent review và các công cụ](docs/dashboard.png)

*Ảnh minh họa dùng dữ liệu giả lập.*

## Cài bằng apt trên Ubuntu và Debian

Cần bản phân phối có Python 3.11+ trong kho phần mềm, ví dụ Ubuntu 24.04 hoặc Debian 12. Tải [gói .deb mới nhất](https://github.com/cuongnguyengit/autoai-monitor/releases/latest/download/autoai-monitor.deb) rồi cài bằng apt. Dashboard và Chat cơ bản qua apt không cần Node.js.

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
- Với skill `claude-coworker`, Monitor lấy mã phiên Claude từ kết quả `cc_cowork.py ask`. Nếu Codex tạo phiên rồi gọi lại bằng `--resume`, chọn đường nối để xem cả hai lượt. Khi chạy `--detach`, hãy lấy kết quả bằng `cc_cowork.py job <mã việc> --wait 600` trong cùng phiên Codex.
- **Chọn nút trên bản đồ** để xem token, công cụ, lỗi và thời lượng riêng của từng nhánh. Thời lượng tổng chỉ tính một lần các khoảng xử lý chồng nhau.
- **Kiểm tra dữ liệu thiếu** khi thấy dấu `—` hoặc “Chưa nối ID”. Lệnh không lưu phiên đích có thể chỉ có thời gian gọi. Không suy ra token của phiên đó từ thời lượng.
- **Chạy nhiều project** bằng cách mở một terminal cho mỗi project. Monitor thử cổng 8765 rồi tự chọn cổng trống. Tổng ngày, tuần và tháng dùng giờ Việt Nam (UTC+7).

| Tùy chọn | Tác dụng |
| --- | --- |
| `--root DIR` | Chọn thư mục project thay cho thư mục hiện tại. |
| `--chat` | Bật Chat cho một dự án. Mặc định tắt. |
| `--default-permission full` hoặc `--default-permission read` | Lưu quyền Chat mặc định của dự án trên máy nguồn. Dùng cùng `--chat` để khởi chạy ngay. |
| `--setup` | Cài bộ đọc tệp và Open Artifacts cho cả hai CLI. Thêm `--chat` để mở Monitor sau khi cài. |
| `--setup-otp` | Thiết lập OTP của dự án trên Windows hoặc Linux. |
| `--setup-artifacts` | Cài Open Artifacts, skill và MCP cho dự án hiện tại. |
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

Dashboard hiển thị tiêu đề, ID, tên công cụ và số liệu. Tên tự đặt trên dashboard chỉ lưu trong trình duyệt đó. Tùy chỉnh dự án lưu trong `~/.autoai-monitor/projects/`. Bản phát hành cục bộ không cấu hình Tailscale hay homelab. Open Artifacts chạy trên máy của bạn khi cài riêng hoặc dùng `--setup`.

## Chat và quyền truy cập

- Chỉ bật Chat trên máy riêng cho dự án tin cậy. Trình duyệt được đọc hội thoại, mở tệp và yêu cầu chạy CLI khi Chat bật. Mỗi lượt gửi dùng hạn mức của tài khoản CLI và có thể được lưu trong lịch sử. Đợi lượt chạy trong terminal hoặc IDE kết thúc trước khi tiếp tục phiên từ Monitor.
- Mặc định **Chỉ đọc**. Chọn model, mức suy luận và quyền theo khả năng của CLI. Kiểm tra kỹ yêu cầu duyệt. **Toàn quyền** có thể cho Agent chạy lệnh ngoài dự án. Cần OTP trên Windows hoặc Linux trừ khi máy nguồn đã bật `--default-permission full`. Chỉ bật khi hiểu rõ tác động.
- Bấm **+** để chọn tệp, kéo thả hoặc dán ảnh. Gõ `@` để chọn mã nguồn trong dự án. Mỗi tin nhận tối đa 8 tệp từ thiết bị, 25 MiB mỗi tệp và 40 MiB tổng cộng. Tệp tải tạm vào RAM khi chọn. Agent nhận nội dung khi gửi. Bỏ tệp, gửi thành công hoặc để tệp chờ không hoạt động 2 giờ sẽ giải phóng bản tạm.
- Ảnh và HEIC được chuyển thành ảnh tối đa 2048 px mỗi chiều. PDF lấy chữ tối đa 100 trang đầu và gửi tối đa 4 trang quét dạng ảnh. Word, Excel, PowerPoint dùng văn bản và giá trị đã lưu. ZIP chỉ đọc tối đa 64 tệp văn bản và mã nguồn phù hợp. Giới hạn văn bản trích xuất là 64 KiB mỗi tệp và 160 KiB mỗi tin. Kiểm tra dữ liệu riêng tư trước khi gửi.
- Các bộ đọc đã kiểm thử trên Windows x64 và Ubuntu 24.04 x64. Nếu pip không tìm được bản phù hợp cho nền tảng của bạn, vẫn có thể dùng dashboard, Chat văn bản và tệp mã nguồn mà không có `--setup-uploads`.

## Chạy từ mã nguồn

```sh
python3 -I -S -X utf8 run_monitor.py --root /path/to/project
python3 -B -I -S -X utf8 -m unittest discover -s tests
```

Trên Windows, dùng `python` thay cho `python3`. Chạy `python3 scripts/build_deb.py` và `python3 scripts/build_pyz.py` để tạo các gói trong `dist/`. Dùng `npm pack` để đóng gói cho npm. Gói npx được phân phối qua GitHub. [Giấy phép các thư viện dùng cho trình soạn thảo](sessionmap/web/artifact-editor-license.txt) được đóng kèm bản phát hành.

Thư viện vẽ sơ đồ có [giấy phép Mermaid](sessionmap/web/mermaid-license.txt) và thông báo đi kèm bản phân phối. Mã QR dùng [QR Code generator của Project Nayuki](sessionmap/_qrcodegen.py).
