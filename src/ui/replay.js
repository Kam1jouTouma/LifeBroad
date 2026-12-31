// 回放窗口只读取日包。时间由进度条驱动，不使用监控窗口的实时计时器。
async function setupReplay(api) {
    const byId = id => document.getElementById(id);
    const dates = byId("replayDay");
    const earlier = byId("earlierDay");
    const later = byId("laterDay");
    const refresh = byId("refreshReplay");
    const message = byId("replayMessage");
    const note = byId("replayNote");
    const info = byId("replayInfo");
    const play = byId("playReplay");
    const slider = byId("replayPosition");
    const speed = byId("replaySpeed");
    const overview = byId("replayOverview");
    let model;
    let cursor;
    let timer = null;
    let previous;
    let lastRender;

    document.querySelector("h1").textContent = "每日回放";
    byId("replayFilters").append(byId("panelChoices"), byId("showAll"));
    byId("panelChoices").removeAttribute("aria-describedby");
    byId("showAll").title = "至少保留一栏，回放开关单独保存";
    byId("scopeClock").querySelector("span").textContent = "回放 · 最近 60 秒";
    byId("screenUnit").textContent = "最近 60 秒的屏幕活跃度";
    byId("processes").nextElementSibling.textContent = "此前无进程记录";
    byId("windows").nextElementSibling.textContent = "此前无窗口记录";
    byId("foreground").nextElementSibling.textContent = "此前无前台记录";
    const settings = setupPanels({
        getVisiblePanels: () => api.getReplayPanels(),
        saveVisiblePanels: panels => api.saveReplayPanels(panels).catch(error => {
            note.hidden = false;
            note.textContent = "回放显示设置保存失败，本次选择仍有效。";
            throw error;
        })
    });

    function summarize(day) {
        const summary = day.summary;
        const legacy = day.activity.some(row => row.length === 5 && row[2] > 0);
        byId("scopeWeights").lastElementChild.textContent = legacy
            ? "旧记录未区分连点，按普通点击估算" : "连点（间隔 ≤ 0.5 秒） × " + WEIGHTS.rapidClicks;
        const number = value => value == null ? "—" : value.toLocaleString("zh-CN");
        byId("dailyFocus").textContent = summary.switches ? formatDuration(summary.foregroundSeconds) : "—";
        byId("dailySegments").textContent = number(summary.switches) + " 段";
        byId("dailyKeys").textContent = number(summary.keys);
        byId("dailyClicks").textContent = number(summary.clicks);
        const apps = byId("topApps").querySelector("ol");
        apps.replaceChildren();
        for (const [name, seconds] of summary.topApps) {
            const app = document.createElement("li");
            addText(app, name);
            addText(app, formatDuration(seconds), "app-time");
            app.title = name + " · " + formatDuration(seconds);
            apps.append(app);
        }
        if (!apps.children.length) apps.textContent = "当日无前台记录";
        const notes = [];
        if (summary.unknown) notes.push("有 " + summary.unknown + " 次键鼠采样计数不全，摘要只统计已知次数");
        if (day.skipped) notes.push("已跳过 " + day.skipped + " 条无效记录");
        note.hidden = !notes.length;
        note.textContent = notes.join("。");
    }

    // 整日分布只在换日或改变窗口尺寸时绘制，空档保持空白。
    function drawOverview() {
        if (!model || !overview.clientWidth) return;
        const day = model.day;
        const scale = window.devicePixelRatio;
        overview.width = Math.round(overview.clientWidth * scale);
        overview.height = Math.round(overview.clientHeight * scale);
        const ctx = overview.getContext("2d");
        const unit = overview.width / (day.end - day.start || 1);
        function mark(start, end, height) {
            ctx.fillRect(Math.floor((start - day.start) * unit), (1 - height) * overview.height,
                         Math.max(1, Math.ceil((end - start) * unit)), height * overview.height);
        }
        ctx.fillStyle = "#bfc4ca";
        for (const [, , , , , start, end] of day.runs) mark(start, end, .45);
        for (const rows of [day.activity, day.audio, day.audioInput, day.screen]) {
            for (const [time] of rows) mark(time, time, .45);
        }
        ctx.fillStyle = "#545a62";
        for (const [kind, , , , , start, end] of day.runs) {
            if (kind === "前台") mark(start, end, 1);
        }
    }

    function renderRuns(rows, tableId, countId) {
        const table = byId(tableId);
        const groups = [document.createDocumentFragment(), document.createDocumentFragment()];
        let active = 0;
        for (const item of rows) {
            const running = item.end === null;
            const row = document.createElement("tr");
            const identity = row.insertCell();
            addText(identity, item.name || "无标题窗口");
            const owner = item.hwnd == null ? "" : item.owner + " · ";
            addText(identity, owner + "PID " + item.pid, "detail");
            const timing = row.insertCell();
            addText(timing, formatDuration(item.seconds));
            const state = !running && item.status === "运行中" ? "记录截止" : item.status;
            addText(timing, state, "detail");
            row.title = clockTime(item.start) + " – " + (running ? "当前" : clockTime(item.end));
            if (item.hwnd != null) row.title += " · HWND " + item.hwnd;
            groups[running ? 0 : 1].append(row);
            if (running) active++;
        }
        byId(countId).textContent = active;
        groups.forEach((group, i) => table.tBodies[i].replaceChildren(group));
    }

    function render(force = false) {
        if (!model) return;
        const {start, end} = model.day;
        const time = cursor === end ? byId("replayEnd").textContent : clockTime(cursor);
        slider.value = Math.round((cursor - start) * 1000);
        slider.setAttribute("aria-valuetext", time);
        slider.style.setProperty("--played", (cursor - start) / (end - start || 1) * 100 + "%");
        byId("replayTime").textContent = time;
        byId("backReplay").disabled = cursor <= start;
        byId("forwardReplay").disabled = cursor >= end;
        if (!byId("scopeView").hidden) {
            scope.replay(model.frame(cursor));
            return;
        }
        if (!force && Math.floor(cursor) === lastRender) return;
        lastRender = Math.floor(cursor);
        const frame = model.frame(cursor);
        const rows = model.list(cursor);
        renderRuns(rows.processes, "processes", "processCount");
        renderRuns(rows.windows, "windows", "windowCount");
        updateForeground(rows.foreground);
        updateActivity(frame.activity);
        updateAudio(frame.audio, frame.audioInput);
        updateScreen(frame.screen, frame.screenSamples);
    }

    function pause() {
        clearInterval(timer);
        timer = null;
        play.querySelector("path").setAttribute("d", "M4 2.5v11L13 8z");
        play.querySelector("span").textContent = model && cursor >= model.day.end ? "重播" : "播放";
    }

    function seek(time, force = true) {
        cursor = Math.max(model.day.start, Math.min(model.day.end, time));
        previous = performance.now();
        if (cursor === model.day.end || timer === null) pause();
        render(force || timer === null);
    }

    play.onclick = () => {
        if (timer !== null) {
            pause();
            return render(true);
        }
        if (cursor >= model.day.end) seek(model.day.start);
        play.querySelector("path").setAttribute("d", "M3 2h4v12H3zM9 2h4v12H9z");
        play.querySelector("span").textContent = "暂停";
        previous = performance.now();
        timer = setInterval(() => {
            const elapsed = (performance.now() - previous) / 1000;
            seek(cursor + elapsed * Number(speed.value), false);
        }, 100);
    };
    byId("backReplay").onclick = () => seek(cursor - 10);
    byId("forwardReplay").onclick = () => seek(cursor + 10);
    slider.oninput = () => {
        pause();
        const milliseconds = Math.round(model.day.start * 1000) + Number(slider.value);
        seek(slider.value === slider.max ? model.day.end : milliseconds / 1000);
    };
    slider.onkeydown = event => {
        if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
            event.preventDefault();
            pause();
            seek(cursor + (event.key === "ArrowLeft" ? -1 : 1));
        }
    };
    document.addEventListener("replayview", () => render(true));
    new ResizeObserver(drawOverview).observe(overview);

    async function loadDay(reload = false) {
        pause();
        const oldDay = model?.day;
        const selected = dates.value;
        model = null;
        document.body.classList.remove("ready");
        message.textContent = "正在读取记录…";
        info.hidden = true;
        refresh.disabled = dates.disabled = earlier.disabled = later.disabled = true;
        try {
            if (reload) {
                const days = await api.getReplayDays();
                dates.replaceChildren(...days.map(day => new Option(day, day)));
                if (days.includes(selected)) dates.value = selected;
            }
            if (!dates.value) {
                message.textContent = "还没有可回放的记录。开始监测后，点击刷新。";
                return;
            }
            const day = await api.getReplay(dates.value);
            if (day.start == null) {
                message.textContent = day.skipped ? "当天记录无法解析，请检查日期包。" : "当天没有可回放的记录。";
                return;
            }
            model = new ReplayData(day);
            slider.max = Math.round((day.end - day.start) * 1000);
            slider.disabled = play.disabled = day.start === day.end;
            byId("replayStart").textContent = clockTime(day.start);
            const midnight = new Date(day.day + "T00:00:00");
            midnight.setDate(midnight.getDate() + 1);
            byId("replayEnd").textContent = day.end * 1000 === midnight.getTime() ? "24:00:00" : clockTime(day.end);
            summarize(day);
            info.hidden = false;
            document.body.classList.add("ready");
            if (oldDay?.day !== day.day) {
                for (const area of document.querySelectorAll(".scroll, .lane-list")) area.scrollTop = 0;
            }
            // 首次打开停在最新一帧。刷新时保留用户主动定位到的时刻。
            seek(oldDay?.day === day.day && cursor < oldDay.end ? cursor : day.end);
            drawOverview();
        } catch (error) {
            console.error(error);
            model = null;
            document.body.classList.remove("ready");
            info.hidden = true;
            message.textContent = "无法读取记录。请确认日期包未被占用或损坏，再点击刷新。";
        } finally {
            refresh.disabled = false;
            dates.disabled = dates.options.length === 0;
            earlier.disabled = dates.selectedIndex >= dates.options.length - 1;
            later.disabled = dates.selectedIndex <= 0;
        }
    }

    earlier.onclick = () => { dates.selectedIndex++; loadDay(); };
    later.onclick = () => { dates.selectedIndex--; loadDay(); };
    dates.onchange = () => loadDay();
    refresh.onclick = () => loadDay(true);
    await settings;
    await loadDay(true);
}
