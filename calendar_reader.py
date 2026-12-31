"""Read primary-calendar availability only. Authorization runs outside Telegram."""
import asyncio
import os
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from tasks import VIETNAM

SCOPE = "https://www.googleapis.com/auth/calendar.freebusy"
TOKEN = "calendar-token.json"
HELP = "Chạy python calendar_reader.py trên máy chạy Karen để cấp quyền. Đừng gửi mã hay tệp vào chat."
LOCAL = "Có thể thêm “chỉ lịch nội bộ” vào cuối yêu cầu."


def authorize():
    from google_auth_oauthlib.flow import InstalledAppFlow

    folder = Path(__file__).resolve().parent / "data"
    folder.mkdir(mode=0o700, exist_ok=True)
    flow = InstalledAppFlow.from_client_secrets_file(
        str(folder / "calendar-client.json"), [SCOPE], autogenerate_code_verifier=True)
    credentials = flow.run_local_server(host="127.0.0.1", port=0, prompt="consent",
                                        authorization_prompt_message=None, timeout_seconds=180)
    if not credentials.refresh_token:
        raise ValueError
    with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode="w") as temp:
        temp.write(credentials.to_json())
    os.replace(temp.name, folder / TOKEN)


def query(token, start, end):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import AuthorizedSession

    credentials = Credentials.from_authorized_user_file(str(token), [SCOPE])
    with AuthorizedSession(credentials, refresh_timeout=10) as session:
        response = session.post("https://www.googleapis.com/calendar/v3/freeBusy", timeout=10,
                                json={"timeMin": start.isoformat(), "timeMax": end.isoformat(),
                                      "items": [{"id": "primary"}]})
        response.raise_for_status()
        return response.json()["calendars"]["primary"]


class Reader:
    def __init__(self, token, provider=query):
        self.token = token
        self.provider = provider

    @property
    def connected(self):
        return self.token.is_file()

    async def busy_between(self, start, end):
        try:
            data = await asyncio.wait_for(asyncio.to_thread(self.provider, self.token, start, end), 25)
            if data.get("errors") or not isinstance(data["busy"], list):
                raise ValueError
            busy = []
            for item in data["busy"]:
                a, b = (datetime.fromisoformat(item[key]) for key in ("start", "end"))
                if not a.tzinfo or not b.tzinfo or a >= b:
                    raise ValueError
                busy.append((a.astimezone(VIETNAM), b.astimezone(VIETNAM)))
            return busy
        except Exception:
            raise ValueError("Em chưa đọc được lịch Google. Kiểm tra mạng hoặc cấp quyền lại. " + LOCAL) from None


def intent(text):
    text = text.rstrip("?")
    if re.fullmatch(r"(?:ngắt kết nối|ngắt|gỡ kết nối) (?:với )?(?:lịch google|google calendar)", text):
        return "calendar", "disconnect"
    if re.fullmatch(r"(?:cập nhật|làm mới|kiểm tra) (?:lịch google|google calendar)", text):
        return "calendar", "refresh"
    if re.fullmatch(r"(?:(?:kết nối|xem|trạng thái) )?(?:lịch google|google calendar)(?: đã kết nối chưa)?", text):
        return "calendar", ""


async def manage(reader, args, now, private):
    if args == "disconnect":
        try:
            reader.token.unlink(missing_ok=True)
        except OSError:
            raise ValueError("Em chưa xóa được token trên máy. Hãy kiểm tra quyền truy cập.") from None
        return "Em đã ngắt kết nối lịch Google và xóa token trên máy."
    if args not in ("", "refresh"):
        raise ValueError("Thử “Cập nhật lịch Google” hoặc “Ngắt kết nối lịch Google”.")
    if not reader.connected:
        return "Em chỉ dùng lịch nội bộ. " + HELP
    if private:
        raise ValueError("Chế độ riêng tư đang chặn lịch Google. " + LOCAL)
    if args == "refresh":
        await reader.busy_between(now, now + timedelta(days=1))
        return "Em vừa kiểm tra được lịch Google. Em sẽ đọc lại giờ bận mỗi khi xếp lịch."
    return "Đã lưu kết nối lịch Google. Nói “Cập nhật lịch Google” để kiểm tra hoặc “Ngắt kết nối lịch Google”."


if __name__ == "__main__":
    import logging
    logging.disable(logging.CRITICAL)
    try:
        authorize()
    except Exception:
        raise SystemExit("Không thể cấp quyền. Kiểm tra data/calendar-client.json và tài khoản thử nghiệm.") from None
    print("Đã kết nối. Hãy nhắn Karen “Cập nhật lịch Google”.")
