import sys
import time
import random
from datetime import datetime, timedelta
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QFrame, QSizePolicy, QSystemTrayIcon,
    QMenu, QStyle, QDialog, QCheckBox
)
from PyQt6.QtCore import (
    Qt, QThread, pyqtSignal, QTimer, QSize, QPoint,
    QPropertyAnimation, QEasingCurve
)
from PyQt6.QtGui import (
    QFont, QColor, QPalette, QPainter, QPen,
    QBrush, QIcon, QPixmap
)
import pyqtgraph as pg
from bleak import BleakScanner, BleakClient

# 心率服务UUID和特征值UUID
HR_SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"
HR_CHAR_UUID = "00002a37-0000-1000-8000-00805f9b34fb"


# 心率状态判断规则
def get_heart_rate_status(hr):
    if hr < 50:
        return "心率偏缓", "压力极低", "深度放松"
    elif 50 <= hr <= 70:
        return "理想静息心率", "压力低", "平静稳定"
    elif 71 <= hr <= 90:
        return "正常日常状态", "压力正常", "专注平稳"
    elif 91 <= hr <= 110:
        return "轻度升高", "压力中等", "轻微紧张/兴奋"
    elif 111 <= hr <= 130:
        return "明显升高", "压力偏高", "焦虑/情绪偏激动"
    else:
        return "显著升高", "压力高", "高度紧张或剧烈运动"


# 蓝牙心率读取线程（修复异步扫描问题）
class HRBluetoothThread(QThread):
    hr_updated = pyqtSignal(int)
    status_updated = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.running = True
        self.client = None
        self.last_hr = 75  # 默认心率
        self.hr_history = []

    def run(self):
        import asyncio
        self.status_updated.emit("正在搜索心率设备...")
        while self.running:
            try:
                # 修复：用asyncio.run执行异步扫描
                devices = asyncio.run(BleakScanner.discover(timeout=5))
                hr_device = None
                for d in devices:
                    if d.metadata and "uuids" in d.metadata and HR_SERVICE_UUID in d.metadata["uuids"]:
                        hr_device = d
                        break

                if hr_device:
                    self.status_updated.emit(f"已连接：{hr_device.name or '小米手环10'}")

                    # 连接设备并读取心率（异步转同步）
                    async def connect_and_read():
                        async with BleakClient(hr_device.address) as client:
                            self.client = client
                            if client.is_connected:
                                def callback(sender, data):
                                    # 解析心率数据
                                    hr = data[1] if (data[0] & 0x01) else data[0]
                                    self.last_hr = hr
                                    self.hr_updated.emit(hr)
                                    self.hr_history.append(hr)
                                    if len(self.hr_history) > 60:  # 保留5分钟数据（5秒一个点）
                                        self.hr_history.pop(0)

                                await client.start_notify(HR_CHAR_UUID, callback)
                                # 保持连接，直到线程停止
                                while self.running and client.is_connected:
                                    await asyncio.sleep(1)
                                await client.stop_notify(HR_CHAR_UUID)

                    # 执行异步连接逻辑
                    asyncio.run(connect_and_read())
                else:
                    # 没有设备时用模拟数据
                    self.status_updated.emit("未找到设备，使用模拟数据")
                    self.last_hr = random.randint(60, 90)
                    self.hr_updated.emit(self.last_hr)
                    self.hr_history.append(self.last_hr)
                    if len(self.hr_history) > 60:
                        self.hr_history.pop(0)
                    time.sleep(5)
            except Exception as e:
                self.status_updated.emit(f"连接错误：{str(e)}")
                # 出错时用模拟数据
                self.last_hr = random.randint(60, 90)
                self.hr_updated.emit(self.last_hr)
                time.sleep(5)

    def stop(self):
        self.running = False
        if self.client and self.client.is_connected:
            # 异步断开连接
            import asyncio
            async def disconnect():
                await self.client.disconnect()

            asyncio.run(disconnect())
        self.wait()


# 悬浮窗
class FloatingWindow(QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint |
                            Qt.WindowType.WindowStaysOnTopHint |
                            Qt.WindowType.Tool)
        self.setFixedSize(320, 180)
        self.setStyleSheet("background-color: #17191F; border-radius: 10px;")

        # 中心布局
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # 心率显示
        self.hr_label = QLabel("75 BPM")
        self.hr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hr_label.setStyleSheet("""
            color: #F56565;
            font-size: 48px;
            font-weight: bold;
        """)
        layout.addWidget(self.hr_label)

        # 拖动相关
        self.dragging = False
        self.drag_start_pos = QPoint()

    def update_hr(self, hr):
        self.hr_label.setText(f"{hr} BPM")

    def switch_theme(self, is_dark):
        if is_dark:
            self.setStyleSheet("background-color: #17191F; border-radius: 10px;")
            self.hr_label.setStyleSheet("""
                color: #F56565;
                font-size: 48px;
                font-weight: bold;
            """)
        else:
            self.setStyleSheet("background-color: #FFFFFF; border-radius: 10px;")
            self.hr_label.setStyleSheet("""
                color: #E53E3E;
                font-size: 48px;
                font-weight: bold;
            """)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self.drag_start_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.dragging and event.buttons() == Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self.drag_start_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = False
            event.accept()


# 主窗口
class HeartRateMonitor(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("心率监测工具")
        self.setFixedSize(800, 450)
        self.is_dark_mode = True

        # 初始化变量
        self.current_hr = 75
        self.hr_data = []  # 心率数据
        self.time_data = []  # 时间数据
        self.last_hr_list = []  # 用于计算波动

        # 先初始化悬浮窗（关键修复！）
        self.floating_window = FloatingWindow(self)

        # 再创建UI（此时悬浮窗已存在）
        self.init_ui()

        # 蓝牙线程
        self.hr_thread = HRBluetoothThread()
        self.hr_thread.hr_updated.connect(self.update_hr)
        self.hr_thread.status_updated.connect(self.update_bluetooth_status)
        self.hr_thread.start()

        # 60Hz刷新定时器
        self.refresh_timer = QTimer()
        self.refresh_timer.timeout.connect(self.update_plot)
        self.refresh_timer.start(16)  # 16ms ≈ 60Hz

    def init_ui(self):
        # 主布局
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(15)

        # 顶部栏
        top_bar = QWidget()
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(0, 0, 0, 0)

        # 标题
        title_label = QLabel("心率监测工具")
        title_label.setFont(QFont("微软雅黑", 14, QFont.Weight.Bold))
        title_label.setStyleSheet("color: #F0F2F5;")
        top_layout.addWidget(title_label)

        # 蓝牙状态
        self.bluetooth_status = QLabel("正在搜索...")
        self.bluetooth_status.setFont(QFont("微软雅黑", 10))
        self.bluetooth_status.setStyleSheet("color: #A9ADB9;")
        top_layout.addWidget(self.bluetooth_status, 1, Qt.AlignmentFlag.AlignCenter)

        # 主题切换按钮
        self.theme_btn = QPushButton("浅色模式")
        self.theme_btn.setFixedSize(80, 30)
        self.theme_btn.clicked.connect(self.toggle_theme)
        self.theme_btn.setStyleSheet("""
            QPushButton {
                background-color: #242730;
                color: #F0F2F5;
                border: none;
                border-radius: 5px;
                font-size: 10px;
            }
            QPushButton:hover {
                background-color: #333742;
            }
        """)
        top_layout.addWidget(self.theme_btn, 0, Qt.AlignmentFlag.AlignRight)

        main_layout.addWidget(top_bar)

        # 中间：心率曲线图（核心）
        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setFixedHeight(250)
        self.init_plot()
        main_layout.addWidget(self.plot_widget)

        # 底部：数据区
        bottom_bar = QWidget()
        bottom_layout = QHBoxLayout(bottom_bar)
        bottom_layout.setContentsMargins(0, 0, 0, 0)

        # 左侧：心率数字
        hr_widget = QWidget()
        hr_layout = QVBoxLayout(hr_widget)
        hr_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.hr_display = QLabel("75")
        self.hr_display.setFont(QFont("微软雅黑", 48, QFont.Weight.Bold))
        self.hr_display.setStyleSheet("color: #F56565;")
        self.hr_display.setAlignment(Qt.AlignmentFlag.AlignCenter)

        bpm_label = QLabel("BPM")
        bpm_label.setFont(QFont("微软雅黑", 16))
        bpm_label.setStyleSheet("color: #A9ADB9;")
        bpm_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        hr_layout.addWidget(self.hr_display)
        hr_layout.addWidget(bpm_label)
        bottom_layout.addWidget(hr_widget, 1)

        # 右侧：状态信息
        status_widget = QWidget()
        status_layout = QVBoxLayout(status_widget)
        status_layout.setContentsMargins(20, 0, 0, 0)

        self.status_label1 = QLabel("身体状态：理想静息心率")
        self.status_label2 = QLabel("压力水平：压力低")
        self.status_label3 = QLabel("情绪状态：平静稳定")
        self.status_label4 = QLabel("")  # 波动提示

        for lbl in [self.status_label1, self.status_label2, self.status_label3, self.status_label4]:
            lbl.setFont(QFont("微软雅黑", 12))
            lbl.setStyleSheet("color: #F0F2F5;")
            status_layout.addWidget(lbl)

        bottom_layout.addWidget(status_widget, 2)

        # 悬浮窗按钮
        self.float_btn = QPushButton("打开悬浮窗")
        self.float_btn.setFixedSize(100, 30)
        self.float_btn.clicked.connect(self.toggle_floating)
        self.float_btn.setStyleSheet("""
            QPushButton {
                background-color: #242730;
                color: #F0F2F5;
                border: none;
                border-radius: 5px;
                font-size: 10px;
            }
            QPushButton:hover {
                background-color: #333742;
            }
        """)
        bottom_layout.addWidget(self.float_btn, 0, Qt.AlignmentFlag.AlignRight)

        main_layout.addWidget(bottom_bar)

        # 初始主题设置
        self.apply_theme()

    def init_plot(self):
        # 配置绘图
        self.plot_widget.setBackground("#17191F")
        self.plot_widget.setYRange(40, 180)
        self.plot_widget.showGrid(x=True, y=True, alpha=0.1)

        # 隐藏坐标轴刻度（极简风格）
        self.plot_widget.getAxis("bottom").setStyle(showValues=False)
        self.plot_widget.getAxis("left").setStyle(showValues=False)

        # 红色曲线
        self.hr_curve = self.plot_widget.plot(
            pen=pg.mkPen(color="#F56565", width=2),
            smooth=True
        )

    def apply_theme(self):
        if self.is_dark_mode:
            # 深色模式
            palette = QPalette()
            palette.setColor(QPalette.ColorRole.Window, QColor(23, 25, 31))
            palette.setColor(QPalette.ColorRole.WindowText, QColor(240, 242, 245))
            self.setPalette(palette)

            self.plot_widget.setBackground("#17191F")
            self.hr_curve.setPen(pg.mkPen(color="#F56565", width=2))

            # 更新控件样式
            self.theme_btn.setText("浅色模式")
            self.theme_btn.setStyleSheet("""
                QPushButton {
                    background-color: #242730;
                    color: #F0F2F5;
                    border: none;
                    border-radius: 5px;
                    font-size: 10px;
                }
                QPushButton:hover {
                    background-color: #333742;
                }
            """)

            self.float_btn.setStyleSheet("""
                QPushButton {
                    background-color: #242730;
                    color: #F0F2F5;
                    border: none;
                    border-radius: 5px;
                    font-size: 10px;
                }
                QPushButton:hover {
                    background-color: #333742;
                }
            """)

            self.hr_display.setStyleSheet("color: #F56565;")
            self.bluetooth_status.setStyleSheet("color: #A9ADB9;")

            for lbl in [self.status_label1, self.status_label2, self.status_label3, self.status_label4]:
                lbl.setStyleSheet("color: #F0F2F5;")
        else:
            # 浅色模式
            palette = QPalette()
            palette.setColor(QPalette.ColorRole.Window, QColor(255, 255, 255))
            palette.setColor(QPalette.ColorRole.WindowText, QColor(45, 55, 72))
            self.setPalette(palette)

            self.plot_widget.setBackground("#FFFFFF")
            self.hr_curve.setPen(pg.mkPen(color="#E53E3E", width=2))

            # 更新控件样式
            self.theme_btn.setText("深色模式")
            self.theme_btn.setStyleSheet("""
                QPushButton {
                    background-color: #F5F7FA;
                    color: #2A2E36;
                    border: none;
                    border-radius: 5px;
                    font-size: 10px;
                }
                QPushButton:hover {
                    background-color: #EAECEF;
                }
            """)

            self.float_btn.setStyleSheet("""
                QPushButton {
                    background-color: #F5F7FA;
                    color: #2A2E36;
                    border: none;
                    border-radius: 5px;
                    font-size: 10px;
                }
                QPushButton:hover {
                    background-color: #EAECEF;
                }
            """)

            self.hr_display.setStyleSheet("color: #E53E3E;")
            self.bluetooth_status.setStyleSheet("color: #717684;")

            for lbl in [self.status_label1, self.status_label2, self.status_label3, self.status_label4]:
                lbl.setStyleSheet("color: #2A2E36;")

        # 同步悬浮窗主题
        self.floating_window.switch_theme(self.is_dark_mode)

    def toggle_theme(self):
        self.is_dark_mode = not self.is_dark_mode
        self.apply_theme()

    def toggle_floating(self):
        if self.floating_window.isVisible():
            self.floating_window.hide()
            self.float_btn.setText("打开悬浮窗")
        else:
            self.floating_window.show()
            self.float_btn.setText("关闭悬浮窗")

    def update_hr(self, hr):
        self.current_hr = hr
        self.hr_display.setText(str(hr))
        self.floating_window.update_hr(hr)

        # 记录最近心率，计算波动
        self.last_hr_list.append(hr)
        if len(self.last_hr_list) > 4:  # 最近20秒
            self.last_hr_list.pop(0)

        # 更新状态
        status1, status2, status3 = get_heart_rate_status(hr)
        self.status_label1.setText(f"身体状态：{status1}")
        self.status_label2.setText(f"压力水平：{status2}")
        self.status_label3.setText(f"情绪状态：{status3}")

        # 波动提示
        if len(self.last_hr_list) >= 4:
            max_hr = max(self.last_hr_list)
            min_hr = min(self.last_hr_list)
            if max_hr - min_hr > 15:
                self.status_label4.setText("提示：心率波动明显，状态不稳定")
                self.status_label4.setStyleSheet("color: #F56565;" if self.is_dark_mode else "color: #E53E3E;")
            else:
                self.status_label4.setText("")

    def update_bluetooth_status(self, text):
        self.bluetooth_status.setText(text)

    def update_plot(self):
        # 60Hz刷新曲线，保持丝滑
        current_time = time.time()
        self.hr_data.append(self.current_hr)
        self.time_data.append(current_time)

        # 只保留最近5分钟数据
        five_min_ago = current_time - 300
        while self.time_data and self.time_data[0] < five_min_ago:
            self.hr_data.pop(0)
            self.time_data.pop(0)

        # 更新曲线
        self.hr_curve.setData(self.time_data, self.hr_data)

    def closeEvent(self, event):
        # 关闭时停止线程
        self.hr_thread.stop()
        self.refresh_timer.stop()
        self.floating_window.close()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")  # 统一跨平台样式

    window = HeartRateMonitor()
    window.show()

    sys.exit(app.exec())