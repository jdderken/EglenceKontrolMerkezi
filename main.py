import sys
import os
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-direct-composition"
import json
import random
import base64
import re
import copy
import zipfile
import shutil
import subprocess
import urllib.request
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel, QFrame,
    QFileDialog, QInputDialog, QStackedWidget, QDialog, QLineEdit,
    QFormLayout, QSizePolicy, QPushButton, QMessageBox,
    QGraphicsScene, QGraphicsPixmapItem, QGraphicsBlurEffect
)
from PyQt6.QtCore import (
    Qt, QTimer, QUrl, QObject, pyqtSlot, QCoreApplication,
    QBuffer, QIODevice, QThread, pyqtSignal
)
from PyQt6.QtGui import QGuiApplication, QPixmap, QPainter, QColor, QIcon
from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput
from PyQt6.QtMultimediaWidgets import QVideoWidget
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebChannel import QWebChannel


# =====================================================================
# SÜRÜM, İSİM VE GITHUB GÜNCELLEME AYARLARI
# =====================================================================
APP_VERSION = "1.0.0"
GITHUB_REPO = "jdderken/EglenceKontrolMerkezi"  # Örn: "mahmut/selfcontrol"

VIDEO_EXTS = (".mp4", ".mkv", ".avi", ".mov", ".webm")


def get_app_dir():
    """Hem .py hem de PyInstaller .exe modunda gerçek uygulama klasörünü döner."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def parse_version(v_str):
    nums = [int(x) for x in re.findall(r"\d+", str(v_str))]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def format_ms(ms):
    if ms < 0:
        ms = 0
    total_sec = ms // 1000
    return f"{total_sec // 60:02d}:{total_sec % 60:02d}"


def find_asset(assets_dir, base_name):
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        p = os.path.join(assets_dir, base_name + ext)
        if os.path.exists(p):
            return p
    return ""


def make_ambient_blur_pixmap(pix, target_w, target_h):
    if not pix or pix.isNull() or target_w <= 0 or target_h <= 0:
        return QPixmap()

    work_w = min(target_w, 960)
    work_h = max(1, int(work_w * (target_h / target_w)))

    expanded = pix.scaled(work_w, work_h,
                          Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                          Qt.TransformationMode.SmoothTransformation)
    x = max(0, (expanded.width() - work_w) // 2)
    y = max(0, (expanded.height() - work_h) // 2)
    cropped = expanded.copy(x, y, work_w, work_h)

    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(cropped)
    blur = QGraphicsBlurEffect()
    blur.setBlurRadius(48)
    blur.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    item.setGraphicsEffect(blur)
    scene.addItem(item)

    result = QPixmap(work_w, work_h)
    result.fill(Qt.GlobalColor.black)
    painter = QPainter(result)
    scene.render(painter)
    painter.fillRect(result.rect(), QColor(0, 0, 0, 125))
    painter.end()
    return result


# =====================================================================
# GITHUB SÜRÜM DENETLEYİCİ VE İNDİRİCİ
# =====================================================================
class GithubCheckThread(QThread):
    result_signal = pyqtSignal(bool, str, str, str, str)

    def run(self):
        if "KULLANICI_ADIN" in GITHUB_REPO or "/" not in GITHUB_REPO:
            self.result_signal.emit(False, APP_VERSION, "", "", "GITHUB_REPO ayarlanmamış.")
            return
        api_url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
        try:
            req = urllib.request.Request(api_url, headers={"User-Agent": "SelfControl-Updater"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            tag = data.get("tag_name", APP_VERSION).lstrip("vV")
            notes = data.get("body", "") or "Yenilikler ve iyileştirmeler."
            zip_url = ""
            for asset in data.get("assets", []):
                if asset.get("name", "").lower().endswith(".zip"):
                    zip_url = asset.get("browser_download_url", "")
                    break
            if not zip_url:
                zip_url = data.get("zipball_url", "")
            has_new = parse_version(tag) > parse_version(APP_VERSION)
            self.result_signal.emit(has_new, tag, zip_url, notes, "")
        except Exception as e:
            self.result_signal.emit(False, APP_VERSION, "", "", str(e)[:90])


class GithubInstallThread(QThread):
    done_signal = pyqtSignal(bool, str)

    def __init__(self, zip_url, app_dir):
        super().__init__()
        self.zip_url = zip_url
        self.app_dir = app_dir

    def run(self):
        upd_dir = os.path.join(self.app_dir, "_update_tmp")
        zip_path = os.path.join(upd_dir, "release.zip")
        extract_dir = os.path.join(upd_dir, "extracted")
        try:
            shutil.rmtree(upd_dir, ignore_errors=True)
            os.makedirs(extract_dir, exist_ok=True)

            req = urllib.request.Request(self.zip_url, headers={"User-Agent": "SelfControl-Updater"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as out:
                shutil.copyfileobj(resp, out)

            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

            src_root = extract_dir
            entries = os.listdir(extract_dir)
            if len(entries) == 1 and os.path.isdir(os.path.join(extract_dir, entries[0])):
                src_root = os.path.join(extract_dir, entries[0])

            protected = {"data.json"}
            for name in protected:
                p = os.path.join(src_root, name)
                if os.path.exists(p):
                    os.remove(p)

            if getattr(sys, "frozen", False):
                exe_name = os.path.basename(sys.executable)
                bat_path = os.path.join(self.app_dir, "_apply_update.bat")
                with open(bat_path, "w", encoding="utf-8") as bf:
                    bf.write(f"""@echo off
timeout /t 2 /nobreak > nul
xcopy /E /Y /I "{src_root}\\*" "{self.app_dir}\\" > nul
rmdir /S /Q "{upd_dir}"
start "" "{os.path.join(self.app_dir, exe_name)}"
del "%~f0"
""")
                subprocess.Popen(["cmd.exe", "/c", bat_path], creationflags=0x08000000)
                self.done_signal.emit(True, "RESTART_EXE")
            else:
                for item in os.listdir(src_root):
                    s = os.path.join(src_root, item)
                    d = os.path.join(self.app_dir, item)
                    if os.path.isdir(s):
                        shutil.copytree(s, d, dirs_exist_ok=True)
                    else:
                        shutil.copy2(s, d)
                shutil.rmtree(upd_dir, ignore_errors=True)
                self.done_signal.emit(True, "Güncelleme tamamlandı! Yeniden başlatın.")
        except Exception as e:
            self.done_signal.emit(False, f"Güncelleme hatası: {str(e)[:100]}")


# =====================================================================
# ARKA PLAN YOUTUBE İNDİRME İŞÇİSİ
# =====================================================================
class YoutubeDownloadThread(QThread):
    finished_signal = pyqtSignal(bool, str, str, str)

    def __init__(self, url, save_dir):
        super().__init__()
        self.url = url
        self.save_dir = save_dir

    def run(self):
        try:
            import yt_dlp
        except ImportError:
            self.finished_signal.emit(False, "yt-dlp kurulu değil", "", "")
            return

        os.makedirs(self.save_dir, exist_ok=True)
        ydl_opts = {
            "format": "bestvideo*+bestaudio*/best",
            "merge_output_format": "mp4",
            "outtmpl": os.path.join(self.save_dir, "%(title)s [%(id)s].%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(self.url, download=True)
                file_path = ydl.prepare_filename(info)
                title = info.get("title") or os.path.splitext(os.path.basename(file_path))[0]
                if not os.path.exists(file_path):
                    base, _ = os.path.splitext(file_path)
                    for ext in (".mp4", ".mkv", ".webm"):
                        if os.path.exists(base + ext):
                            file_path = base + ext
                            break
                self.finished_signal.emit(True, f"Arşive eklendi: {title}", title, file_path)
        except Exception as e:
            clean_err = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
            self.finished_signal.emit(False, f"İndirme hatası: {clean_err[:90]}", "", "")


# =====================================================================
# 1. SAHNE EKRANI (2. EKRAN)
# =====================================================================
class StageWindow(QWidget):
    def __init__(self, bingo_html_path, stage_idle_img_path="", app_icon_path=""):
        super().__init__()
        self.setWindowTitle("SelfControl - Sahne Ekranı")
        self.setStyleSheet("background-color: #000000; color: white;")
        self.resize(960, 540)
        self._drag_pos = None
        self.bingo_html_path = bingo_html_path
        self.bingo_web_ready = False
        self._pending_bingo_list = []

        if app_icon_path and os.path.exists(app_icon_path):
            self.setWindowIcon(QIcon(app_icon_path))

        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        self.stack = QStackedWidget()
        self.main_layout.addWidget(self.stack)

        # --- SAYFA 0: BEKLEME EKRANI ---
        self.idle_page = QWidget()
        self.idle_page.setStyleSheet("background-color: #000000;")
        idle_layout = QVBoxLayout(self.idle_page)
        idle_layout.setContentsMargins(0, 0, 0, 0)

        self.lbl_idle_bg = QLabel()
        self.lbl_idle_bg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_idle_bg.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        idle_layout.addWidget(self.lbl_idle_bg, 1)

        self._idle_pixmap = QPixmap(stage_idle_img_path) if (stage_idle_img_path and os.path.exists(stage_idle_img_path)) else None
        if not self._idle_pixmap or self._idle_pixmap.isNull():
            self.lbl_idle_bg.setText("SELFCONTROL\nHazır Olun...")
            self.lbl_idle_bg.setStyleSheet("font-size: 72px; font-weight: 900; color: #f5d0fe; background: #000000;")
        self.stack.addWidget(self.idle_page)

        # --- SAYFA 1: QUIZ KAPAK EKRANI ---
        self.quiz_cover_page = QWidget()
        self.quiz_cover_page.setStyleSheet("background-color: #000000;")
        qc_layout = QVBoxLayout(self.quiz_cover_page)
        qc_layout.setContentsMargins(0, 0, 0, 0)

        self.lbl_quiz_cover_blur = QLabel(self.quiz_cover_page)
        self.lbl_quiz_cover_blur.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_quiz_cover_blur.setScaledContents(True)
        self.lbl_quiz_cover_blur.setStyleSheet("background-color: #000000;")
        self.lbl_quiz_cover_blur.hide()

        self.lbl_quiz_cover_img = QLabel(self.quiz_cover_page)
        self.lbl_quiz_cover_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_quiz_cover_img.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.lbl_quiz_cover_img.setStyleSheet("background: transparent;")
        self.lbl_quiz_cover_img.hide()
        qc_layout.addWidget(self.lbl_quiz_cover_img, 1)

        self.cover_text_overlay = QWidget(self.quiz_cover_page)
        self.cover_text_overlay.setStyleSheet("background: transparent;")
        cto_lay = QVBoxLayout(self.cover_text_overlay)
        cto_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cto_lay.setSpacing(12)

        self.lbl_q_main = QLabel("QUIZ NIGHT")
        self.lbl_q_main.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_q_main.setWordWrap(True)
        self.lbl_q_main.setStyleSheet("""
            font-size: 108px; font-weight: 900; color: #ffffff;
            background: rgba(0, 0, 0, 145); border-radius: 24px; padding: 12px 44px;
        """)

        self.lbl_quiz_cover_sub = QLabel("")
        self.lbl_quiz_cover_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_quiz_cover_sub.setWordWrap(True)
        self.lbl_quiz_cover_sub.setStyleSheet("""
            font-size: 34px; font-weight: 700; color: #bae6fd;
            background: rgba(0, 0, 0, 155); border-radius: 16px; padding: 10px 30px;
        """)

        cto_lay.addWidget(self.lbl_q_main, alignment=Qt.AlignmentFlag.AlignCenter)
        cto_lay.addWidget(self.lbl_quiz_cover_sub, alignment=Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.quiz_cover_page)

        # --- SAYFA 2: CANVA QUIZ SLAYT EKRANI ---
        self.quiz_slide_page = QWidget()
        self.quiz_slide_page.setStyleSheet("background-color: #000000;")
        qs_layout = QVBoxLayout(self.quiz_slide_page)
        qs_layout.setContentsMargins(0, 0, 0, 0)
        qs_layout.setSpacing(0)

        self.lbl_slide_blur = QLabel(self.quiz_slide_page)
        self.lbl_slide_blur.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_slide_blur.setScaledContents(True)
        self.lbl_slide_blur.setStyleSheet("background-color: #000000;")

        self.lbl_slide_image = QLabel(self.quiz_slide_page)
        self.lbl_slide_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_slide_image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.lbl_slide_image.setStyleSheet("background: transparent;")
        qs_layout.addWidget(self.lbl_slide_image, 1)

        self.q_slide_video_widget = QVideoWidget(self.quiz_slide_page)
        self.q_slide_video_widget.setStyleSheet("background-color: #000000;")
        self.q_slide_video_widget.hide()
        qs_layout.addWidget(self.q_slide_video_widget, 1)

        self.q_slide_player = QMediaPlayer()
        self.q_slide_audio = QAudioOutput()
        self.q_slide_audio.setVolume(1.0)
        self.q_slide_player.setAudioOutput(self.q_slide_audio)
        self.q_slide_player.setVideoOutput(self.q_slide_video_widget)

        self.q_text_overlay = QWidget(self.quiz_slide_page)
        self.q_text_overlay.setStyleSheet("background: transparent;")
        self._q_text_labels = []
        self._current_slide_texts = []

        self.stack.addWidget(self.quiz_slide_page)

        # --- SAYFA 3: KARAOKE KAPAK EKRANI ---
        self.karaoke_cover_page = QWidget()
        self.karaoke_cover_page.setStyleSheet("background-color: #000000;")
        kc_layout = QVBoxLayout(self.karaoke_cover_page)
        kc_layout.setContentsMargins(0, 0, 0, 0)

        self.lbl_k_cover_blur = QLabel(self.karaoke_cover_page)
        self.lbl_k_cover_blur.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_k_cover_blur.setScaledContents(True)
        self.lbl_k_cover_blur.setStyleSheet("background-color: #000000;")
        self.lbl_k_cover_blur.hide()

        self.lbl_k_cover_img = QLabel(self.karaoke_cover_page)
        self.lbl_k_cover_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_k_cover_img.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.lbl_k_cover_img.setStyleSheet("background: transparent;")
        self.lbl_k_cover_img.hide()
        kc_layout.addWidget(self.lbl_k_cover_img, 1)

        self.k_cover_video_widget = QVideoWidget(self.karaoke_cover_page)
        self.k_cover_video_widget.setStyleSheet("background-color: #000000;")
        self.k_cover_video_widget.hide()
        kc_layout.addWidget(self.k_cover_video_widget, 1)

        self.k_cover_player = QMediaPlayer()
        self.k_cover_audio = QAudioOutput()
        self.k_cover_audio.setVolume(0.0)
        self.k_cover_player.setAudioOutput(self.k_cover_audio)
        self.k_cover_player.setVideoOutput(self.k_cover_video_widget)
        self.k_cover_player.setLoops(QMediaPlayer.Loops.Infinite)

        self.k_cover_overlay = QWidget(self.karaoke_cover_page)
        self.k_cover_overlay.setStyleSheet("background: transparent;")
        kco_lay = QVBoxLayout(self.k_cover_overlay)
        kco_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        kco_lay.setSpacing(16)

        self.lbl_k_main = QLabel("KARAOKE NIGHT")
        self.lbl_k_main.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_k_main.setWordWrap(True)
        self.lbl_k_main.setStyleSheet("""
            font-size: 104px; font-weight: 900; color: #ffffff;
            background: rgba(0, 0, 0, 150); border-radius: 24px; padding: 12px 44px;
        """)

        self.lbl_k_sub = QLabel("")
        self.lbl_k_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_k_sub.setWordWrap(True)
        self.lbl_k_sub.setStyleSheet("""
            font-size: 32px; font-weight: 700; color: #f5d0fe;
            background: rgba(0, 0, 0, 160); border-radius: 16px; padding: 10px 30px;
        """)

        self.lbl_k_upnext = QLabel("")
        self.lbl_k_upnext.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_k_upnext.setWordWrap(True)
        self.lbl_k_upnext.setStyleSheet("""
            font-size: 36px; font-weight: 900; color: #ffffff;
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(192, 38, 211, 235), stop:1 rgba(79, 70, 229, 235));
            border: 3px solid #f0abfc; border-radius: 20px; padding: 18px 42px; margin-top: 14px;
        """)
        self.lbl_k_upnext.hide()

        kco_lay.addWidget(self.lbl_k_main, alignment=Qt.AlignmentFlag.AlignCenter)
        kco_lay.addWidget(self.lbl_k_sub, alignment=Qt.AlignmentFlag.AlignCenter)
        kco_lay.addWidget(self.lbl_k_upnext, alignment=Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.karaoke_cover_page)

        # --- SAYFA 4: KARAOKE VIDEO EKRANI ---
        self.karaoke_page = QWidget()
        self.karaoke_page.setStyleSheet("background-color: #000000;")
        k_layout = QVBoxLayout(self.karaoke_page)
        k_layout.setContentsMargins(0, 0, 0, 0)

        self.video_widget = QVideoWidget()
        self.video_widget.setStyleSheet("background-color: #000000;")
        k_layout.addWidget(self.video_widget)

        self.lower_third = QFrame(self.karaoke_page)
        self.lower_third.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 rgba(192, 38, 211, 235), stop:1 rgba(59, 130, 246, 220));
                border-radius: 16px;
                border: 2px solid rgba(255, 255, 255, 140);
            }
        """)
        lt_layout = QVBoxLayout(self.lower_third)
        lt_layout.setContentsMargins(28, 14, 28, 14)

        self.lbl_singer = QLabel("🎤 SAHNEDE: -")
        self.lbl_singer.setStyleSheet("font-size: 32px; font-weight: 900; color: #ffffff; background: transparent; border: none;")
        self.lbl_song_title = QLabel("♪ Şarkı Adı")
        self.lbl_song_title.setStyleSheet("font-size: 20px; font-weight: 600; color: #f3e8ff; background: transparent; border: none;")

        lt_layout.addWidget(self.lbl_singer)
        lt_layout.addWidget(self.lbl_song_title)
        self.lower_third.hide()
        self.stack.addWidget(self.karaoke_page)

        # --- SAYFA 5: BINGO KAPAK EKRANI ---
        self.bingo_cover_page = QWidget()
        self.bingo_cover_page.setStyleSheet("background-color: #000000;")
        bc_layout = QVBoxLayout(self.bingo_cover_page)
        bc_layout.setContentsMargins(0, 0, 0, 0)

        self.lbl_b_cover_blur = QLabel(self.bingo_cover_page)
        self.lbl_b_cover_blur.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_b_cover_blur.setScaledContents(True)
        self.lbl_b_cover_blur.setStyleSheet("background-color: #000000;")
        self.lbl_b_cover_blur.hide()

        self.lbl_b_cover_img = QLabel(self.bingo_cover_page)
        self.lbl_b_cover_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_b_cover_img.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.lbl_b_cover_img.setStyleSheet("background: transparent;")
        self.lbl_b_cover_img.hide()
        bc_layout.addWidget(self.lbl_b_cover_img, 1)

        self.b_cover_overlay = QWidget(self.bingo_cover_page)
        self.b_cover_overlay.setStyleSheet("background: transparent;")
        bco_lay = QVBoxLayout(self.b_cover_overlay)
        bco_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bco_lay.setSpacing(14)

        self.lbl_b_main = QLabel("BINGO BANGO")
        self.lbl_b_main.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_b_main.setWordWrap(True)
        self.lbl_b_main.setStyleSheet("""
            font-size: 108px; font-weight: 900; color: #ffffff;
            background: rgba(0, 0, 0, 150); border-radius: 24px; padding: 12px 44px;
        """)

        self.lbl_b_sub = QLabel("")
        self.lbl_b_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_b_sub.setWordWrap(True)
        self.lbl_b_sub.setStyleSheet("""
            font-size: 34px; font-weight: 700; color: #fed7aa;
            background: rgba(0, 0, 0, 160); border-radius: 16px; padding: 10px 30px;
        """)

        bco_lay.addWidget(self.lbl_b_main, alignment=Qt.AlignmentFlag.AlignCenter)
        bco_lay.addWidget(self.lbl_b_sub, alignment=Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.bingo_cover_page)

        # --- SAYFA 6: BINGO KONFETİ EKRANI ---
        self.bingo_web_view = QWebEngineView()
        self.bingo_web_view.page().setBackgroundColor(Qt.GlobalColor.black)
        self.bingo_web_view.loadFinished.connect(self._on_bingo_web_loaded)
        if os.path.exists(self.bingo_html_path):
            self.bingo_web_view.setUrl(QUrl.fromLocalFile(self.bingo_html_path))
        self.stack.addWidget(self.bingo_web_view)

        self._current_slide_pixmap = None
        self._custom_cover_pixmap = None
        self._k_cover_pixmap = None
        self._b_cover_pixmap = None
        QTimer.singleShot(50, self._rescale_all_images)

    def _on_bingo_web_loaded(self, ok):
        self.bingo_web_ready = ok
        if ok and self._pending_bingo_list is not None:
            self.sync_bingo_web(self._pending_bingo_list)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_F11:
            self.toggle_fullscreen_mode()
        elif event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.set_windowed_mode()
        else:
            super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.toggle_fullscreen_mode()

    def toggle_fullscreen_mode(self):
        if self.isFullScreen():
            self.set_windowed_mode()
        else:
            self.set_fullscreen_mode()

    def set_fullscreen_mode(self):
        self._drag_pos = None
        self.showFullScreen()
        QTimer.singleShot(120, self._rescale_all_images)

    def set_windowed_mode(self):
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, False)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.showNormal()
        self.resize(960, 540)
        self.activateWindow()
        QTimer.singleShot(80, self._rescale_all_images)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.isFullScreen():
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and not self.isFullScreen():
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w, h = self.width(), self.height()
        self.lower_third.setGeometry(40, h - 150, 760, 110)
        self.cover_text_overlay.setGeometry(0, 0, w, h)
        self.q_text_overlay.setGeometry(0, 0, w, h)
        self.k_cover_overlay.setGeometry(0, 0, w, h)
        self.b_cover_overlay.setGeometry(0, 0, w, h)
        self.lbl_slide_blur.setGeometry(0, 0, w, h)
        self.lbl_quiz_cover_blur.setGeometry(0, 0, w, h)
        self.lbl_k_cover_blur.setGeometry(0, 0, w, h)
        self.lbl_b_cover_blur.setGeometry(0, 0, w, h)
        self._rescale_all_images()
        self._relayout_quiz_texts()

    def _rescale_all_images(self):
        if self._idle_pixmap and not self._idle_pixmap.isNull():
            self.lbl_idle_bg.setPixmap(
                self._idle_pixmap.scaled(max(100, self.width()), max(100, self.height()), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            )
        self._rescale_slide_image()
        self._rescale_cover_image()
        self._rescale_k_cover_image()
        self._rescale_b_cover_image()
        self._relayout_quiz_texts()

    def show_idle(self):
        self.k_cover_player.stop()
        self.q_slide_player.stop()
        self.lower_third.hide()
        self.stack.setCurrentIndex(0)
        self._rescale_all_images()

    def show_quiz_cover(self, cover_title="", cover_subtitle="", custom_cover_path=""):
        self.k_cover_player.stop()
        self.q_slide_player.stop()
        self.lower_third.hide()
        self.stack.setCurrentIndex(1)
        self.cover_text_overlay.setGeometry(0, 0, self.width(), self.height())

        self.lbl_q_main.setText(cover_title.strip())
        self.lbl_q_main.setVisible(bool(cover_title.strip()))
        self.lbl_quiz_cover_sub.setText(cover_subtitle.strip())
        self.lbl_quiz_cover_sub.setVisible(bool(cover_subtitle.strip()))
        self.cover_text_overlay.raise_()

        if custom_cover_path and os.path.exists(custom_cover_path):
            pix = QPixmap(custom_cover_path)
            if not pix.isNull():
                self._custom_cover_pixmap = pix
                self.lbl_quiz_cover_blur.show()
                self.lbl_quiz_cover_img.show()
                QTimer.singleShot(30, self._rescale_cover_image)
                return
        self._custom_cover_pixmap = None
        self.lbl_quiz_cover_blur.hide()
        self.lbl_quiz_cover_img.hide()

    def _rescale_cover_image(self):
        if self._custom_cover_pixmap and not self._custom_cover_pixmap.isNull() and self.lbl_quiz_cover_img.isVisible():
            w, h = max(100, self.width()), max(100, self.height())
            self.lbl_quiz_cover_blur.setGeometry(0, 0, w, h)
            self.lbl_quiz_cover_blur.setPixmap(make_ambient_blur_pixmap(self._custom_cover_pixmap, w, h))
            self.lbl_quiz_cover_blur.lower()
            self.lbl_quiz_cover_img.setPixmap(
                self._custom_cover_pixmap.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            self.lbl_quiz_cover_img.raise_()
            self.cover_text_overlay.raise_()

    def show_visual_slide(self, slide_data):
        self.k_cover_player.stop()
        self.lower_third.hide()
        self.stack.setCurrentIndex(2)
        self.q_text_overlay.setGeometry(0, 0, self.width(), self.height())

        self._current_slide_texts = slide_data.get("texts", [])
        media_path = slide_data.get("image", "")
        is_video = bool(media_path and media_path.lower().endswith(VIDEO_EXTS))

        if is_video and os.path.exists(media_path):
            self._current_slide_pixmap = None
            self.lbl_slide_blur.hide()
            self.lbl_slide_image.hide()
            self.q_slide_video_widget.show()
            self.q_slide_audio.setVolume(0.0 if slide_data.get("muted", False) else 1.0)
            self.q_slide_player.setLoops(QMediaPlayer.Loops.Infinite if slide_data.get("loop", True) else 1)
            self.q_slide_player.setSource(QUrl.fromLocalFile(media_path))
            self.q_slide_player.play()
        else:
            self.q_slide_player.stop()
            self.q_slide_video_widget.hide()
            if media_path and os.path.exists(media_path):
                self._current_slide_pixmap = QPixmap(media_path)
                self.lbl_slide_blur.show()
                self.lbl_slide_image.show()
                QTimer.singleShot(20, self._rescale_slide_image)
            else:
                self._current_slide_pixmap = None
                self.lbl_slide_blur.hide()
                self.lbl_slide_image.hide()

        self._relayout_quiz_texts()

    def _rescale_slide_image(self):
        if not self._current_slide_pixmap or self._current_slide_pixmap.isNull() or not self.lbl_slide_image.isVisible():
            return
        w, h = max(100, self.width()), max(100, self.height())
        self.lbl_slide_blur.setGeometry(0, 0, w, h)
        self.lbl_slide_blur.setPixmap(make_ambient_blur_pixmap(self._current_slide_pixmap, w, h))
        self.lbl_slide_blur.lower()
        self.lbl_slide_image.setPixmap(
            self._current_slide_pixmap.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )
        self.lbl_slide_image.raise_()
        self.q_text_overlay.raise_()

    def _relayout_quiz_texts(self):
        for lbl in self._q_text_labels:
            lbl.deleteLater()
        self._q_text_labels.clear()

        if not self._current_slide_texts:
            self.q_text_overlay.hide()
            return

        w, h = max(200, self.width()), max(200, self.height())
        self.q_text_overlay.setGeometry(0, 0, w, h)
        self.q_text_overlay.show()
        scale = w / 1280.0

        for t in self._current_slide_texts:
            txt = t.get("text", "")
            if not txt.strip():
                continue
            lbl = QLabel(txt, self.q_text_overlay)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setWordWrap(True)

            px_size = max(14, int(t.get("size", 48) * scale))
            col = t.get("color", "#ffffff")
            bg = t.get("bg", "dark")

            if bg == "green":
                bg_css = "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #15803d, stop:1 #16a34a); border: 2px solid #86efac;"
            elif bg == "blue":
                bg_css = "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284c7, stop:1 #2563eb); border: 2px solid #7dd3fc;"
            elif bg == "none":
                bg_css = "background: transparent; border: none;"
            else:
                bg_css = "background: rgba(0, 0, 0, 200); border: 1px solid rgba(255, 255, 255, 70);"

            lbl.setStyleSheet(f"""
                font-size: {px_size}px; font-weight: 900; color: {col};
                {bg_css} border-radius: 16px; padding: 10px 26px;
            """)
            lbl.setMaximumWidth(int(w * 0.90))
            lbl.adjustSize()

            cx = int((t.get("x", 50.0) / 100.0) * w)
            cy = int((t.get("y", 85.0) / 100.0) * h)
            lbl.move(max(10, cx - lbl.width() // 2), max(10, cy - lbl.height() // 2))
            lbl.show()
            self._q_text_labels.append(lbl)

        self.q_text_overlay.raise_()

    def show_karaoke_cover(self, title_txt="", sub_txt="", media_path="", upnext_singer="", upnext_song=""):
        self.q_slide_player.stop()
        self.lower_third.hide()
        self.stack.setCurrentIndex(3)
        self.k_cover_overlay.setGeometry(0, 0, self.width(), self.height())

        self.lbl_k_main.setText(title_txt.strip())
        self.lbl_k_main.setVisible(bool(title_txt.strip()))
        self.lbl_k_sub.setText(sub_txt.strip())
        self.lbl_k_sub.setVisible(bool(sub_txt.strip()))

        if upnext_singer.strip():
            self.lbl_k_upnext.setText(f"🎤 SIRADAKİ: {upnext_singer.upper()}\n♪ {upnext_song}")
            self.lbl_k_upnext.show()
        else:
            self.lbl_k_upnext.hide()

        if media_path and os.path.exists(media_path):
            if media_path.lower().endswith(VIDEO_EXTS):
                self._k_cover_pixmap = None
                self.lbl_k_cover_blur.hide()
                self.lbl_k_cover_img.hide()
                self.k_cover_video_widget.show()
                self.k_cover_player.setSource(QUrl.fromLocalFile(media_path))
                self.k_cover_player.play()
                self.k_cover_overlay.raise_()
                return
            else:
                self.k_cover_player.stop()
                self.k_cover_video_widget.hide()
                pix = QPixmap(media_path)
                if not pix.isNull():
                    self._k_cover_pixmap = pix
                    self.lbl_k_cover_blur.show()
                    self.lbl_k_cover_img.show()
                    QTimer.singleShot(30, self._rescale_k_cover_image)
                    return

        self.k_cover_player.stop()
        self.k_cover_video_widget.hide()
        self._k_cover_pixmap = None
        self.lbl_k_cover_blur.hide()
        self.lbl_k_cover_img.hide()
        self.k_cover_overlay.raise_()

    def _rescale_k_cover_image(self):
        if self._k_cover_pixmap and not self._k_cover_pixmap.isNull() and self.lbl_k_cover_img.isVisible():
            w, h = max(100, self.width()), max(100, self.height())
            self.lbl_k_cover_blur.setGeometry(0, 0, w, h)
            self.lbl_k_cover_blur.setPixmap(make_ambient_blur_pixmap(self._k_cover_pixmap, w, h))
            self.lbl_k_cover_blur.lower()
            self.lbl_k_cover_img.setPixmap(
                self._k_cover_pixmap.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            self.lbl_k_cover_img.raise_()
            self.k_cover_overlay.raise_()

    def show_karaoke(self, singer, song_title):
        self.k_cover_player.stop()
        self.q_slide_player.stop()
        self.stack.setCurrentIndex(4)
        self.lbl_singer.setText(f"🎤 SAHNEDE: {singer.upper()}")
        self.lbl_song_title.setText(f"♪ {song_title}")
        self.lower_third.show()
        self.lower_third.raise_()

    def show_bingo_cover(self, title_txt="", sub_txt="", cover_path=""):
        self.k_cover_player.stop()
        self.q_slide_player.stop()
        self.lower_third.hide()
        self.stack.setCurrentIndex(5)
        self.b_cover_overlay.setGeometry(0, 0, self.width(), self.height())

        self.lbl_b_main.setText(title_txt.strip())
        self.lbl_b_main.setVisible(bool(title_txt.strip()))
        self.lbl_b_sub.setText(sub_txt.strip())
        self.lbl_b_sub.setVisible(bool(sub_txt.strip()))
        self.b_cover_overlay.raise_()

        if cover_path and os.path.exists(cover_path):
            pix = QPixmap(cover_path)
            if not pix.isNull():
                self._b_cover_pixmap = pix
                self.lbl_b_cover_blur.show()
                self.lbl_b_cover_img.show()
                QTimer.singleShot(30, self._rescale_b_cover_image)
                return
        self._b_cover_pixmap = None
        self.lbl_b_cover_blur.hide()
        self.lbl_b_cover_img.hide()

    def _rescale_b_cover_image(self):
        if self._b_cover_pixmap and not self._b_cover_pixmap.isNull() and self.lbl_b_cover_img.isVisible():
            w, h = max(100, self.width()), max(100, self.height())
            self.lbl_b_cover_blur.setGeometry(0, 0, w, h)
            self.lbl_b_cover_blur.setPixmap(make_ambient_blur_pixmap(self._b_cover_pixmap, w, h))
            self.lbl_b_cover_blur.lower()
            self.lbl_b_cover_img.setPixmap(
                self._b_cover_pixmap.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            self.lbl_b_cover_img.raise_()
            self.b_cover_overlay.raise_()

    def show_bingo_board_page(self, drawn_list):
        self.k_cover_player.stop()
        self.q_slide_player.stop()
        self.lower_third.hide()
        self.stack.setCurrentIndex(6)
        self.sync_bingo_web(drawn_list)

    def trigger_bingo_number_on_stage(self, num):
        self.k_cover_player.stop()
        self.q_slide_player.stop()
        self.lower_third.hide()
        self.stack.setCurrentIndex(6)
        if self.bingo_web_ready:
            self.bingo_web_view.page().runJavaScript(f"if(window.applyDrawnNumber) window.applyDrawnNumber({int(num)});")

    def sync_bingo_web(self, drawn_list):
        self._pending_bingo_list = list(drawn_list)
        if self.bingo_web_ready:
            js_arr = json.dumps(drawn_list)
            self.bingo_web_view.page().runJavaScript(f"if(window.syncFullState) window.syncFullState({js_arr});")


# =====================================================================
# DİYALOG PENCERESİ
# =====================================================================
class CoverEditDialog(QDialog):
    def __init__(self, title_txt="", sub_txt="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kapak Yazısı Ayarları")
        self.setFixedSize(450, 220)
        self.setStyleSheet("""
            QDialog { background-color: #130d2e; color: white; font-family: 'Segoe UI'; }
            QLineEdit { background: #1e1645; border: 1px solid #38bdf8; border-radius: 8px; padding: 10px; color: white; font-size: 14px; }
            QLabel { color: #e2e8f0; font-weight: bold; font-size: 13px; }
            QPushButton { background: #0284c7; color: white; border-radius: 8px; padding: 10px; font-weight: bold; }
        """)
        layout = QFormLayout(self)
        self.inp_title = QLineEdit(title_txt)
        self.inp_sub = QLineEdit(sub_txt)
        layout.addRow("Ana Başlık:", self.inp_title)
        layout.addRow("Alt Başlık:", self.inp_sub)
        btn_ok = QPushButton("Kapak Ekranına Uygula")
        btn_ok.clicked.connect(self.accept)
        layout.addRow(btn_ok)


# =====================================================================
# PYTHON <-> HTML5 KÖPRÜSÜ
# =====================================================================
class PyBridge(QObject):
    def __init__(self, app_ref):
        super().__init__()
        self.app = app_ref

    @pyqtSlot()
    def requestInitialState(self):
        self.app.push_state_to_ui()

    @pyqtSlot(int, int)
    def move_window(self, dx, dy):
        self.app.move(self.app.x() + dx, self.app.y() + dy)

    @pyqtSlot()
    def win_minimize(self):
        self.app.showMinimized()

    @pyqtSlot()
    def win_maximize(self):
        self.app.showNormal() if self.app.isMaximized() else self.app.showMaximized()

    @pyqtSlot()
    def win_close(self):
        self.app.close()

    @pyqtSlot()
    def scan_screens(self):
        self.app.setup_second_screen(auto=False)

    @pyqtSlot()
    def check_updates(self):
        self.app.start_update_check(silent=False)

    @pyqtSlot()
    def open_stage(self):
        self.app.open_stage_window_manual()

    @pyqtSlot(bool)
    def toggle_mirror(self, checked):
        if checked:
            self.app.open_stage_window_manual()
        else:
            self.app.stage.hide()
        self.app.push_state_to_ui()

    @pyqtSlot(str)
    def set_quality_mode(self, mode):
        if mode in ("low", "medium", "high"):
            self.app.data["quality_mode"] = mode
            self.app.save_data()
            self.app.push_state_to_ui()

    @pyqtSlot()
    def ctrl_play(self):
        if self.app.active_mode == "karaoke":
            self.app.media_player.play()
            self.app.mini_player.play()
        elif self.app.active_mode == "quiz":
            self.app.quiz_push_slide()
        elif self.app.active_mode == "bingo":
            self.app.bingo_push_board()

    @pyqtSlot()
    def ctrl_pause(self):
        if self.app.active_mode == "karaoke":
            if self.app.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self.app.media_player.pause()
                self.app.mini_player.pause()
            else:
                self.app.media_player.play()
                self.app.mini_player.play()

    @pyqtSlot()
    def ctrl_stop(self):
        self.app.stop_all()

    @pyqtSlot()
    def ctrl_prev(self):
        if self.app.active_mode == "quiz":
            self.app.quiz_prev()
        elif self.app.active_mode in ("karaoke", "karaoke_cover") and self.app.selected_q_idx > 0:
            self.app.selected_q_idx -= 1
            self.app.karaoke_play()

    @pyqtSlot()
    def ctrl_next(self):
        if self.app.active_mode == "quiz":
            self.app.quiz_next()
        elif self.app.active_mode in ("karaoke", "karaoke_cover"):
            if self.app.selected_q_idx + 1 < len(self.app.data["karaoke_queue"]):
                self.app.selected_q_idx += 1
                self.app.karaoke_play()
        elif self.app.active_mode in ("bingo", "bingo_cover"):
            self.app.bingo_draw()

    @pyqtSlot(int)
    def quiz_select_pack(self, idx):
        self.app.selected_pack_idx = idx
        self.app.selected_slide_idx = 0
        self.app.push_state_to_ui()

    @pyqtSlot(int)
    def quiz_select_slide(self, idx):
        self.app.selected_slide_idx = idx
        self.app.push_state_to_ui()

    @pyqtSlot()
    def quiz_new_pack(self):
        name, ok = QInputDialog.getText(self.app, "Yeni Quiz Paketi", "Quiz Başlığı:")
        if ok and name.strip():
            self.app.data["visual_quizzes"].append({"title": name.strip(), "slides": []})
            self.app.selected_pack_idx = len(self.app.data["visual_quizzes"]) - 1
            self.app.selected_slide_idx = 0
            self.app.save_data()
            self.app.push_state_to_ui()

    @pyqtSlot()
    def quiz_del_pack(self):
        packs = self.app.data["visual_quizzes"]
        if packs:
            del packs[self.app.selected_pack_idx]
            self.app.selected_pack_idx = max(0, self.app.selected_pack_idx - 1)
            self.app.selected_slide_idx = 0
            self.app.save_data()
            self.app.push_state_to_ui()

    @pyqtSlot()
    def quiz_add_media(self):
        packs = self.app.data["visual_quizzes"]
        if not packs:
            self.quiz_new_pack()
            if not self.app.data["visual_quizzes"]:
                return
        files, _ = QFileDialog.getOpenFileNames(
            self.app, "Quiz Görsel veya Videolarını Seç", "",
            "Medya (*.png *.jpg *.jpeg *.webp *.bmp *.mp4 *.mkv *.avi *.mov *.webm)"
        )
        if files:
            slides = packs[self.app.selected_pack_idx]["slides"]
            for f in files:
                slides.append({
                    "image": f,
                    "texts": [],
                    "loop": True,
                    "muted": False
                })
            self.app.selected_slide_idx = len(slides) - 1
            self.app.save_data()
            self.app.push_state_to_ui()

    @pyqtSlot()
    def quiz_add_blank_slide(self):
        packs = self.app.data["visual_quizzes"]
        if not packs:
            self.quiz_new_pack()
            if not self.app.data["visual_quizzes"]:
                return
        slides = packs[self.app.selected_pack_idx]["slides"]
        slides.append({
            "image": "",
            "texts": [{"text": "SORU METNİ", "x": 50, "y": 50, "size": 64, "color": "#ffffff", "bg": "none"}],
            "loop": True,
            "muted": False
        })
        self.app.selected_slide_idx = len(slides) - 1
        self.app.save_data()
        self.app.push_state_to_ui()

    @pyqtSlot()
    def quiz_change_slide_media(self):
        packs = self.app.data["visual_quizzes"]
        if not packs or not packs[self.app.selected_pack_idx]["slides"]:
            return
        path, _ = QFileDialog.getOpenFileName(
            self.app, "Slayt Görseli veya Videosu Seç", "",
            "Medya (*.png *.jpg *.jpeg *.webp *.bmp *.mp4 *.mkv *.avi *.mov *.webm)"
        )
        if path:
            slide = packs[self.app.selected_pack_idx]["slides"][self.app.selected_slide_idx]
            slide["image"] = path
            slide.setdefault("loop", True)
            slide.setdefault("muted", False)
            self.app.save_data()
            self.app.push_state_to_ui()
            if self.app.active_mode == "quiz":
                self.quiz_push_slide()

    @pyqtSlot()
    def quiz_duplicate_slide(self):
        packs = self.app.data["visual_quizzes"]
        if not packs or not packs[self.app.selected_pack_idx]["slides"]:
            return
        slides = packs[self.app.selected_pack_idx]["slides"]
        cloned = copy.deepcopy(slides[self.app.selected_slide_idx])
        slides.insert(self.app.selected_slide_idx + 1, cloned)
        self.app.selected_slide_idx += 1
        self.app.save_data()
        self.app.push_state_to_ui()

    @pyqtSlot(str)
    def quiz_update_slide_design(self, payload_json):
        packs = self.app.data["visual_quizzes"]
        if not packs or not packs[self.app.selected_pack_idx]["slides"]:
            return
        slide = packs[self.app.selected_pack_idx]["slides"][self.app.selected_slide_idx]
        obj = json.loads(payload_json)
        slide["texts"] = obj.get("texts", [])
        slide["loop"] = bool(obj.get("loop", True))
        slide["muted"] = bool(obj.get("muted", False))
        self.app.save_data()
        if self.app.active_mode == "quiz":
            self.app.stage._current_slide_texts = slide["texts"]
            self.app.stage._relayout_quiz_texts()
            self.app.stage.q_slide_audio.setVolume(0.0 if slide["muted"] else 1.0)
            self.app.stage.q_slide_player.setLoops(QMediaPlayer.Loops.Infinite if slide["loop"] else 1)

    @pyqtSlot(int)
    def quiz_move_slide(self, d):
        packs = self.app.data["visual_quizzes"]
        if not packs:
            return
        slides = packs[self.app.selected_pack_idx]["slides"]
        idx = self.app.selected_slide_idx
        if 0 <= idx + d < len(slides):
            slides[idx], slides[idx + d] = slides[idx + d], slides[idx]
            self.app.selected_slide_idx = idx + d
            self.app.save_data()
            self.app.push_state_to_ui()

    @pyqtSlot()
    def quiz_del_slide(self):
        packs = self.app.data["visual_quizzes"]
        if packs and packs[self.app.selected_pack_idx]["slides"]:
            del packs[self.app.selected_pack_idx]["slides"][self.app.selected_slide_idx]
            self.app.selected_slide_idx = max(0, self.app.selected_slide_idx - 1)
            self.app.save_data()
            self.app.push_state_to_ui()

    @pyqtSlot()
    def quiz_push_cover(self):
        self.app.ensure_stage_open()
        self.app.media_player.stop()
        self.app.mini_player.stop()
        self.app.mini_video_widget.hide()
        self.app.active_mode = "quiz_cover"
        self.app.stage.show_quiz_cover(
            self.app.data.get("quiz_cover_title", "QUIZ NIGHT"),
            self.app.data.get("quiz_cover_subtitle", ""),
            self.app.data.get("quiz_cover_image", "")
        )
        self.app.push_state_to_ui()

    @pyqtSlot()
    def quiz_choose_cover(self):
        path, _ = QFileDialog.getOpenFileName(self.app, "Quiz Kapak Görseli", "", "Görseller (*.png *.jpg *.jpeg *.webp)")
        if path:
            self.app.data["quiz_cover_image"] = path
            self.app.save_data()
            self.quiz_push_cover()

    @pyqtSlot()
    def quiz_edit_cover_text(self):
        dlg = CoverEditDialog(self.app.data.get("quiz_cover_title", "QUIZ NIGHT"), self.app.data.get("quiz_cover_subtitle", ""), self.app)
        if dlg.exec():
            self.app.data["quiz_cover_title"] = dlg.inp_title.text()
            self.app.data["quiz_cover_subtitle"] = dlg.inp_sub.text()
            self.app.save_data()
            self.quiz_push_cover()

    @pyqtSlot()
    def quiz_push_slide(self):
        packs = self.app.data["visual_quizzes"]
        if not packs or not packs[self.app.selected_pack_idx]["slides"]:
            return
        self.app.ensure_stage_open()
        self.app.media_player.stop()
        self.app.mini_player.stop()
        self.app.mini_video_widget.hide()
        self.app.active_mode = "quiz"
        slide = packs[self.app.selected_pack_idx]["slides"][self.app.selected_slide_idx]
        self.app.stage.show_visual_slide(slide)
        self.app.push_state_to_ui()

    @pyqtSlot()
    def quiz_next(self):
        packs = self.app.data["visual_quizzes"]
        if packs and self.app.selected_slide_idx + 1 < len(packs[self.app.selected_pack_idx]["slides"]):
            self.app.selected_slide_idx += 1
            self.quiz_push_slide()

    @pyqtSlot()
    def quiz_prev(self):
        if self.app.selected_slide_idx > 0:
            self.app.selected_slide_idx -= 1
            self.quiz_push_slide()

    @pyqtSlot(str)
    def karaoke_download_yt(self, url):
        save_dir = os.path.join(self.app.app_dir, "karaoke_arsivi")
        self.yt_worker = YoutubeDownloadThread(url, save_dir)
        self.yt_worker.finished_signal.connect(self._on_yt_finished)
        self.yt_worker.start()

    def _on_yt_finished(self, ok, msg, title, file_path):
        if ok and file_path and os.path.exists(file_path):
            existing = {s["path"] for s in self.app.data["karaoke_library"]}
            if file_path not in existing:
                self.app.data["karaoke_library"].append({"title": title, "path": file_path})
                self.app.save_data()
            self.app.push_state_to_ui()
        safe_msg = json.dumps(msg)
        self.app.web_view.page().runJavaScript(
            f"if(window.onYoutubeDownloadDone) window.onYoutubeDownloadDone({str(ok).lower()}, {safe_msg});"
        )

    @pyqtSlot()
    def karaoke_add_folder(self):
        folder = QFileDialog.getExistingDirectory(self.app, "Karaoke Klasörü Seç")
        if not folder:
            return
        existing = {s["path"] for s in self.app.data["karaoke_library"]}
        for root, _, files in os.walk(folder):
            for f in files:
                if f.lower().endswith(VIDEO_EXTS):
                    fp = os.path.join(root, f)
                    if fp not in existing:
                        self.app.data["karaoke_library"].append({"title": os.path.splitext(f)[0], "path": fp})
                        existing.add(fp)
        self.app.save_data()
        self.app.push_state_to_ui()

    @pyqtSlot()
    def karaoke_add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self.app, "Karaoke Videoları Seç", "", "Videolar (*.mp4 *.mkv *.avi *.mov *.webm)")
        if files:
            existing = {s["path"] for s in self.app.data["karaoke_library"]}
            for f in files:
                if f not in existing:
                    self.app.data["karaoke_library"].append({"title": os.path.splitext(os.path.basename(f))[0], "path": f})
            self.app.save_data()
            self.app.push_state_to_ui()

    @pyqtSlot(int)
    def karaoke_del_lib(self, idx):
        lib = self.app.data["karaoke_library"]
        if 0 <= idx < len(lib):
            del lib[idx]
        else:
            self.app.data["karaoke_library"] = []
        self.app.save_data()
        self.app.push_state_to_ui()

    @pyqtSlot(str)
    def karaoke_enqueue(self, payload_json):
        obj = json.loads(payload_json)
        lib_idx = obj.get("libIdx", -1)
        lib = self.app.data["karaoke_library"]
        if 0 <= lib_idx < len(lib):
            singer = obj.get("singer", "").strip() or "Misafir"
            song = lib[lib_idx]
            self.app.data["karaoke_queue"].append({"singer": singer, "title": song["title"], "path": song["path"]})
            self.app.save_data()
            self.app.push_state_to_ui()

    @pyqtSlot(int)
    def karaoke_select_q(self, idx):
        self.app.selected_q_idx = idx
        self.app.push_state_to_ui()

    @pyqtSlot(int)
    def karaoke_move_q(self, d):
        q = self.app.data["karaoke_queue"]
        idx = self.app.selected_q_idx
        if 0 <= idx < len(q) and 0 <= idx + d < len(q):
            q[idx], q[idx + d] = q[idx + d], q[idx]
            self.app.selected_q_idx = idx + d
            self.app.save_data()
            self.app.push_state_to_ui()

    @pyqtSlot()
    def karaoke_edit_q(self):
        q = self.app.data["karaoke_queue"]
        idx = self.app.selected_q_idx
        if 0 <= idx < len(q):
            name, ok = QInputDialog.getText(self.app, "İsim Düzenle", "Söyleyecek Kişi:", text=q[idx]["singer"])
            if ok and name.strip():
                q[idx]["singer"] = name.strip()
                self.app.save_data()
                self.app.push_state_to_ui()

    @pyqtSlot()
    def karaoke_del_q(self):
        q = self.app.data["karaoke_queue"]
        if 0 <= self.app.selected_q_idx < len(q):
            del q[self.app.selected_q_idx]
            self.app.selected_q_idx = max(0, self.app.selected_q_idx - 1)
            self.app.save_data()
            self.app.push_state_to_ui()

    @pyqtSlot()
    def karaoke_clear_q(self):
        self.app.data["karaoke_queue"] = []
        self.app.selected_q_idx = 0
        self.app.save_data()
        self.app.push_state_to_ui()

    @pyqtSlot(bool)
    def karaoke_push_cover(self, announce_next):
        self.app.ensure_stage_open()
        self.app.media_player.stop()
        self.app.mini_player.stop()
        self.app.mini_video_widget.hide()
        self.app.active_mode = "karaoke_cover"
        singer, song = "", ""
        q = self.app.data["karaoke_queue"]
        if announce_next and 0 <= self.app.selected_q_idx < len(q):
            singer = q[self.app.selected_q_idx]["singer"]
            song = q[self.app.selected_q_idx]["title"]
        self.app.stage.show_karaoke_cover(
            self.app.data.get("karaoke_cover_title", "KARAOKE NIGHT"),
            self.app.data.get("karaoke_cover_subtitle", ""),
            self.app.data.get("karaoke_cover_media", ""),
            upnext_singer=singer, upnext_song=song
        )
        self.app.push_state_to_ui()

    @pyqtSlot()
    def karaoke_choose_cover(self):
        path, _ = QFileDialog.getOpenFileName(self.app, "Karaoke Kapak Medyası", "", "Görsel/Video (*.png *.jpg *.jpeg *.webp *.mp4 *.mkv *.webm)")
        if path:
            self.app.data["karaoke_cover_media"] = path
            self.app.save_data()
            self.karaoke_push_cover(False)

    @pyqtSlot()
    def karaoke_edit_cover_text(self):
        dlg = CoverEditDialog(self.app.data.get("karaoke_cover_title", "KARAOKE NIGHT"), self.app.data.get("karaoke_cover_subtitle", ""), self.app)
        if dlg.exec():
            self.app.data["karaoke_cover_title"] = dlg.inp_title.text()
            self.app.data["karaoke_cover_subtitle"] = dlg.inp_sub.text()
            self.app.save_data()
            self.karaoke_push_cover(False)

    @pyqtSlot()
    def karaoke_play(self):
        self.app.karaoke_play()

    @pyqtSlot()
    def karaoke_stop(self):
        self.karaoke_push_cover(False)

    @pyqtSlot(int)
    def karaoke_seek(self, permille):
        dur = self.app.media_player.duration()
        if dur > 0:
            pos_ms = int((permille / 1000.0) * dur)
            self.app.media_player.setPosition(pos_ms)
            self.app.mini_player.setPosition(pos_ms)

    @pyqtSlot()
    def bingo_push_cover(self):
        self.app.ensure_stage_open()
        self.app.media_player.stop()
        self.app.mini_player.stop()
        self.app.mini_video_widget.hide()
        self.app.active_mode = "bingo_cover"
        self.app.stage.show_bingo_cover(
            self.app.data.get("bingo_cover_title", "BINGO BANGO"),
            self.app.data.get("bingo_cover_subtitle", ""),
            self.app.data.get("bingo_cover_image", "")
        )
        self.app.push_state_to_ui()

    @pyqtSlot()
    def bingo_choose_cover(self):
        path, _ = QFileDialog.getOpenFileName(self.app, "Bingo Kapak Görseli", "", "Görseller (*.png *.jpg *.jpeg *.webp)")
        if path:
            self.app.data["bingo_cover_image"] = path
            self.app.save_data()
            self.bingo_push_cover()

    @pyqtSlot()
    def bingo_edit_cover_text(self):
        dlg = CoverEditDialog(self.app.data.get("bingo_cover_title", "BINGO BANGO"), self.app.data.get("bingo_cover_subtitle", ""), self.app)
        if dlg.exec():
            self.app.data["bingo_cover_title"] = dlg.inp_title.text()
            self.app.data["bingo_cover_subtitle"] = dlg.inp_sub.text()
            self.app.save_data()
            self.bingo_push_cover()

    @pyqtSlot()
    def bingo_push_board(self):
        self.app.ensure_stage_open()
        self.app.media_player.stop()
        self.app.mini_player.stop()
        self.app.mini_video_widget.hide()
        self.app.active_mode = "bingo"
        self.app.stage.show_bingo_board_page(self.app.data.get("bingo_drawn", []))
        self.app.push_state_to_ui()

    @pyqtSlot()
    def bingo_draw(self):
        self.app.bingo_draw()

    @pyqtSlot()
    def bingo_reset(self):
        self.app.data["bingo_drawn"] = []
        self.app.save_data()
        self.app.stage.sync_bingo_web([])
        self.app.push_state_to_ui()


# =====================================================================
# ANA KONTROL MERKEZİ PENCERESİ
# =====================================================================
class EntertainmentControlCenter(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"SelfControl Live Suite v{APP_VERSION}")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.resize(1380, 835)

        self.app_dir = get_app_dir()
        assets_dir = os.path.join(self.app_dir, "assets")
        self.data_file = os.path.join(self.app_dir, "data.json")
        self.control_html = os.path.join(self.app_dir, "control_ui.html")
        self.bingo_html = os.path.join(self.app_dir, "bingo_stage.html")
        self.stage_idle_img = find_asset(assets_dir, "stage_idle")
        self.app_icon_path = os.path.join(self.app_dir, "icon.png")

        if os.path.exists(self.app_icon_path):
            self.setWindowIcon(QIcon(self.app_icon_path))

        self.data = self.load_data()

        self.active_mode = None
        self.selected_pack_idx = 0
        self.selected_slide_idx = 0
        self.selected_q_idx = 0
        self.elapsed_seconds = 0
        self.screen_status_text = "Hazır"
        self._silent_update_check = True

        self.stage = StageWindow(self.bingo_html, self.stage_idle_img, self.app_icon_path)
        self.media_player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.media_player.setAudioOutput(self.audio_output)
        self.media_player.setVideoOutput(self.stage.video_widget)
        self.audio_output.setVolume(1.0)
        self.media_player.mediaStatusChanged.connect(self.on_media_status_changed)
        self.media_player.positionChanged.connect(self.on_video_pos)

        self.web_view = QWebEngineView()
        self.web_view.page().setBackgroundColor(Qt.GlobalColor.black)
        self.channel = QWebChannel()
        self.bridge = PyBridge(self)
        self.channel.registerObject("pyBridge", self.bridge)
        self.web_view.page().setWebChannel(self.channel)
        self.web_view.setUrl(QUrl.fromLocalFile(self.control_html))
        self.setCentralWidget(self.web_view)

        self.mini_video_widget = QVideoWidget(self)
        self.mini_video_widget.setStyleSheet("background-color: black;")
        self.mini_video_widget.hide()

        self.mini_player = QMediaPlayer()
        self.mini_audio = QAudioOutput()
        self.mini_audio.setVolume(0.0)
        self.mini_player.setAudioOutput(self.mini_audio)
        self.mini_player.setVideoOutput(self.mini_video_widget)

        self.setup_second_screen(auto=True)
        self.stage.sync_bingo_web(self.data.get("bingo_drawn", []))

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.on_tick)
        self.clock_timer.start(1000)

        QTimer.singleShot(4000, lambda: self.start_update_check(silent=True))

    def start_update_check(self, silent=False):
        self._silent_update_check = silent
        self.upd_checker = GithubCheckThread()
        self.upd_checker.result_signal.connect(self._on_update_checked)
        self.upd_checker.start()

    def _on_update_checked(self, has_new, latest_ver, zip_url, notes, err):
        if err:
            if not self._silent_update_check:
                QMessageBox.information(
                    self, "Sürüm Kontrolü",
                    f"Mevcut Sürüm: v{APP_VERSION}\nGitHub bağlantısı kurulamadı veya repo ayarlanmadı.\n\nDetay: {err}"
                )
            return

        if not has_new:
            if not self._silent_update_check:
                QMessageBox.information(self, "Güncel", f"Uygulamanız en güncel sürümde (v{APP_VERSION}).")
            return

        ans = QMessageBox.question(
            self,
            f"Yeni Sürüm Mevcut (v{latest_ver})",
            f"Mevcut Sürüm: v{APP_VERSION}\nYeni Sürüm: v{latest_ver}\n\nYenilikler:\n{notes[:300]}\n\n"
            "Kayıtlı verileriniz (data.json ve arşivler) korunarak otomatik güncellensin mi?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if ans == QMessageBox.StandardButton.Yes and zip_url:
            self.upd_installer = GithubInstallThread(zip_url, self.app_dir)
            self.upd_installer.done_signal.connect(self._on_update_installed)
            self.upd_installer.start()

    def _on_update_installed(self, ok, msg):
        if ok and msg == "RESTART_EXE":
            self.close()
        elif ok:
            QMessageBox.information(self, "Güncelleme Başarılı", msg)
        else:
            QMessageBox.warning(self, "Güncelleme Hatası", msg)

    def load_data(self):
        default_data = {
            "quality_mode": "high",
            "quiz_cover_image": "", "quiz_cover_title": "QUIZ NIGHT", "quiz_cover_subtitle": "Hazırsanız İlk Görsel Geliyor...",
            "visual_quizzes": [{"title": "Şehir Tahmin Quiz (Örnek)", "slides": []}, {"title": "Karikatür Ünlü Quiz (Örnek)", "slides": []}],
            "karaoke_cover_media": "", "karaoke_cover_title": "KARAOKE NIGHT", "karaoke_cover_subtitle": "Mikrofon Senin! Şarkını Seç, Sahneye Gel...",
            "karaoke_library": [], "karaoke_queue": [],
            "bingo_cover_image": "", "bingo_cover_title": "BINGO BANGO", "bingo_cover_subtitle": "Kartlarınızı Hazırlayın! Büyük Ödül Başlıyor...",
            "bingo_drawn": []
        }
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    for k, v in default_data.items():
                        d.setdefault(k, v)
                    for pk in d.get("visual_quizzes", []):
                        for sl in pk.get("slides", []):
                            if "texts" not in sl:
                                cap = sl.get("caption", "").strip()
                                sl["texts"] = [{
                                    "text": cap,
                                    "x": 50,
                                    "y": 86,
                                    "size": 46,
                                    "color": "#ffffff",
                                    "bg": "green" if sl.get("is_answer") else "dark"
                                }] if cap else []
                            sl.setdefault("loop", True)
                            sl.setdefault("muted", False)
                    return d
            except Exception:
                pass
        return default_data

    def save_data(self):
        with open(self.data_file, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def setup_second_screen(self, auto=True):
        screens = QGuiApplication.screens()
        if len(screens) > 1:
            self.stage.setWindowFlags(Qt.WindowType.FramelessWindowHint)
            self.stage.setGeometry(screens[1].geometry())
            self.stage.showFullScreen()
            QTimer.singleShot(120, self.stage._rescale_all_images)
            self.screen_status_text = "2. Ekran Bağlı"
        else:
            self.screen_status_text = "Hazır"
            if not auto:
                self.open_stage_window_manual()
        self.push_state_to_ui()

    def open_stage_window_manual(self):
        screens = QGuiApplication.screens()
        if len(screens) > 1:
            self.stage.setWindowFlags(Qt.WindowType.FramelessWindowHint)
            self.stage.setGeometry(screens[1].geometry())
            self.stage.showFullScreen()
            QTimer.singleShot(120, self.stage._rescale_all_images)
        else:
            self.stage.set_windowed_mode()
        self.push_state_to_ui()

    def ensure_stage_open(self):
        if not self.stage.isVisible():
            self.open_stage_window_manual()

    def _update_mini_monitor_geometry(self):
        js = """
        (() => {
            const view = document.getElementById('view-karaoke');
            const box = document.getElementById('k-monitor-box');
            if (!view || !view.classList.contains('active') || !box) return null;
            const r = box.getBoundingClientRect();
            return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
        })();
        """
        def _apply_rect(rect):
            if rect and rect.get("w", 0) > 10 and self.active_mode == "karaoke":
                self.mini_video_widget.setGeometry(rect["x"], rect["y"], rect["w"], rect["h"])
                self.mini_video_widget.show()
                self.mini_video_widget.raise_()
            else:
                self.mini_video_widget.hide()
        self.web_view.page().runJavaScript(js, _apply_rect)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "mini_video_widget") and self.mini_video_widget.isVisible():
            QTimer.singleShot(30, self._update_mini_monitor_geometry)

    def karaoke_play(self):
        q = self.data["karaoke_queue"]
        if not q or not (0 <= self.selected_q_idx < len(q)):
            return
        item = q[self.selected_q_idx]
        if not os.path.exists(item["path"]):
            return
        self.ensure_stage_open()
        self.active_mode = "karaoke"
        url_obj = QUrl.fromLocalFile(item["path"])
        self.media_player.setSource(url_obj)
        self.stage.show_karaoke(item["singer"], item["title"])
        self.media_player.play()

        self.mini_player.setSource(url_obj)
        self.mini_player.play()
        QTimer.singleShot(80, self._update_mini_monitor_geometry)
        self.push_state_to_ui()

    def bingo_draw(self):
        drawn = self.data.get("bingo_drawn", [])
        rem = [n for n in range(1, 91) if n not in drawn]
        if not rem:
            return
        self.ensure_stage_open()
        self.media_player.stop()
        self.mini_player.stop()
        self.mini_video_widget.hide()
        self.active_mode = "bingo"
        num = random.choice(rem)
        drawn.append(num)
        self.data["bingo_drawn"] = drawn
        self.save_data()
        self.stage.trigger_bingo_number_on_stage(num)
        self.push_state_to_ui()

    def stop_all(self):
        self.media_player.stop()
        self.mini_player.stop()
        self.mini_video_widget.hide()
        self.active_mode = None
        self.stage.show_idle()
        self.push_state_to_ui()

    def on_media_status_changed(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia and self.active_mode == "karaoke":
            self.bridge.karaoke_push_cover(False)

    def on_video_pos(self, pos):
        dur = self.media_player.duration()
        rem = max(0, dur - pos)
        permille = int((pos / dur) * 1000) if dur > 0 else 0
        self.web_view.page().runJavaScript(
            f"if(window.updateVideoProgress) window.updateVideoProgress('{format_ms(pos)}', '-{format_ms(rem)}', {permille});"
        )

    def _send_pixmap_to_monitor(self, pix):
        if not pix or pix.isNull():
            return
        q_mode = self.data.get("quality_mode", "high")
        if q_mode == "low":
            w, h, jpeg_q = 320, 180, 55
        elif q_mode == "medium":
            w, h, jpeg_q = 480, 270, 72
        else:
            w, h, jpeg_q = 640, 360, 88

        scaled = pix.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        scaled.save(buf, "JPEG", jpeg_q)
        b64 = base64.b64encode(buf.data()).decode("ascii")
        self.web_view.page().runJavaScript(
            f"if(window.updateStageMonitor) window.updateStageMonitor('data:image/jpeg;base64,{b64}');"
        )

    def on_tick(self):
        if self.active_mode:
            self.elapsed_seconds += 1
            h, m, s = self.elapsed_seconds // 3600, (self.elapsed_seconds % 3600) // 60, self.elapsed_seconds % 60
            self.web_view.page().runJavaScript(
                f"const el = document.getElementById('ft-time'); if(el) el.innerText = 'Ekran Süresi: {h:02d}:{m:02d}:{s:02d}';"
            )
            if self.active_mode == "karaoke":
                self._update_mini_monitor_geometry()
            else:
                self.mini_video_widget.hide()
                q_mode = self.data.get("quality_mode", "high")
                if self.stage.isVisible() and (q_mode != "low" or self.elapsed_seconds % 2 == 0):
                    self._send_pixmap_to_monitor(self.stage.grab())

    def push_state_to_ui(self):
        packs = self.data["visual_quizzes"]
        quizzes_dto = []
        for p in packs:
            slides_dto = []
            for s in p.get("slides", []):
                media_p = s.get("image", "")
                exists = bool(media_p and os.path.exists(media_p))
                is_vid = bool(media_p and media_p.lower().endswith(VIDEO_EXTS))
                slides_dto.append({
                    "texts": s.get("texts", []),
                    "loop": s.get("loop", True),
                    "muted": s.get("muted", False),
                    "media_type": "video" if is_vid else "image",
                    "filename": os.path.basename(media_p) if media_p else "",
                    "url": QUrl.fromLocalFile(media_p).toString() if exists else ""
                })
            quizzes_dto.append({"title": p["title"], "slides": slides_dto})

        h, m, s = self.elapsed_seconds // 3600, (self.elapsed_seconds % 3600) // 60, self.elapsed_seconds % 60
        drawn = self.data.get("bingo_drawn", [])
        q = self.data["karaoke_queue"]

        now_playing = "Şu An Çalan Şarkı: -"
        event_status = "Etkinlik Durumu: Hazır"
        active_ev, detail_inf, count_inf, pv_txt, k_stage_inf = "-", "-", "-", "YAYINDA", ""

        if self.active_mode in ("quiz", "quiz_cover") and packs:
            pk = packs[min(self.selected_pack_idx, len(packs) - 1)]
            active_ev = pk["title"]
            detail_inf = f"Slayt {self.selected_slide_idx + 1} / {len(pk['slides'])}"
            now_playing = f"Aktif Quiz: {pk['title']}"
            event_status = "Etkinlik Durumu: Quiz Yayında"
            pv_txt = f"❓ QUIZ YAYINDA<br>{pk['title']}<br>({detail_inf})"
        elif self.active_mode in ("karaoke", "karaoke_cover"):
            active_ev = "Karaoke Gecesi"
            count_inf = f"{len(q)} Kişi Sırada"
            if 0 <= self.selected_q_idx < len(q):
                cur = q[self.selected_q_idx]
                detail_inf = cur["singer"]
                now_playing = f"Şu An Çalan Şarkı: {cur['singer']} - {cur['title']}"
                k_stage_inf = f"🎤 SAHNEDE:<br><b>{cur['singer']}</b><br>♪ {cur['title']}"
                pv_txt = f"🎤 KARAOKE<br>{cur['singer']}<br>♪ {cur['title']}"
            event_status = "Etkinlik Durumu: Karaoke Yayında"
        elif self.active_mode in ("bingo", "bingo_cover"):
            last = drawn[-1] if drawn else "-"
            active_ev = "Bingo Bango"
            detail_inf = f"Son Sayı: {last}"
            count_inf = f"{len(drawn)} / 90 Çekildi"
            now_playing = f"Bingo Bango: Son Sayı [ {last} ]"
            event_status = "Etkinlik Durumu: Bingo Yayında"
            pv_txt = f"🎱 BINGO BANGO<br>Son Çıkan: {last}<br>({len(drawn)} / 90)"

        state_payload = {
            "app_version": APP_VERSION,
            "quality_mode": self.data.get("quality_mode", "high"),
            "visual_quizzes": quizzes_dto,
            "selected_pack_idx": self.selected_pack_idx,
            "selected_slide_idx": self.selected_slide_idx,
            "karaoke_library": self.data["karaoke_library"],
            "karaoke_queue": q,
            "selected_q_idx": self.selected_q_idx,
            "karaoke_stage_info": k_stage_inf,
            "bingo_drawn": drawn,
            "active_mode": self.active_mode,
            "stage_visible": self.stage.isVisible(),
            "screen_status": self.screen_status_text,
            "now_playing": now_playing,
            "event_status": event_status,
            "screen_time": f"{h:02d}:{m:02d}:{s:02d}",
            "active_event": active_ev,
            "detail_info": detail_inf,
            "count_info": count_inf,
            "preview_text": pv_txt
        }
        js = f"if(window.updateFromPython) window.updateFromPython({json.dumps(state_payload)});"
        self.web_view.page().runJavaScript(js)

    def closeEvent(self, event):
        self.stage.k_cover_player.stop()
        self.stage.q_slide_player.stop()
        self.media_player.stop()
        self.mini_player.stop()
        self.stage.close()
        super().closeEvent(event)


if __name__ == "__main__":
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    win = EntertainmentControlCenter()
    win.show()
    sys.exit(app.exec())