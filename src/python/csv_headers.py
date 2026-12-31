"""日包和回放共用的 CSV 列定义。"""

RUN_HEADER = ["类型", "进程名", "窗口标题", "PID", "HWND", "开始时间", "结束时间", "时长(秒)", "状态"]
TOTAL_HEADER = ["类型", "进程名", "窗口标题", "运行次数", "总时长(秒)"]
LEGACY_ACTIVITY_HEADER = ["采样结束", "采样秒数", "键盘按下", "鼠标点击", "滚轮", "鼠标移动"]
ACTIVITY_HEADER = LEGACY_ACTIVITY_HEADER + ["其中连点"]
AUDIO_HEADER = ["采样结束", "采样秒数", "有效读数", "活跃读数", "活跃度(%)", "峰值(%)"]
SCREEN_HEADER = ["采样结束", "采样秒数", "状态", "分块数", "分块方式", "聚集指数", "颜色",
                 "均值秒数", "活跃度(%)", "各块活跃度(%)"]
HEADERS = {"runs": RUN_HEADER, "totals": TOTAL_HEADER, "activity": ACTIVITY_HEADER,
           "audio": AUDIO_HEADER, "audio_input": AUDIO_HEADER, "screen": SCREEN_HEADER}
