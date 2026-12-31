// 只使用列表收到的同一批采样。切换视图不会重置时间线。
const scope = (() => {
    const data = new ScopeData();
    const byId = id => document.getElementById(id);
    const view = byId("scopeView");
    const canvas = byId("scopeCanvas");
    const ctx = canvas.getContext("2d");
    const tip = byId("scopeTip");
    const bands = [...document.querySelectorAll(".scope-labels > [data-panel]")];
    let visible = bands.map(band => band.dataset.panel);
    const lists = bands.slice(0, 2).map(band => band.querySelector(".lane-list"));
    const ink = "#202327";
    const muted = "#686e76";
    const margin = isMini ? 21 : 34;
    const laneHeight = isMini ? 17 : 28;
    const pulse = isMini ? 3 : 5;
    let width, height, tops, pixels, start, now, pointer;
    let received = 0;
    let frame = 0;
    let lastDraw = 0;

    const weightLabels = {keys: "按键", clicks: "普通点击", wheel: "滚轮", moves: "移动", rapidClicks: "连点（间隔 ≤ 0.5 秒）"};
    for (const [key, label] of Object.entries(weightLabels)) {
        addText(byId("scopeWeights"), label + " × " + WEIGHTS[key]);
    }

    function changeView(mode) {
        if (isMini) mode = "scope";
        for (const name of ["list", "scope", "settings"]) {
            byId(name + "View").hidden = mode !== name;
            byId(name + "Mode").setAttribute("aria-pressed", mode === name);
        }
        pointer = null;
        tip.hidden = true;
        if (isReplay) document.dispatchEvent(new Event("replayview"));
        if (!view.hidden) {
            labels();
            resize();
        }
    }

    for (const mode of ["list", "scope", "settings"]) {
        byId(mode + "Mode").onclick = () => changeView(mode);
    }

    function panelHeight() {
        const rows = [byId("scopeClock"), ...bands.filter(band => !band.hidden)];
        return rows.reduce((height, row) => height + parseFloat(getComputedStyle(row).flexBasis), 2);
    }

    function fitMini() {
        if (!isMini || !window.pywebview?.api?.fitHeight) return;
        const height = Math.max(146, panelHeight());
        window.pywebview.api.fitHeight(Math.round(height * window.devicePixelRatio));
    }

    function setPanels(panels) {
        if (panels.join() === visible.join()) return;
        visible = panels;
        for (const band of bands) band.hidden = !visible.includes(band.dataset.panel);
        tip.hidden = true;
        pointer = null;
        if (isMini) fitMini();
        else share();
        labels();
        resize();
    }

    function currentSample(samples) {
        const sample = samples?.at(-1);
        return isReplay && sample && data.timestamp - sample.timestamp >= 2 ? null : sample;
    }

    function audioLabel(samples, valueId, peakId) {
        const audio = currentSample(samples);
        const output = byId(valueId);
        output.textContent = audio?.active == null ? "—" : audio.active + "%";
        output.title = audio?.active == null ? "未获取音频读数" : "灰柱表示本秒电平的均方根，黑线表示峰值";
        byId(peakId).textContent = audio?.peak == null ? "" : "峰值 " + audio.peak + "%";
    }

    function labels() {
        if (view.hidden) return;
        byId("scopeTime").textContent = data.timestamp === null ? "--:--:--" : clockTime(data.timestamp);
        [data.processes, data.windows].forEach((rows, i) => {
            if (bands[i].hidden) return;
            bands[i].querySelector("small").textContent = rows.length;
            const fragment = document.createDocumentFragment();
            for (const item of rows) {
                const lane = document.createElement("div");
                lane.className = item.end === null ? "lane" : "lane ended";
                const id = item.hwnd === undefined ? "PID " + item.pid : "HWND " + item.hwnd;
                lane.title = item.name + " · " + id + " · " + clockTime(item.start) + " – " +
                    (item.end === null ? "现在" : clockTime(item.end));
                addText(lane, item.name, "name");
                if (isMini) {
                    lane.title += " · " + formatDuration(item.seconds);
                } else {
                    addText(lane, id, "number");
                    const time = document.createElement("time");
                    time.textContent = formatDuration(item.seconds);
                    lane.append(time);
                }
                fragment.append(lane);
            }
            const scrollTop = lists[i].scrollTop;
            lists[i].replaceChildren(fragment);
            lists[i].scrollTop = scrollTop;
        });
        const current = data.foreground.find(item => item.end === null);
        const focus = byId("scopeFocus");
        focus.textContent = current ? current.title : (isMini ? "—" : "暂无前台窗口");
        focus.title = focus.textContent;
        const latest = currentSample(data.activity);
        const rate = byId("scopeRate");
        const unknown = latest?.total === null;
        rate.toggleAttribute("data-unknown", unknown);
        rate.title = unknown ? "系统检测到输入，未收到键鼠计数" : "";
        rate.textContent = unknown ? "次数未知" : latest?.total.toFixed(2) ?? (isMini ? "" : "—");

        audioLabel(data.audio, "scopeAudio", "scopePeak");
        audioLabel(data.audioInput, "scopeAudioInput", "scopeInputPeak");
        byId("scopeScreen").textContent = isReplay && !data.screen ? "—" : screenLabel(data.screen);
        byId("scopeScreenTime").textContent = data.screen ? clockTime(data.screen.timestamp) : "";
    }

    function resize() {
        if (view.hidden) return;
        if (!isMini) view.querySelector(".scope-panel").style.minHeight = panelHeight() + "px";
        const rect = canvas.getBoundingClientRect();
        width = rect.width;
        height = rect.height;
        const scale = window.devicePixelRatio || 1;
        if (canvas.width !== Math.round(width * scale)) canvas.width = Math.round(width * scale);
        if (canvas.height !== Math.round(height * scale)) canvas.height = Math.round(height * scale);
        ctx.setTransform(scale, 0, 0, scale, 0, 0);
        // 隐藏栏的上下界重合，其他栏与左侧标题的实际位置对齐。
        tops = [byId("scopeClock").getBoundingClientRect().bottom - rect.top];
        for (const band of bands) {
            tops.push(band.hidden ? tops.at(-1) : band.getBoundingClientRect().bottom - rect.top);
        }
        for (const list of lists) {
            if (!list.clientHeight) continue;
            const slots = Math.max(1, Math.round(list.clientHeight / laneHeight));
            list.style.setProperty("--lane-height", list.clientHeight / slots + "px");
        }
        pixels = (width - margin * 2) / SCOPE_SECONDS;
        invalidate();
    }

    const x = time => margin + (time - start) * pixels;

    function line(x1, y1, x2, y2, color, weight = 1) {
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.lineWidth = weight;
        ctx.strokeStyle = color;
        ctx.stroke();
    }

    function text(value, left, top, color = muted, align = "left") {
        ctx.textAlign = align;
        ctx.fillStyle = color;
        ctx.fillText(value, left, top);
    }

    function dot(left, top) {
        ctx.fillStyle = ink;
        ctx.beginPath();
        ctx.arc(left, top, isMini ? 2 : 3, 0, Math.PI * 2);
        ctx.fill();
    }

    function grid() {
        ctx.clearRect(0, 0, width, height);
        ctx.font = (isMini ? '11px' : '12px') + ' "Segoe UI", "Microsoft YaHei UI", sans-serif';
        ctx.textBaseline = "middle";
        ctx.fillStyle = "#f5f6f7";
        ctx.fillRect(0, 0, width, tops[0]);
        ctx.fillStyle = "#f9fafb";
        ctx.fillRect(x(now), tops[0], width - margin - x(now), height - tops[0]);
        const step = isMini ? 10 : pixels >= 14 ? 5 : pixels >= 7 ? 10 : 20;
        for (let t = Math.ceil(start); t <= start + SCOPE_SECONDS; t++) {
            const major = t % step === 0;
            if (major || pixels >= 10 || t % 5 === 0) {
                line(x(t), tops[0], x(t), height, major ? "#e0e2e5" : "#f2f3f4");
            }
            if (major) text(isMini ? clockTime(t).slice(3) : clockTime(t), x(t), tops[0] / 2, muted, "center");
        }
        for (const y of new Set(tops.slice(0, -1))) line(0, y + .5, width, y + .5, "#d9dadd");
    }

    // 高电平为运行区间。结束后时长冻结，直到整段移出时间窗。
    function drawRuns(rows, index) {
        const list = lists[index];
        const rowHeight = list.firstElementChild?.getBoundingClientRect().height || laneHeight;
        const first = tops[index + 1] - list.clientHeight;
        const offset = list.scrollTop;
        ctx.save();
        ctx.beginPath();
        ctx.rect(margin - 3, first, width - margin * 2 + 6, list.clientHeight);
        ctx.clip();
        for (let i = Math.floor(offset / rowHeight); i < rows.length; i++) {
            const y = first + (i + .5) * rowHeight - offset;
            if (y > tops[index + 1] + rowHeight / 2) break;
            const item = rows[i];
            const left = x(Math.max(start, item.start));
            const right = x(item.end ?? now);
            if (right < left) continue;
            const color = item.end === null ? ink : "#81868c";
            line(margin, y + pulse, width - margin, y + pulse, "#e0e2e4");
            ctx.fillStyle = item.end === null ? "#20232712" : "#80858b12";
            ctx.fillRect(left, y - pulse, right - left, pulse * 2);
            if (item.start >= start) line(left, y + pulse, left, y - pulse, color, 1.6);
            line(left, y - pulse, right, y - pulse, color, isMini ? 1.5 : 2);
            if (item.end === null) dot(right, y - pulse);
            else line(right, y - pulse, right, y + pulse, color, 1.6);
        }
        ctx.restore();
    }

    function fitTitle(title, limit) {
        if (ctx.measureText(title).width <= limit) return title;
        let lo = 0, hi = title.length;
        while (hi - lo > 1) {
            const mid = Math.floor((lo + hi) / 2);
            if (ctx.measureText(title.slice(0, mid) + "…").width <= limit) lo = mid;
            else hi = mid;
        }
        return title.slice(0, lo) + "…";
    }

    function drawQueue() {
        const y = (tops[2] + tops[3]) / 2;
        const half = isMini ? 11 : 21;
        for (const item of data.foreground) {
            const left = x(Math.max(start, item.start));
            const length = x(item.end ?? now) - left;
            if (length < 1) continue;
            const active = item.end === null;
            ctx.fillStyle = active ? ink : "#e3e6e9";
            ctx.fillRect(left, y - half, Math.max(1, length - 1.5), half * 2);
            const color = active ? "white" : ink;
            const duration = Math.round(item.seconds) + "s";
            if (length < ctx.measureText(duration).width + 6) continue;
            if (isMini || length < 75) {
                text(duration, left + length / 2, y, color, "center");
                continue;
            }
            ctx.save();
            ctx.beginPath();
            ctx.rect(left + 7, y - 21, length - 14, 42);
            ctx.clip();
            text(fitTitle(item.title, length - 15), left + 7, y - 8, color);
            text(formatDuration(item.seconds), left + 7, y + 9, active ? "#e5e7e9" : muted);
            ctx.restore();
        }
    }

    function drawRate() {
        const samples = data.activity;
        const peak = Math.max(4, ...(samples || []).map(point => point.total));
        const unit = 10 ** Math.floor(Math.log10(peak));
        const max = [1, 2, 4, 5, 8, 10].find(n => n * unit >= peak) * unit;
        drawSeries(tops[3], tops[4], samples, "total", max, "键鼠");
    }

    function drawSeries(top, bottom, samples, field, max, title) {
        const audio = field === "peak";
        const screen = field === "active";
        const percent = audio || screen;
        const padding = percent ? (isMini ? 8 : 11) : (isMini ? 10 : 16);
        const base = bottom - padding;
        const amplitude = base - top - padding;
        if (amplitude <= 0) return;
        const y = value => base - amplitude * value / max;
        const ticks = amplitude < 35 ? 1 : isMini || percent ? 2 : 4;
        for (let i = 0; i <= ticks; i++) {
            const value = max * i / ticks;
            text(value + (percent && !isMini ? "%" : ""), margin - (isMini ? 3 : 5), y(value), muted, "right");
            line(margin, y(value), width - margin, y(value), "#e0e2e4");
        }
        if (!samples?.length) {
            if (isReplay) {
                text("此时段无" + title + "记录", width / 2, y(max / 2), muted, "center");
            } else if (screen) {
                text(data.screen ? "等待下一次采样" : "屏幕记录已关闭", width / 2, y(max / 2), muted, "center");
            } else if (!isMini || samples === null) {
                text(samples === null ? title + "采集不可用" : "等待" + title + "采样", width / 2, y(max / 2), muted, "center");
            }
            return;
        }
        ctx.save();
        ctx.beginPath();
        ctx.rect(margin - 2, top, width - margin * 2 + 5, bottom - top);
        ctx.clip();
        if (screen) {
            // 每条屏幕读数覆盖两次采样间的完整时段。未结算和停采期间保持空白。
            for (const point of samples) {
                const right = x(point.timestamp);
                if (point.start == null) {
                    if (point.status === "error") line(right, y(max), right, base, "#aab0b6", 3);
                    continue;
                }
                const left = x(Math.max(start, point.start));
                if (right <= left) continue;
                const level = y(point.active);
                ctx.fillStyle = "#b8bec5";
                ctx.fillRect(left, level, right - left, base - level);
                line(left, level, right, level, ink, 1.6);
            }
            ctx.restore();
            return;
        }
        if (audio) {
            // 灰柱展示每秒电平的均方根，黑线是同一秒内的最高电平。
            ctx.fillStyle = "#b8bec5";
            for (const point of samples) {
                if (point.active > 0) {
                    const left = x(point.timestamp) - pixels * .42;
                    ctx.fillRect(left, y(point.active), Math.min(pixels * .84, x(now) - left), base - y(point.active));
                }
            }
        }
        let previous = null;
        for (const point of samples) {
            const right = x(point.timestamp);
            if (point[field] === null) {
                // 缺少读数时保留缺口，不画成零或连接两边的折线。
                ctx.fillStyle = "#858b9426";
                ctx.fillRect(right - pixels / 2, y(max), Math.min(pixels, x(now) - right + pixels / 2), amplitude);
                previous = null;
                continue;
            }
            if (previous && point.timestamp - previous.timestamp <= 2) {
                line(x(previous.timestamp), y(previous[field]), right, y(point[field]), ink, audio ? 1.5 : 2);
            } else if (right >= margin) {
                dot(right, y(point[field]));
            }
            previous = point;
        }
        if (previous && now - previous.timestamp < 2) {
            line(x(previous.timestamp), y(previous[field]), x(now), y(previous[field]), ink, audio ? 1.5 : 2);
            dot(x(now), y(previous[field]));
        }
        ctx.restore();
    }

    function hover() {
        if (!pointer || pointer.x < margin || pointer.x > x(now)) {
            tip.hidden = true;
            return;
        }
        const time = start + (pointer.x - margin) / pixels;
        line(pointer.x, 0, pointer.x, height, "#65696e");
        const item = !bands[2].hidden && data.foreground.find(row => row.start <= time && (row.end ?? now) >= time);
        const nearest = !bands[3].hidden && data.activity?.find(point => Math.abs(point.timestamp - time) <= .55);
        const values = [clockTime(time)];
        if (item) {
            const duration = isMini ? Math.round(item.seconds) + "s" : formatDuration(item.seconds);
            const title = isMini ? fitTitle(item.title, width * .5 - ctx.measureText(duration).width) : item.title;
            values.push(title + " · " + duration);
        }
        if (nearest?.total === null) {
            values.push("有操作，次数未知");
        } else if (nearest) {
            const rate = nearest.total.toFixed(2);
            values.push(isMini ? rate + " /s" : "总频率 " + rate + " 次/秒");
        }
        if (!bands[4].hidden) {
            for (const [title, points] of [["输出", data.audio], ["输入", data.audioInput]]) {
                const audio = points?.find(point => Math.abs(point.timestamp - time) <= .55);
                if (audio) values.push(audio.active === null ? title + "未获取" :
                    `${title} ${audio.active}% · 峰值 ${audio.peak}%`);
            }
        }
        if (!bands[5].hidden) {
            const sample = screenAt(data.screenSamples, time);
            if (sample) values.push("屏幕 " + screenLabel(sample));
        }
        const content = values.join("\n");
        if (tip.textContent !== content) tip.textContent = content;
        tip.hidden = false;
        const left = pointer.x + (pointer.x > width / 2 ? -tip.offsetWidth - 12 : 12);
        tip.style.left = Math.max(4, Math.min(left, width - tip.offsetWidth - 4)) + "px";
        tip.style.top = Math.max(4, Math.min(pointer.y + 12, height - tip.offsetHeight - 5)) + "px";
    }

    function draw(stamp) {
        frame = 0;
        if (view.hidden || document.hidden || !width) return;
        if (stamp - lastDraw < 30) return invalidate();
        lastDraw = stamp;
        const elapsed = isReplay ? 0 : Math.max(0, (stamp - received) / 1000);
        now = data.timestamp === null ? Date.now() / 1000 : data.timestamp + Math.min(elapsed, 1);
        start = Math.max(data.start ?? now, now - SCOPE_SECONDS);
        grid();
        ctx.setLineDash([3, 4]);
        line(x(now), tops[0], x(now), height, "#888d93");
        ctx.setLineDash([]);
        if (!bands[0].hidden) drawRuns(data.processes, 0);
        if (!bands[1].hidden) drawRuns(data.windows, 1);
        if (!bands[2].hidden) drawQueue();
        if (!bands[3].hidden) drawRate();
        if (!bands[4].hidden) {
            const middle = (tops[4] + tops[5]) / 2;
            line(0, middle, width, middle, "#e2e4e6");
            drawSeries(tops[4], middle, data.audio, "peak", 100, "输出");
            drawSeries(middle, tops[5], data.audioInput, "peak", 100, "输入");
        }
        if (!bands[5].hidden) drawSeries(tops[5], tops[6], data.screenSamples, "active", 100, "屏幕");
        hover();
        if (!isReplay && elapsed < 1) invalidate();
    }

    function invalidate() {
        if (!view.hidden && !frame) frame = requestAnimationFrame(draw);
    }

    new ResizeObserver(resize).observe(canvas);
    document.addEventListener("visibilitychange", invalidate);
    for (const list of lists) list.addEventListener("scroll", invalidate);
    canvas.onwheel = event => {
        const i = lists.findIndex((_, index) => event.offsetY >= tops[index] && event.offsetY < tops[index + 1]);
        if (i < 0 || lists[i].scrollHeight <= lists[i].clientHeight) return;
        event.preventDefault();
        lists[i].scrollTop += event.deltaY;
    };
    canvas.onpointermove = event => {
        pointer = {x: event.offsetX, y: event.offsetY};
        invalidate();
    };
    canvas.onpointerleave = () => {
        pointer = null;
        invalidate();
    };

    // 增量采样只在主窗合并。小窗打开或恢复时，直接接收当下完整的 60 秒视图。
    const channel = isReplay ? null : new BroadcastChannel("LifeBroad.scope");
    let watching = false;

    function share(enabled = watching) {
        watching = enabled;
        if (watching) channel.postMessage({snapshot: data, panels: visible, sampleTime: performance.timeOrigin + received});
    }

    if (isMini) {
        changeView("scope");
        channel.onmessage = ({data: {snapshot, panels, sampleTime}}) => {
            Object.assign(data, snapshot);
            received = sampleTime - performance.timeOrigin;
            setPanels(panels);
            labels();
            invalidate();
        };
        // WinForms 隐藏窗口时 WebView2 不一定触发 visibilitychange。
        byId("hideMini").onclick = () => {
            pointer = null;
            tip.hidden = true;
            channel.postMessage(false);
            window.pywebview.api.hideMini();
        };
        window.addEventListener("pagehide", () => channel.postMessage(false));
        channel.postMessage(true);
    } else if (!isReplay) {
        channel.onmessage = event => share(event.data);
    }

    return {
        share,
        fitMini,
        setPanels,
        replay(frame) {
            Object.assign(data, frame);
            labels();
            invalidate();
        },
        update(changes, rules) {
            data.update(changes);
            received = performance.now();
            this.prune(rules);
        },
        prune(rules) {
            data.prune(rules);
            share();
            labels();
            invalidate();
        }
    };
})();
