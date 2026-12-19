"""Qt first-run selection. Discovery runs off the UI thread."""
from queue import SimpleQueue
from threading import Thread
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout


def select_pair(api):
    dialog = QDialog()
    dialog.setWindowTitle('Bedroom Audio · 选择 HomePod')
    dialog.setMinimumWidth(520)
    form = QVBoxLayout(dialog)
    form.setContentsMargins(28, 26, 28, 26)
    form.setSpacing(14)
    form.addWidget(QLabel('选择已在「家庭」中配对的两台音箱。保存后可手动启动转发。'))
    boxes = (QComboBox(), QComboBox())
    for i, box in enumerate(boxes):
        box.setAccessibleName(f'音箱 {i+1}')
        form.addWidget(box)
    status = QLabel()
    status.setWordWrap(True)
    form.addWidget(status)
    row = QHBoxLayout()
    form.addLayout(row)
    refresh = QPushButton('重新搜索')
    save = QPushButton('保存并继续')
    row.addWidget(refresh)
    row.addStretch()
    row.addWidget(save)
    events = SimpleQueue()
    timer = QTimer(dialog)

    def scan():
        refresh.setEnabled(False)
        save.setEnabled(False)
        status.setText('正在搜索局域网音箱…')

        def run():
            try:
                events.put((api.receivers(), ''))
            except Exception as exc:
                events.put(([], str(exc)))
        Thread(target=run, daemon=True).start()
        timer.start(120)

    def update():
        if events.empty():
            return
        timer.stop()
        records, error = events.get()
        refresh.setEnabled(True)
        save.setEnabled(len(records) >= 2)
        try:
            old = list(api.selected())
        except ValueError:
            old = []
        for i, box in enumerate(boxes):
            box.clear()
            box.setEnabled(bool(records))
            for item in records:
                box.addItem(f"{item['name']}  ·  {item['id']}", item)
            box.setCurrentIndex(next((n for n, item in enumerate(records)
                                      if i < len(old) and item['id'] == old[i]), i))
        status.setText(error or ('设备信息只保存在本机。' if len(records) >= 2
                                 else '未发现两台音箱，请确认局域网和 AirPlay 权限。'))

    def confirm():
        try:
            api.configure(*(box.currentData() for box in boxes))
        except Exception as exc:
            status.setText(str(exc))
        else:
            dialog.accept()

    timer.timeout.connect(update)
    refresh.clicked.connect(scan)
    save.clicked.connect(confirm)
    scan()
    return dialog.exec() == QDialog.DialogCode.Accepted
