"""Run directly with Python + Playwright WebKit. Only a temporary, synthetic loopback chat is used."""
from pathlib import Path
import sys
import tempfile
import threading
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import dashboard
from sessionmap.projects import ProjectBook
from sessionmap.store import Store


def run(browser, settings):
    with tempfile.TemporaryDirectory(prefix="monitor-recovery-") as temp, dashboard._listen(0) as server:
        base = Path(temp).resolve()
        project = base / "fixture"
        project.mkdir()
        store = Store(project, base / "codex", base / "claude")
        store.book = ProjectBook(project, directory=base / "prefs")
        store.refresh()
        uid = str(uuid4())
        events = [dict(id="a", title="Bash", kind="command", status="running", detail="Synthetic input"),
                  dict(id="b", title="Tác vụ Claude", kind="agent", status="running"),
                  dict(id="c", title="Read", kind="tool", status="done"),
                  dict(id="d", title="Other", kind="tool", status="error")]
        config = dict(controls=True, fullAccessDefault=True, uploads=False)
        sends, turns = [], []
        fail, history = threading.Event(), threading.Event()
        reason = "Phiên vừa có hoạt động. Monitor sẽ tự kiểm tra lại."

        def dispatch(req):
            op = req["action"]
            if op == "info":
                return dict(config, providers=["claude"], running=[])
            if op == "send":
                sends.append(req)
                turns.append(dict(requestId=req["requestId"], session=uid, provider="claude", text="",
                                  prompt=req["text"], options=req["options"], state="running", updates=4,
                                  toolStarted=True, error="", request=None))
                return dict(job=dict(turns[-1], events=events))
            if op in ("poll", "stop"):
                job = turns[-1]
                assert req["requestId"] == job["requestId"] and req["updates"] == 4
                if op == "stop":
                    job["state"] = "stopped"
                elif fail.is_set():
                    job.update(state="error", error="Không xác nhận được tác vụ nền.")
                return dict(job=job)  # No new events, even on the final poll.
            if op == "history":
                assert req["id"] == uid
                if not history.is_set():
                    return dict(historyLoading=True)
                if reason == "offline":
                    return dict(error="Máy nguồn đang kết nối lại.")
                job = turns[-1]
                return dict(config, provider="claude", session=uid, reason=reason, revision="a" * 24,
                            messages=[dict(role="user", text=job["prompt"])], before=None,
                            recent=dict(events=events, requestId=job["requestId"]))
            return {}

        server.store, server.access, server.chat = store, None, dispatch
        task = threading.Thread(target=server.serve_forever, daemon=True)
        task.start()
        page = browser.new_page(**settings, locale="vi-VN", color_scheme="dark")
        try:
            errors = []
            page.set_default_timeout(8000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#newChat").click()
            entry, action = page.locator("#chatText"), page.locator("#chatAction")
            statuses = page.locator("#chatResults .outStatus")
            check, recover = page.locator("#checkChat"), page.locator("#recoverChat")
            active = ["Đang chạy", "Đang chạy", "Xong", "Lỗi"]
            unknown = ["Chưa rõ kết quả", "Chưa rõ kết quả", "Xong", "Lỗi"]
            entry.fill("Start")
            action.click()
            expect(statuses).to_have_text(active)
            page.locator("#chatResults .outEvent summary").click()
            fail.set()
            expect(statuses).to_have_text(unknown)
            expect(page.locator("#chatResults .outDetail")).to_be_visible()
            expect(entry).to_be_disabled()
            history.set()
            expect(page.locator("#chatLockReason")).to_have_text(reason)
            expect(page.locator("#chatWarning")).to_contain_text("Không xác nhận được tác vụ nền")
            expect(statuses).to_have_text(unknown)
            expect(check).to_be_enabled()
            expect(action).to_be_disabled()
            expect(entry).to_be_disabled()
            assert page.locator("#chatHint").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
            reason = "offline"
            check.click()
            expect(page.locator("#chatLockReason")).to_have_text("Máy nguồn đang kết nối lại.")
            expect(entry).to_be_disabled()
            expect(recover).to_be_visible()
            assert len(sends) == 1

            reason = ""
            check.click()
            expect(entry).to_be_editable()
            expect(entry).to_have_value("")
            expect(check).to_be_hidden()
            expect(recover).to_be_enabled()
            fail.clear()
            history.clear()
            entry.fill("New instruction")
            action.click()
            expect(statuses).to_have_text(active)
            assert len(sends) == 2 and sends[1]["id"] == uid
            assert sends[1]["requestId"] != sends[0]["requestId"] and sends[1]["text"] == "New instruction"
            action.click()  # Stop, with the tool still unresolved.
            expect(statuses).to_have_text(unknown)
            reason = "Phiên đã lưu trữ."
            history.set()
            expect(page.locator("#chatLockReason")).to_have_text(reason)
            page.locator("#reloadChat").click()  # Discard only the draft.
            expect(page.locator("#chatWarning")).to_have_text(reason)
            expect(recover).to_be_hidden()
            expect(entry).to_be_disabled()
            expect(action).to_be_disabled()
            expect(statuses).to_have_text(unknown)
            assert len(sends) == 2 and not errors, errors
            print("PASS", page.viewport_size, "running, failed, recheck, stopped and read-only", flush=True)
        finally:
            page.close()
            server.shutdown()
            task.join()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        engine = playwright.webkit.launch()
        try:
            run(engine, playwright.devices["iPhone 15"])
            run(engine, {"viewport": {"width": 1350, "height": 860}})
        finally:
            engine.close()
