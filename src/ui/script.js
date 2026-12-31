const isMini = location.hash === "#mini";
const isReplay = location.hash === "#replay";
if (isMini) document.body.classList.add("mini");
if (isReplay) document.body.classList.add("replay");

function formatDuration(seconds) {
    seconds = Math.max(0, Math.floor(seconds));
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor(seconds / 60) % 60;
    return [hours, minutes, seconds % 60].map(value => String(value).padStart(2, "0")).join(":");
}

const dialog = document.getElementById("blacklist");
const manage = document.getElementById("manage");
const save = document.getElementById("save");
const cancel = document.getElementById("cancel");
const error = document.getElementById("error");
const fields = {
    processes: document.getElementById("processNames"),
    windows: document.getElementById("windowNames")
};
let rules = {processes: [], windows: []};

function matches(names, value) {
    const name = value.trim().toLowerCase();
    return names.some(item => item.toLowerCase() === name);
}

async function setupAdminMode(api) {
    const button = document.getElementById("adminMode");
    const label = button.querySelector("span");
    const notice = document.getElementById("adminNotice");
    let clearNotice;

    function showAdmin() {
        button.disabled = true;
        button.classList.add("active");
        button.title = "当前进程具有管理员权限";
        label.textContent = "管理员模式";
    }

    if (await api.isAdmin()) {
        showAdmin();
        return;
    }
    button.disabled = false;
    button.onclick = async () => {
        button.disabled = true;
        label.textContent = "等待授权…";
        clearTimeout(clearNotice);
        notice.hidden = true;
        let result;
        try {
            result = await api.restartAsAdmin();
        } catch {
            result = "failed";
        }
        if (result === "admin") return showAdmin();
        if (result === "restarting") {
            label.textContent = "保存并重启…";
            return;
        }
        label.textContent = "以管理员身份运行";
        button.disabled = false;
        if (result === "busy") return;
        notice.textContent = result === "cancelled"
            ? "已取消授权，继续以普通权限记录。"
            : "管理员模式启动失败，继续以普通权限记录。";
        notice.hidden = false;
        clearNotice = setTimeout(() => { notice.hidden = true; }, 5000);
    };
}

async function setupStartupSettings(api) {
    const admin = document.getElementById("runAsAdmin");
    const startup = document.getElementById("autoStart");
    const status = document.getElementById("startupStatus");

    function show(message, failed = false) {
        status.toggleAttribute("data-error", failed);
        status.textContent = message;
    }

    let settings;
    try {
        settings = await api.getStartupSettings();
    } catch {
        show("无法读取启动设置", true);
        return;
    }
    if (settings.notice) {
        const notice = document.getElementById("adminNotice");
        notice.textContent = settings.notice;
        notice.hidden = false;
        setTimeout(() => {
            if (notice.textContent === settings.notice) notice.hidden = true;
        }, 6000);
    }

    function bind(input, enabled, save, failure) {
        input.checked = enabled;
        input.disabled = false;
        input.onchange = async () => {
            input.disabled = true;
            show("保存中…");
            try {
                enabled = await save(input.checked);
                show("已保存");
            } catch {
                show(failure, true);
            } finally {
                input.checked = enabled;
                input.disabled = false;
            }
        };
    }
    bind(admin, settings.runAsAdmin, checked => api.saveAdminEnabled(checked), "管理员模式保存失败");
    if (settings.autoStart === null) {
        show("无法读取 Windows 启动项", true);
    } else {
        bind(startup, settings.autoStart, checked => api.saveStartupEnabled(checked),
            "更改失败，请检查启动项权限或同名项");
    }
}

async function setupStorageSettings(api) {
    const form = document.getElementById("storageForm");
    const controls = document.getElementById("storageFields");
    const current = document.getElementById("storageCurrent");
    const pending = document.getElementById("storagePending");
    const target = document.getElementById("storageTarget");
    const input = document.getElementById("storageDirectory");
    const browse = document.getElementById("storageBrowse");
    const restore = document.getElementById("storageDefault");
    const save = document.getElementById("storageSave");
    const status = document.getElementById("storageStatus");
    let settings;

    function show(message, failed = false) {
        status.toggleAttribute("data-error", failed);
        status.textContent = message;
    }

    function updateActions() {
        restore.disabled = input.value === "";
        save.disabled = input.value === settings.configured;
    }

    function apply(next) {
        settings = next;
        current.textContent = settings.current;
        target.textContent = settings.target;
        pending.hidden = settings.target === settings.current;
        input.value = settings.configured;
        input.placeholder = settings.defaultPath;
        updateActions();
    }

    try {
        apply(await api.getStorageSettings());
    } catch {
        current.textContent = "无法读取存储设置";
        return;
    }

    function edit() {
        show("");
        updateActions();
    }

    input.oninput = edit;
    restore.onclick = () => {
        input.value = "";
        edit();
        input.focus();
    };
    browse.onclick = async () => {
        controls.disabled = true;
        try {
            const directory = await api.chooseStorageDirectory();
            if (directory !== null) {
                input.value = directory;
                edit();
            }
        } catch {
            show("无法打开目录选择，请直接填写路径。", true);
        } finally {
            controls.disabled = false;
        }
    };
    form.onsubmit = async event => {
        event.preventDefault();
        if (controls.disabled || save.disabled) return;
        controls.disabled = true;
        show("保存中…");
        try {
            apply(await api.saveStorageDirectory(input.value));
            show(pending.hidden ? "已保存" : "");
        } catch {
            show("无法保存目录，请检查路径和写入权限。", true);
        } finally {
            controls.disabled = false;
        }
    };
    controls.disabled = false;
}

async function setupPanels(api) {
    const choices = document.getElementById("panelChoices");
    const inputs = [...choices.querySelectorAll("input")];
    const list = document.getElementById("listView");
    const all = document.getElementById("showAll");
    const status = document.getElementById("settingsStatus");
    let queue = Promise.resolve();
    let revision = 0;

    function apply(panels) {
        for (const input of inputs) {
            input.checked = panels.includes(input.value);
            input.disabled = input.checked && panels.length === 1;
        }
        all.disabled = panels.length === inputs.length;
        document.getElementById("panelCount").textContent = panels.length === 1
            ? "至少保留一栏" : `显示 ${panels.length} / ${inputs.length} 栏`;
        for (const section of list.children) section.hidden = !panels.includes(section.dataset.panel);
        list.dataset.count = panels.length;
        list.style.setProperty("--count", panels.length);
        scope.setPanels(panels);
    }

    function change(panels) {
        apply(panels);
        status.textContent = "保存中…";
        // 快速切换时按操作顺序写入，避免较早的请求覆盖最后一次选择。
        const saving = ++revision;
        queue = queue.then(() => api.saveVisiblePanels(panels)).then(() => {
            if (revision === saving) status.textContent = "已保存";
        }, () => {
            if (revision === saving) status.textContent = "保存失败，设置仅本次生效";
        });
    }

    try {
        apply(await api.getVisiblePanels());
    } catch {
        apply(inputs.map(input => input.value));
        status.textContent = "未读取到设置，已显示全部";
    }
    choices.onchange = () => change(inputs.filter(input => input.checked).map(input => input.value));
    all.onclick = () => change(inputs.map(input => input.value));
}

function editBlacklist(group, name) {
    for (const [key, field] of Object.entries(fields)) {
        field.value = rules[key].join("\n");
        field.setSelectionRange(0, 0);
        field.scrollTop = 0;
    }
    error.textContent = "";
    dialog.showModal();
    if (group) {
        const field = fields[group];
        if (!matches(rules[group], name)) {
            field.value += (field.value ? "\n" : "") + name;
        }
        field.focus();
        field.setSelectionRange(field.value.length - name.length, field.value.length);
        field.scrollTop = field.scrollHeight;
    }
}

window.addEventListener("pywebviewready", async () => {
    const api = window.pywebview.api;
    if (isReplay) return setupReplay(api);
    if (isMini) {
        scope.fitMini();
        const pin = document.getElementById("pinMini");
        pin.onclick = async () => {
            pin.disabled = true;
            try {
                const pinned = await api.setPinned(pin.getAttribute("aria-pressed") !== "true");
                pin.setAttribute("aria-pressed", pinned);
                pin.title = pinned ? "取消置顶" : "置顶";
            } finally {
                pin.disabled = false;
            }
        };
        return;
    }
    setupAdminMode(api);
    setupStartupSettings(api);
    setupStorageSettings(api);
    screenSettings.setup(api);
    const replay = document.getElementById("openReplay");
    replay.disabled = false;
    replay.onclick = async () => {
        replay.disabled = true;
        try {
            await api.openReplay();
        } catch {
            const notice = document.getElementById("adminNotice");
            notice.textContent = "回放窗口打开失败，请重试。";
            notice.hidden = false;
        } finally {
            replay.disabled = false;
        }
    };
    await setupPanels(api);
    const open = document.getElementById("openMini");
    open.onclick = async () => {
        open.disabled = true;
        try {
            scope.share(true);
            await api.openMini();
        } finally {
            open.disabled = false;
        }
    };
    open.disabled = false;
    rules = await window.pywebview.api.getBlacklist();
    manage.disabled = false;
});

manage.onclick = () => editBlacklist();
cancel.onclick = () => dialog.close();
dialog.oncancel = event => {
    if (save.disabled) event.preventDefault();
};

document.getElementById("editBlacklist").onsubmit = async event => {
    event.preventDefault();
    save.disabled = cancel.disabled = true;
    try {
        rules = await window.pywebview.api.saveBlacklist(
            fields.processes.value.split("\n"), fields.windows.value.split("\n")
        );
        processTable.prune();
        windowTable.prune();
        updateForeground(foregroundRecords);
        scope.prune(rules);
        dialog.close();
    } catch {
        error.textContent = "保存失败，请检查黑名单文件是否可写。";
    } finally {
        save.disabled = cancel.disabled = false;
    }
};

function addText(cell, text, className) {
    const span = document.createElement("span");
    span.textContent = text;
    if (className) span.className = className;
    cell.append(span);
    return span;
}

function addExclude(row, group) {
    if (isReplay) return;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "exclude";
    button.textContent = "排除";
    button.title = group === "processes" ? "将进程名加入黑名单" : "将窗口标题加入黑名单";
    button.onclick = () => editBlacklist(group, row.dataset.name);
    row.insertCell().append(button);
}

function createTable(id, countId, runningText, stoppedText) {
    const table = document.getElementById(id);
    const [running, stopped] = table.tBodies;
    const count = document.getElementById(countId);
    const active = new Map();

    // 保存规则时清掉界面已有的行，包括本次监测中已经结束的记录。
    function prune() {
        for (const row of table.querySelectorAll("tbody tr")) {
            if (matches(rules.processes, row.dataset.owner) ||
                (id === "windows" && matches(rules.windows, row.dataset.name))) {
                if (row.parentElement === running) active.delete(Number(row.dataset.key));
                row.remove();
            }
        }
        count.textContent = active.size;
    }

    function update(timestamp, {added, exited, renamed = []}, owners = {}) {
        for (const {duration, start} of active.values()) {
            const seconds = Math.max(0, Math.floor(timestamp - start));
            duration.textContent = formatDuration(seconds);
        }

        // 先冻结旧记录，再处理本轮复用的 PID 或窗口句柄。
        for (const key of exited) {
            const record = active.get(key);
            if (!record) continue;
            record.status.textContent = stoppedText;
            stopped.prepend(record.row);
            active.delete(key);
        }

        for (const [key, title] of renamed) {
            const record = active.get(key);
            if (!record) continue;
            if (matches(rules.windows, title)) {
                record.row.remove();
                active.delete(key);
            } else {
                record.row.dataset.name = title;
                record.nameText.textContent = title;
            }
        }

        for (const [pid, name, hwnd] of added) {
            const owner = hwnd === undefined ? name : owners[pid] || "";
            if (matches(rules.processes, owner) || (hwnd !== undefined && matches(rules.windows, name))) continue;
            const row = running.insertRow();
            row.dataset.owner = owner;
            row.dataset.name = name;
            row.dataset.key = hwnd ?? pid;
            const identity = row.insertCell();
            const nameText = addText(identity, name);
            const identifiers = hwnd === undefined ? `PID ${pid}` : `PID ${pid} · HWND ${hwnd}`;
            addText(identity, identifiers, "detail");
            const timing = row.insertCell();
            const duration = addText(timing, "00:00:00");
            const status = addText(timing, runningText, "detail");
            addExclude(row, id);
            active.set(hwnd ?? pid, {row, nameText, start: timestamp, status, duration});
        }
        count.textContent = active.size;
    }

    return {update, prune};
}

const processTable = createTable("processes", "processCount", "运行中", "已停止");
const windowTable = createTable("windows", "windowCount", "已打开", "已关闭");

const localTime = new Intl.DateTimeFormat("zh-CN", {
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
});

function clockTime(timestamp) {
    return localTime.format(new Date(timestamp * 1000));
}

const foregroundBody = document.getElementById("foregroundRows");
const foregroundStatus = document.getElementById("foregroundStatus");
let foregroundRecords = [];
let currentClock = null;

function updateForeground(records) {
    const visible = records.filter(item =>
        !matches(rules.processes, item.name) && !matches(rules.windows, item.title)
    );
    const current = visible.find(item => item.end === null);
    // 只有区间发生变化时才替换行，让排除按钮在计时期间保留键盘焦点。
    const changed = visible.length !== foregroundRecords.length || visible.some((item, i) => {
        const old = foregroundRecords[i];
        return item.start !== old.start || item.end !== old.end || item.hwnd !== old.hwnd ||
            item.pid !== old.pid || item.name !== old.name || item.title !== old.title ||
            (item.end !== null && item.seconds !== old.seconds);
    });
    if (changed) {
        const fragment = document.createDocumentFragment();
        currentClock = null;
        for (const item of visible) {
            const row = document.createElement("tr");
            row.dataset.name = item.title;
            const identity = row.insertCell();
            addText(identity, item.title || "无标题窗口");
            const process = item.name || `PID ${item.pid}`;
            addText(identity, item.end === null ? `当前 · ${process}` : process, "detail");
            const timing = row.insertCell();
            const duration = addText(timing, formatDuration(item.seconds));
            addText(timing, `开始 ${clockTime(item.start)}`, "detail");
            if (item.end === null) {
                row.className = "current";
                currentClock = {duration};
            }
            addExclude(row, "windows");
            fragment.append(row);
        }
        foregroundBody.replaceChildren(fragment);
    }
    if (currentClock && current) {
        currentClock.seconds = current.seconds;
        currentClock.received = performance.now();
        currentClock.duration.textContent = formatDuration(current.seconds);
    }
    foregroundStatus.textContent = visible.length && !current ? "暂无当前窗口" : "";
    foregroundRecords = visible;
}

if (!isReplay) window.setInterval(() => {
    if (currentClock) {
        const elapsed = (performance.now() - currentClock.received) / 1000;
        currentClock.duration.textContent = formatDuration(currentClock.seconds + elapsed);
    }
}, 1000);

const activityBody = document.getElementById("activityRows");
const activityState = document.getElementById("activityState");

function updateActivity(samples) {
    const fragment = document.createDocumentFragment();
    if (samples) {
        for (let i = samples.length - 1; i >= 0; i--) {
            const sample = samples[i];
            const row = document.createElement("tr");
            row.insertCell().textContent = clockTime(sample.timestamp);
            if (sample.keys === null) {
                const cell = row.insertCell();
                cell.colSpan = 4;
                cell.textContent = "有操作，次数未知";
                cell.title = "系统检测到输入，未收到键鼠计数。请检查前台应用与 LifeBroad 的运行权限。";
                fragment.append(row);
                continue;
            }
            for (const key of ["keys", "clicks", "wheel", "moves"]) {
                row.insertCell().textContent = sample[key] ?? "—";
            }
            fragment.append(row);
        }
    }
    activityBody.replaceChildren(fragment);
    activityState.textContent = isReplay ? "此时段无键鼠记录" : samples === null ? "键鼠采集不可用" : "等待键鼠统计";
}

const audioBody = document.getElementById("audioRows");
const audioState = document.getElementById("audioState");

function addLevel(cell, sample) {
    if (!Number.isFinite(sample?.active)) {
        addText(cell, "未获取", "audio-missing");
        return;
    }
    const percentage = sample.active;
    cell.title = `活跃度 ${percentage}%`;
    const level = document.createElement("span");
    level.className = "audio-level";
    addText(level, `${percentage}%`);
    const meter = document.createElement("span");
    meter.className = "audio-meter";
    meter.setAttribute("aria-hidden", "true");
    const fill = document.createElement("span");
    fill.style.width = `${percentage}%`;
    meter.append(fill);
    if (Number.isFinite(sample.peak)) {
        cell.title += ` · 峰值 ${sample.peak}%`;
        const peak = document.createElement("i");
        peak.style.left = `${sample.peak}%`;
        meter.append(peak);
    }
    level.append(meter);
    cell.append(level);
}

function updateAudio(output, input) {
    const fragment = document.createDocumentFragment();
    for (const sample of pairAudio(output, input)) {
        const row = document.createElement("tr");
        row.insertCell().textContent = clockTime(sample.timestamp);
        addLevel(row.insertCell(), sample.output);
        addLevel(row.insertCell(), sample.input);
        fragment.append(row);
    }
    audioBody.replaceChildren(fragment);
    audioState.textContent = isReplay ? "此时段无音频记录" :
        output === null && input === null ? "音频采集不可用" : "等待音频统计";
}

const screenBody = document.getElementById("screenRows");
let lastScreenTime = null;

function updateScreen(latest, samples = []) {
    document.getElementById("screenStatus").textContent = isReplay ? "最近 60 秒" :
        latest ? `每 ${latest.interval} 秒` : "已关闭";
    document.getElementById("screenEmpty").textContent = isReplay ? "此时段无屏幕记录" : latest
        ? "等待屏幕采样" : "可在设置中开启屏幕活跃度记录";
    // 屏幕采样间隔可长于主循环。没有新读数时保留原有行和滚动位置。
    const timestamp = samples.at(-1)?.timestamp ?? null;
    if (!isReplay && timestamp === lastScreenTime) return;
    lastScreenTime = timestamp;
    const fragment = document.createDocumentFragment();
    for (let i = samples.length - 1; i >= 0; i--) {
        const sample = samples[i];
        const row = document.createElement("tr");
        row.insertCell().textContent = clockTime(sample.timestamp);
        const cell = row.insertCell();
        if (sample.status === "ok") addLevel(cell, sample);
        else addText(cell, screenLabel(sample), "audio-missing");
        fragment.append(row);
    }
    screenBody.replaceChildren(fragment);
}

function updateTables(changes) {
    const {timestamp, processes, windows, owners, foreground = [], activity = [], audio, audioInput} = changes;
    processTable.update(timestamp, processes);
    windowTable.update(timestamp, windows, owners);
    updateForeground(foreground);
    updateActivity(activity);
    updateAudio(audio, audioInput);
    updateScreen(changes.screen, changes.screenSamples);
    if (!isMini) screenSettings.update(changes.screen);
    scope.update(changes, rules);
}
