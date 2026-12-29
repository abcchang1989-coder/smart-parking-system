from datetime import datetime
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import random
import re
import socket
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from urllib.parse import parse_qs, urlparse

# 常見車牌格式（支援有無連字號 '-'，自動轉大寫後驗證）
# 例：ABC-1234 / ABC1234 / 1234-ABC / 1234ABC / AB-1234 / AB1234 / 123-AB / 123AB / ABC-123 / ABC123
PLATE_PATTERN = re.compile(
    r"^(?:[A-Z]{3}-?\d{4}|\d{4}-?[A-Z]{3}|[A-Z]{2}-?\d{4}|\d{3}-?[A-Z]{2}|[A-Z]{3}-?\d{3})$"
)


def normalize_plate(plate_number):
  """清理前後空白並轉大寫，回傳正規化車牌"""
  if not plate_number:
    return ""
  return plate_number.strip().upper()


def validate_plate(plate_number):
  """驗證車牌格式是否合法，回傳 (is_valid, normalized_plate, error_message)"""
  plate = normalize_plate(plate_number)
  if not plate:
    return (
        False,
        "",
        "車牌號碼不可為空白！請輸入正常車牌格式（例如：ABC-1234 或 ABC1234）。",
    )

  if not PLATE_PATTERN.match(plate):
    return (
        False,
        plate,
        f"輸入的「{plate}」不符合正常車牌格式！\n"
        "請輸入合法車牌，例如：\n"
        "• ABC-1234 / ABC1234\n"
        "• 1234-ABC / 1234ABC\n"
        "• AB-1234 / AB1234 / 123-AB / ABC-123",
    )

  return True, plate, ""


def get_local_ip():
  """取得本機區網 IP，方便手機連入查詢"""
  s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
  try:
    s.connect(("8.8.8.8", 80))
    ip = s.getsockname()[0]
  except Exception:
    ip = "127.0.0.1"
  finally:
    s.close()
  return ip


class SmartParkingSystem:

  def __init__(self, hourly_rate=60, test_speed_multiplier=1):
    self.records = {}
    self.history = []
    self.hourly_rate = hourly_rate
    self.speed_multiplier = test_speed_multiplier
    self.lock = threading.Lock()

  def _effective_elapsed_seconds(self, entry_time, now=None):
    if now is None:
      now = datetime.now()
    real_seconds = max(0.0, (now - entry_time).total_seconds())
    return real_seconds * self.speed_multiplier

  def calculate_fee_by_seconds(self, seconds):
    hours = max(1, math.ceil(seconds / 3600.0))
    return hours, hours * self.hourly_rate

  @staticmethod
  def generate_random_plate():
    while True:
      letters = "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ", k=3))
      numbers = "".join(random.choices("0123456789", k=4))
      candidate = f"{letters}-{numbers}"
      if PLATE_PATTERN.match(candidate):
        return candidate

  def entry(self, plate_number):
    is_valid, plate, err_msg = validate_plate(plate_number)
    if not is_valid:
      return False, "車牌格式錯誤", err_msg

    with self.lock:
      if plate in self.records:
        entry_str = self.records[plate]["entry_time"].strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        return (
            False,
            "阻擋重複入場",
            f"車牌【{plate}】目前已在場內！\n進場時間：{entry_str}\n系統已阻擋重複入場。",
        )

      now = datetime.now()
      self.records[plate] = {"entry_time": now}
      return (
          True,
          "車輛入場成功",
          (
              "辨識完成，柵門已開啟！\n\n"
              f"車牌號碼：{plate}\n"
              f"進場時間：{now.strftime('%Y-%m-%d %H:%M:%S')}\n"
              f"計費費率：NT$ {self.hourly_rate} / 小時"
          ),
      )

  def exit(self, plate_number):
    is_valid, plate, err_msg = validate_plate(plate_number)
    if not is_valid:
      return False, "車牌格式錯誤", err_msg

    with self.lock:
      if plate not in self.records:
        return (
            False,
            "阻擋不在場車輛出場",
            f"系統查無車牌【{plate}】的在場紀錄！\n該車輛不在場內，已阻擋出場與結算。",
        )

      now = datetime.now()
      entry_time = self.records.pop(plate)["entry_time"]
      elapsed_sec = self._effective_elapsed_seconds(entry_time, now)
      hours, fee = self.calculate_fee_by_seconds(elapsed_sec)

      mins = int(elapsed_sec // 60)
      secs = int(elapsed_sec % 60)

      summary = {
          "plate": plate,
          "entry_time": entry_time.strftime("%Y-%m-%d %H:%M:%S"),
          "exit_time": now.strftime("%Y-%m-%d %H:%M:%S"),
          "duration_text": f"{mins} 分 {secs} 秒",
          "charged_hours": hours,
          "fee": fee,
      }
      self.history.append(summary)

      msg = (
          "出場辨識完成，柵門開啟放行！\n\n"
          f"車牌號碼：{plate}\n"
          f"進場時間：{summary['entry_time']}\n"
          f"出場時間：{summary['exit_time']}\n"
          f"停放時間：{summary['duration_text']}（計費 {hours} 小時）\n"
          f"應繳金額：NT$ {fee}"
      )
      return True, "出場結算完成", msg

  def get_live_fee_info(self, plate_number):
    is_valid, plate, err_msg = validate_plate(plate_number)
    if not is_valid:
      return {
          "found": False,
          "invalid_format": True,
          "plate": plate,
          "message": err_msg.replace("\n", " "),
      }

    with self.lock:
      if plate not in self.records:
        return {
            "found": False,
            "invalid_format": False,
            "plate": plate,
            "message": f"查無車牌 {plate} 的在場停車紀錄。",
        }

      now = datetime.now()
      entry_time = self.records[plate]["entry_time"]
      elapsed_sec = self._effective_elapsed_seconds(entry_time, now)
      hours, current_fee = self.calculate_fee_by_seconds(elapsed_sec)
      mins = int(elapsed_sec // 60)
      secs = int(elapsed_sec % 60)

      sec_in_current_hour = elapsed_sec % 3600
      next_hour_eta_sec = (
          0 if elapsed_sec == 0 else int((3600 - sec_in_current_hour) % 3600)
      )

      return {
          "found": True,
          "invalid_format": False,
          "plate": plate,
          "entry_time": entry_time.strftime("%Y-%m-%d %H:%M:%S"),
          "query_time": now.strftime("%Y-%m-%d %H:%M:%S"),
          "duration_text": f"{mins} 分 {secs} 秒",
          "charged_hours": hours,
          "current_fee": current_fee,
          "hourly_rate": self.hourly_rate,
          "next_hour_eta_min": next_hour_eta_sec // 60,
          "next_hour_eta_sec": next_hour_eta_sec % 60,
      }

  def list_active_vehicles(self):
    with self.lock:
      now = datetime.now()
      items = []
      for plate, info in self.records.items():
        entry_time = info["entry_time"]
        elapsed_sec = self._effective_elapsed_seconds(entry_time, now)
        hours, fee = self.calculate_fee_by_seconds(elapsed_sec)
        mins = int(elapsed_sec // 60)
        secs = int(elapsed_sec % 60)
        items.append({
            "plate": plate,
            "entry_time": entry_time.strftime("%Y-%m-%d %H:%M:%S"),
            "duration_text": f"{mins} 分 {secs} 秒",
            "hours": hours,
            "fee": fee,
        })
      return items


MOBILE_HTML = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>智慧停車場｜手機遠端查費</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 20px; }
    .card { max-width: 440px; margin: 0 auto; background: #1e293b; border-radius: 16px; padding: 20px; box-shadow: 0 10px 25px rgba(0,0,0,.35); }
    h1 { font-size: 20px; margin: 0 0 6px; }
    .sub { color: #94a3b8; font-size: 13px; margin-bottom: 16px; }
    .row { display: flex; gap: 8px; margin-bottom: 14px; }
    input { flex: 1; padding: 12px; border-radius: 10px; border: 1px solid #334155; background: #0f172a; color: #fff; font-size: 16px; text-transform: uppercase; }
    button { padding: 12px 16px; border: none; border-radius: 10px; background: #3b82f6; color: #fff; font-weight: 600; font-size: 15px; cursor: pointer; }
    button:active { opacity: .85; }
    .result { background: #0f172a; border-radius: 12px; padding: 16px; margin-top: 12px; border: 1px solid #334155; }
    .fee { font-size: 32px; font-weight: 700; color: #38bdf8; margin: 8px 0; }
    .kv { display: flex; justify-content: space-between; padding: 6px 0; border-bottom: 1px solid #1e293b; font-size: 14px; }
    .kv:last-child { border-bottom: none; }
    .tags { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
    .tag { background: #334155; color: #e2e8f0; padding: 5px 10px; border-radius: 999px; font-size: 12px; cursor: pointer; }
    .err { color: #f87171; font-weight: 600; line-height: 1.5; }
  </style>
</head>
<body>
  <div class="card">
    <h1>📱 智慧停車場遠端查費</h1>
    <div class="sub">輸入合法車牌即可即時查看目前累積停車費</div>
    <div id="activeTags" class="tags"></div>
    <div class="row">
      <input id="plateInput" type="text" placeholder="例如 ABC-1234" />
      <button onclick="checkFee()">查詢</button>
    </div>
    <div id="resultBox" class="result">尚未查詢，請輸入在場車牌或點選上方車號。</div>
  </div>
  <script>
    const plateRegex = /^(?:[A-Z]{3}-?\d{4}|\d{4}-?[A-Z]{3}|[A-Z]{2}-?\d{4}|\d{3}-?[A-Z]{2}|[A-Z]{3}-?\d{3})$/;

    async function loadActive() {
      try {
        const res = await fetch('/api/active');
        const data = await res.json();
        const box = document.getElementById('activeTags');
        box.innerHTML = '';
        if (!data.vehicles.length) {
          box.innerHTML = '<span class="sub">目前場內無車輛</span>';
          return;
        }
        data.vehicles.forEach(v => {
          const btn = document.createElement('span');
          btn.className = 'tag';
          btn.textContent = v.plate;
          btn.onclick = () => {
            document.getElementById('plateInput').value = v.plate;
            checkFee();
          };
          box.appendChild(btn);
        });
      } catch (e) {}
    }

    async function checkFee() {
      const raw = document.getElementById('plateInput').value.trim().toUpperCase();
      const box = document.getElementById('resultBox');
      if (!raw) {
        box.innerHTML = '<div class="err">提醒：請先輸入車牌號碼（例如 ABC-1234）。</div>';
        return;
      }
      if (!plateRegex.test(raw)) {
        box.innerHTML = `<div class="err">提醒：「${raw}」不是正常車牌格式，請重新輸入（例如 ABC-1234 或 1234-ABC）。</div>`;
        return;
      }
      const res = await fetch('/api/fee?plate=' + encodeURIComponent(raw));
      const d = await res.json();
      if (!d.found) {
        box.innerHTML = `<div class="err">${d.message}</div>`;
        return;
      }
      box.innerHTML = `
        <div>車牌號碼：<strong>${d.plate}</strong></div>
        <div class="fee">NT$ ${d.current_fee}</div>
        <div class="kv"><span>進場時間</span><span>${d.entry_time}</span></div>
        <div class="kv"><span>已停時間</span><span>${d.duration_text}</span></div>
        <div class="kv"><span>目前計費時數</span><span>${d.charged_hours} 小時 (${d.hourly_rate}元/hr)</span></div>
        <div class="kv"><span>距下一計費時段</span><span>${d.next_hour_eta_min}分 ${d.next_hour_eta_sec}秒</span></div>
        <div class="kv"><span>更新時間</span><span>${d.query_time}</span></div>
      `;
    }

    loadActive();
    setInterval(loadActive, 3000);
  </script>
</body>
</html>
"""


class ParkingHTTPRequestHandler(BaseHTTPRequestHandler):

  def __init__(self, system, *args, **kwargs):
    self.system = system
    super().__init__(*args, **kwargs)

  def log_message(self, format, *args):
    pass

  def _send_json(self, payload, status=200):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    self.send_response(status)
    self.send_header("Content-Type", "application/json; charset=utf-8")
    self.send_header("Content-Length", str(len(body)))
    self.end_headers()
    self.wfile.write(body)

  def do_GET(self):
    parsed = urlparse(self.path)
    if parsed.path in ("/", "/m", "/mobile"):
      body = MOBILE_HTML.encode("utf-8")
      self.send_response(200)
      self.send_header("Content-Type", "text/html; charset=utf-8")
      self.send_header("Content-Length", str(len(body)))
      self.end_headers()
      self.wfile.write(body)
    elif parsed.path == "/api/fee":
      qs = parse_qs(parsed.query)
      plate = qs.get("plate", [""])[0]
      self._send_json(self.system.get_live_fee_info(plate))
    elif parsed.path == "/api/active":
      self._send_json({"vehicles": self.system.list_active_vehicles()})
    else:
      self.send_response(404)
      self.end_headers()


class ParkingGUIApp:
  BG = "#0F172A"
  CARD = "#1E293B"
  CARD_ALT = "#162032"
  BORDER = "#334155"
  TEXT = "#F8FAFC"
  MUTED = "#94A3B8"
  ACCENT = "#38BDF8"
  BLUE = "#2563EB"
  BLUE_HOVER = "#1D4ED8"
  GREEN = "#059669"
  GREEN_HOVER = "#047857"
  RED = "#DC2626"
  RED_HOVER = "#B91C1C"
  SLATE = "#334155"
  SLATE_HOVER = "#475569"

  FONT_FAMILY = "Microsoft JhengHei UI"

  def __init__(self, root, system, port=8080):
    self.root = root
    self.system = system
    self.port = port
    self.local_ip = get_local_ip()
    self.mobile_url = f"http://{self.local_ip}:{self.port}/m"

    self.root.title("智慧停車場系統")
    self.root.geometry("920x620")
    self.root.minsize(820, 540)
    self.root.configure(bg=self.BG)

    self._configure_ttk_styles()
    self._build_ui()
    self._start_web_server()
    self._refresh_table()

  def _configure_ttk_styles(self):
    style = ttk.Style()
    style.theme_use("clam")

    style.configure(
        "Dark.Treeview",
        background=self.CARD,
        foreground=self.TEXT,
        fieldbackground=self.CARD,
        borderwidth=0,
        rowheight=38,
        font=(self.FONT_FAMILY, 10),
    )
    style.map(
        "Dark.Treeview",
        background=[("selected", "#2563EB")],
        foreground=[("selected", "#FFFFFF")],
    )
    style.configure(
        "Dark.Treeview.Heading",
        background="#0B1120",
        foreground=self.MUTED,
        borderwidth=0,
        relief="flat",
        font=(self.FONT_FAMILY, 10, "bold"),
        padding=(8, 10),
    )
    style.map(
        "Dark.Treeview.Heading",
        background=[("active", "#1E293B")],
    )

    style.configure(
        "Dark.TCombobox",
        fieldbackground=self.CARD_ALT,
        background=self.SLATE,
        foreground=self.TEXT,
        arrowcolor=self.TEXT,
        bordercolor=self.BORDER,
        lightcolor=self.BORDER,
        darkcolor=self.BORDER,
        padding=6,
    )
    style.map(
        "Dark.TCombobox",
        fieldbackground=[("readonly", self.CARD_ALT)],
        foreground=[("readonly", self.TEXT)],
    )

  def _make_button(self, parent, text, command, bg, hover_bg, width=None):
    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=self.TEXT,
        activebackground=hover_bg,
        activeforeground=self.TEXT,
        relief="flat",
        bd=0,
        cursor="hand2",
        font=(self.FONT_FAMILY, 10, "bold"),
        padx=14,
        pady=9,
    )
    if width:
      btn.configure(width=width)
    btn.bind("<Enter>", lambda _e: btn.configure(bg=hover_bg))
    btn.bind("<Leave>", lambda _e: btn.configure(bg=bg))
    return btn

  def _make_stat_card(self, parent, title, value_var, accent_color):
    card = tk.Frame(
        parent,
        bg=self.CARD,
        highlightbackground=self.BORDER,
        highlightthickness=1,
        padx=18,
        pady=14,
    )
    tk.Label(
        card,
        text=title,
        bg=self.CARD,
        fg=self.MUTED,
        font=(self.FONT_FAMILY, 9),
    ).pack(anchor="w")
    tk.Label(
        card,
        textvariable=value_var,
        bg=self.CARD,
        fg=accent_color,
        font=(self.FONT_FAMILY, 20, "bold"),
    ).pack(anchor="w", pady=(4, 0))
    return card

  def _build_ui(self):
    container = tk.Frame(self.root, bg=self.BG, padx=22, pady=18)
    container.pack(fill="both", expand=True)

    header = tk.Frame(container, bg=self.BG)
    header.pack(fill="x", pady=(0, 14))

    title_box = tk.Frame(header, bg=self.BG)
    title_box.pack(side="left")

    tk.Label(
        title_box,
        text="智慧停車場即時監控系統",
        bg=self.BG,
        fg=self.TEXT,
        font=(self.FONT_FAMILY, 19, "bold"),
    ).pack(anchor="w")

    url_card = tk.Frame(
        header,
        bg=self.CARD,
        highlightbackground=self.BORDER,
        highlightthickness=1,
        padx=12,
        pady=8,
    )
    url_card.pack(side="right", pady=(6, 0))

    tk.Label(
        url_card,
        text="📱 手機遠端查費網址",
        bg=self.CARD,
        fg=self.MUTED,
        font=(self.FONT_FAMILY, 8),
    ).pack(anchor="w")

    url_row = tk.Frame(url_card, bg=self.CARD)
    url_row.pack(anchor="w", pady=(2, 0))

    tk.Label(
        url_row,
        text=self.mobile_url,
        bg=self.CARD,
        fg=self.ACCENT,
        font=("Consolas", 10, "bold"),
    ).pack(side="left", padx=(0, 10))

    copy_btn = tk.Button(
        url_row,
        text="複製",
        command=self.copy_mobile_url,
        bg=self.SLATE,
        fg=self.TEXT,
        activebackground=self.SLATE_HOVER,
        activeforeground=self.TEXT,
        relief="flat",
        bd=0,
        cursor="hand2",
        font=(self.FONT_FAMILY, 8, "bold"),
        padx=8,
        pady=2,
    )
    copy_btn.pack(side="left")

    stats_frame = tk.Frame(container, bg=self.BG)
    stats_frame.pack(fill="x", pady=(0, 14))
    stats_frame.columnconfigure(0, weight=1, uniform="stat")
    stats_frame.columnconfigure(1, weight=1, uniform="stat")
    stats_frame.columnconfigure(2, weight=1, uniform="stat")

    self.stat_count_var = tk.StringVar(value="0 台")
    self.stat_fee_var = tk.StringVar(value="NT$ 0")
    self.stat_rate_var = tk.StringVar(
        value=f"NT$ {self.system.hourly_rate} / hr"
    )

    self._make_stat_card(
        stats_frame, "目前場內車輛", self.stat_count_var, self.TEXT
    ).grid(row=0, column=0, sticky="ew", padx=(0, 8))
    self._make_stat_card(
        stats_frame, "場內累計應收", self.stat_fee_var, self.ACCENT
    ).grid(row=0, column=1, sticky="ew", padx=4)
    self._make_stat_card(
        stats_frame, "計費費率標準", self.stat_rate_var, "#34D399"
    ).grid(row=0, column=2, sticky="ew", padx=(8, 0))

    action_card = tk.Frame(
        container,
        bg=self.CARD,
        highlightbackground=self.BORDER,
        highlightthickness=1,
        padx=14,
        pady=12,
    )
    action_card.pack(fill="x", pady=(0, 14))

    self._make_button(
        action_card,
        "＋ 手動輸入入場",
        self.popup_manual_entry,
        self.BLUE,
        self.BLUE_HOVER,
    ).pack(side="left", padx=(0, 8))
    self._make_button(
        action_card,
        "◎ 車輛隨機入場",
        self.popup_random_entry,
        self.GREEN,
        self.GREEN_HOVER,
    ).pack(side="left", padx=(0, 8))
    self._make_button(
        action_card,
        "⎋ 車輛出場結算",
        self.popup_exit,
        self.RED,
        self.RED_HOVER,
    ).pack(side="left", padx=(0, 8))
    self._make_button(
        action_card,
        "📱 手機查費預覽",
        self.popup_mobile_preview,
        self.SLATE,
        self.SLATE_HOVER,
    ).pack(side="left")

    speed_box = tk.Frame(action_card, bg=self.CARD)
    speed_box.pack(side="right")

    tk.Label(
        speed_box,
        text="時間倍率",
        bg=self.CARD,
        fg=self.MUTED,
        font=(self.FONT_FAMILY, 9),
    ).pack(side="left", padx=(0, 6))

    self.speed_var = tk.StringVar(value="1x（真實時間）")
    speed_combo = ttk.Combobox(
        speed_box,
        textvariable=self.speed_var,
        values=["1x（真實時間）", "600x（1秒=10分）", "3600x（1秒=1小時）"],
        state="readonly",
        width=18,
        style="Dark.TCombobox",
    )
    speed_combo.pack(side="left")
    speed_combo.bind("<<ComboboxSelected>>", self._on_speed_change)

    table_card = tk.Frame(
        container,
        bg=self.CARD,
        highlightbackground=self.BORDER,
        highlightthickness=1,
    )
    table_card.pack(fill="both", expand=True)

    table_header = tk.Frame(table_card, bg=self.CARD, padx=16, pady=10)
    table_header.pack(fill="x")
    tk.Label(
        table_header,
        text="場內即時車輛列表",
        bg=self.CARD,
        fg=self.TEXT,
        font=(self.FONT_FAMILY, 11, "bold"),
    ).pack(side="left")
    tk.Label(
        table_header,
        text="每秒自動更新",
        bg=self.CARD,
        fg=self.MUTED,
        font=(self.FONT_FAMILY, 9),
    ).pack(side="right")

    cols = ("plate", "entry_time", "duration", "hours", "current_fee")
    self.tree = ttk.Treeview(
        table_card, columns=cols, show="headings", style="Dark.Treeview"
    )
    self.tree.heading("plate", text="車牌號碼")
    self.tree.heading("entry_time", text="進場時間")
    self.tree.heading("duration", text="已停時間")
    self.tree.heading("hours", text="計費時數")
    self.tree.heading("current_fee", text="目前累積費用")

    self.tree.column("plate", width=150, anchor="center")
    self.tree.column("entry_time", width=220, anchor="center")
    self.tree.column("duration", width=160, anchor="center")
    self.tree.column("hours", width=110, anchor="center")
    self.tree.column("current_fee", width=160, anchor="center")

    self.tree.tag_configure("odd", background=self.CARD)
    self.tree.tag_configure("even", background=self.CARD_ALT)

    self.tree.pack(fill="both", expand=True, padx=1, pady=(0, 1))

    self.status_var = tk.StringVar(
        value="系統已啟動，等待車輛進出場或手機端查詢。"
    )
    status_bar = tk.Frame(container, bg=self.BG, pady=8)
    status_bar.pack(fill="x")
    tk.Label(
        status_bar,
        textvariable=self.status_var,
        bg=self.BG,
        fg=self.MUTED,
        font=(self.FONT_FAMILY, 9),
    ).pack(side="left")

  def copy_mobile_url(self):
    self.root.clipboard_clear()
    self.root.clipboard_append(self.mobile_url)
    self.status_var.set(f"已複製手機查費網址：{self.mobile_url}")

  def _on_speed_change(self, _event=None):
    val = self.speed_var.get()
    if val.startswith("600x"):
      self.system.speed_multiplier = 600
    elif val.startswith("3600x"):
      self.system.speed_multiplier = 3600
    else:
      self.system.speed_multiplier = 1
    self.status_var.set(f"已切換 Demo 時間加速倍率：{val}")
    self._refresh_table()

  def _start_web_server(self):
    handler = partial(ParkingHTTPRequestHandler, self.system)
    self.server = ThreadingHTTPServer(("0.0.0.0", self.port), handler)
    t = threading.Thread(target=self.server.serve_forever, daemon=True)
    t.start()

  def popup_manual_entry(self):
    while True:
      raw_plate = simpledialog.askstring(
          "車輛入場（鍵盤輸入）",
          "請輸入正常車牌號碼（例如 ABC-1234 或 ABC1234）：",
          parent=self.root,
      )
      if raw_plate is None:
        return
      is_valid, plate, err_msg = validate_plate(raw_plate)
      if not is_valid:
        self.status_var.set(f"車牌格式不合法：{normalize_plate(raw_plate)}")
        messagebox.showwarning("車牌格式提醒", err_msg, parent=self.root)
        continue

      ok, title, msg = self.system.entry(plate)
      if ok:
        self.status_var.set(f"入場成功：{plate}")
        messagebox.showinfo(title, msg, parent=self.root)
      else:
        self.status_var.set(f"入場阻擋：{plate}")
        messagebox.showwarning(title, msg, parent=self.root)
      self._refresh_table()
      return

  def popup_random_entry(self):
    rand_plate = self.system.generate_random_plate()
    ok, title, msg = self.system.entry(rand_plate)
    if ok:
      self.status_var.set(f"隨機入場成功：{rand_plate}")
      messagebox.showinfo(title, msg, parent=self.root)
    else:
      messagebox.showwarning(title, msg, parent=self.root)
    self._refresh_table()

  def popup_exit(self):
    while True:
      raw_plate = simpledialog.askstring(
          "車輛出場與結算",
          "請輸入要出場的正常車牌號碼：",
          parent=self.root,
      )
      if raw_plate is None:
        return
      is_valid, plate, err_msg = validate_plate(raw_plate)
      if not is_valid:
        self.status_var.set(f"車牌格式不合法：{normalize_plate(raw_plate)}")
        messagebox.showwarning("車牌格式提醒", err_msg, parent=self.root)
        continue

      ok, title, msg = self.system.exit(plate)
      if ok:
        self.status_var.set(f"出場結算完成：{plate}")
        messagebox.showinfo(title, msg, parent=self.root)
      else:
        self.status_var.set(f"出場阻擋：{plate}")
        messagebox.showwarning(title, msg, parent=self.root)
      self._refresh_table()
      return

  def popup_mobile_preview(self):
    while True:
      raw_plate = simpledialog.askstring(
          "手機遠端查費模擬",
          f"手機開啟 {self.mobile_url} 可查費\n請輸入要查詢累積費用的正常車牌：",
          parent=self.root,
      )
      if raw_plate is None:
        return
      is_valid, plate, err_msg = validate_plate(raw_plate)
      if not is_valid:
        self.status_var.set(f"查費車牌格式不合法：{normalize_plate(raw_plate)}")
        messagebox.showwarning("車牌格式提醒", err_msg, parent=self.root)
        continue

      info = self.system.get_live_fee_info(plate)
      if not info["found"]:
        messagebox.showwarning("查無紀錄", info["message"], parent=self.root)
        return

      popup = tk.Toplevel(self.root)
      popup.title(f"手機遠端查費預覽 - {info['plate']}")
      popup.geometry("360x320")
      popup.configure(bg=self.BG)

      card = tk.Frame(
          popup,
          bg=self.CARD,
          highlightbackground=self.BORDER,
          highlightthickness=1,
          padx=20,
          pady=18,
      )
      card.pack(fill="both", expand=True, padx=16, pady=16)

      tk.Label(
          card,
          text="📱 遠端手機查詢畫面",
          bg=self.CARD,
          fg=self.MUTED,
          font=(self.FONT_FAMILY, 9),
      ).pack(anchor="w")
      tk.Label(
          card,
          text=info["plate"],
          bg=self.CARD,
          fg=self.TEXT,
          font=(self.FONT_FAMILY, 16, "bold"),
      ).pack(anchor="w", pady=(2, 4))
      tk.Label(
          card,
          text=f"NT$ {info['current_fee']}",
          bg=self.CARD,
          fg=self.ACCENT,
          font=(self.FONT_FAMILY, 26, "bold"),
      ).pack(anchor="w", pady=(0, 12))

      details = [
          ("進場時間", info["entry_time"]),
          ("已停時間", info["duration_text"]),
          ("計費時數", f"{info['charged_hours']} 小時"),
          ("更新時間", info["query_time"]),
      ]
      for label, val in details:
        row = tk.Frame(card, bg=self.CARD)
        row.pack(fill="x", pady=3)
        tk.Label(
            row,
            text=label,
            bg=self.CARD,
            fg=self.MUTED,
            font=(self.FONT_FAMILY, 9),
        ).pack(side="left")
        tk.Label(
            row,
            text=val,
            bg=self.CARD,
            fg=self.TEXT,
            font=(self.FONT_FAMILY, 9),
        ).pack(side="right")

      self._make_button(
          card, "關閉預覽", popup.destroy, self.SLATE, self.SLATE_HOVER
      ).pack(fill="x", pady=(14, 0))
      return

  def _refresh_table(self):
    for row in self.tree.get_children():
      self.tree.delete(row)

    vehicles = self.system.list_active_vehicles()
    total_fee = 0
    for idx, item in enumerate(vehicles):
      total_fee += item["fee"]
      tag = "even" if idx % 2 == 1 else "odd"
      self.tree.insert(
          "",
          "end",
          values=(
              item["plate"],
              item["entry_time"],
              item["duration_text"],
              f"{item['hours']} 小時",
              f"NT$ {item['fee']}",
          ),
          tags=(tag,),
      )

    self.stat_count_var.set(f"{len(vehicles)} 台")
    self.stat_fee_var.set(f"NT$ {total_fee}")
    self.root.after(1000, self._refresh_table)


def main():
  parking_system = SmartParkingSystem(hourly_rate=60, test_speed_multiplier=1)
  root = tk.Tk()
  app = ParkingGUIApp(root, parking_system, port=8080)
  root.mainloop()


if __name__ == "__main__":
  main()