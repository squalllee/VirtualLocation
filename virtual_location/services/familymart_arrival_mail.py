"""全家到站通知：背景寄送，未設定 SMTP 時略過；不記錄密碼。"""
import os, re, smtplib, ssl, threading, queue
from email.message import EmailMessage
from datetime import datetime
from zoneinfo import ZoneInfo
DEFAULT_EMAIL='javamagic@gmail.com'
def validate_email(value):
    value=str(value).strip()
    if not re.fullmatch(r'[^\s@<>\r\n]+@[^\s@<>\r\n]+\.[^\s@<>\r\n]+',value): raise ValueError('請輸入有效 email')
    return value
class FamilyMartArrivalMailer:
    def __init__(self,demo=False):
        self.demo=demo; self.status='模擬模式不寄信' if demo else '尚未設定 SMTP'; self.q=queue.Queue()
        self.thread=threading.Thread(target=self._run,daemon=True); self.thread.start()
    def notify(self,stop,email,next_number):
        if self.demo or not os.getenv('SMTP_USER') or not os.getenv('SMTP_PASSWORD'): return
        self.status='通知已排隊'; self.q.put((stop,email,next_number))
    def _run(self):
        while True:
            item=self.q.get()
            if item is None: return
            stop,email,nxt=item
            try:
                msg=EmailMessage();msg['From']=os.getenv('SMTP_FROM') or os.environ['SMTP_USER'];msg['To']=email;msg['Subject']=f'已抵達 全家 第 {stop.number} 站：{stop.name}'
                msg.set_content(f'{stop.name}\n{stop.address}\n臺灣時間：{datetime.now(ZoneInfo("Asia/Taipei")):%Y-%m-%d %H:%M:%S}\n'+(f'建議下一站：{nxt}，仍等待確認。' if nxt else '已抵達最後編號門市，仍可選擇其他目的地。'))
                host=os.getenv('SMTP_HOST','smtp.gmail.com');port=int(os.getenv('SMTP_PORT','465'));ctx=ssl.create_default_context()
                if port==465: smtp=smtplib.SMTP_SSL(host,port,timeout=15,context=ctx)
                elif port==587:
                    smtp=smtplib.SMTP(host,port,timeout=15);smtp.starttls(context=ctx)
                else: raise ValueError('SMTP_PORT 僅支援 465 或 587')
                with smtp:
                    smtp.login(os.environ['SMTP_USER'],os.environ['SMTP_PASSWORD']);smtp.send_message(msg)
                self.status='已交付郵件伺服器'
            except Exception: self.status='寄送失敗，請檢查 SMTP 設定與網路'
    def close(self): self.q.put(None)
    def wait_closed(self,timeout=None): self.thread.join(timeout); return not self.thread.is_alive()
