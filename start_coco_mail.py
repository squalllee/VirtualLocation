"""在本機互動輸入 Gmail 認證後啟動；不把密碼存進檔案。"""
import getpass
import os

from virtual_location.services.arrival_mail import DEFAULT_EMAIL, validate_email


def main():
    print("CoCo 到站通知：Gmail SMTP 設定（密碼只保留於本次程式記憶體）")
    user = validate_email(input(f"Gmail 寄件帳號 [{DEFAULT_EMAIL}]：").strip() or DEFAULT_EMAIL)
    password = getpass.getpass("Gmail 應用程式密碼（輸入時不顯示）：").replace(" ", "")
    if not password:
        raise SystemExit("未輸入應用程式密碼，尚未啟動。")
    os.environ.update(SMTP_USER=user, SMTP_FROM=user, SMTP_PASSWORD=password,
                      SMTP_HOST="smtp.gmail.com", SMTP_PORT="465")
    try:
        from eel_main import main as start_app
        start_app()
    finally:
        os.environ.pop("SMTP_PASSWORD", None)


if __name__ == "__main__":
    main()
