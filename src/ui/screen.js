const screenSettings = (() => {
    const byId = id => document.getElementById(id);
    const form = byId("screenForm");
    const fields = form.elements;
    const grid = byId("screenGrid");
    const lines = byId("screenLines");
    const focus = byId("screenFocus");
    const dimensions = byId("screenDimensions");
    const stop = byId("screenStop");
    const apply = byId("screenApply");
    const status = byId("screenSaveStatus");
    let applied;
    let sample;

    function update(sampleValue) {
        sample = sampleValue;
        let reading = "—";
        if (applied?.enabled) {
            reading = "等待采样";
            if (sample?.status === "baseline") reading = "已建立基准";
            if (sample?.status === "ok" && Number.isFinite(sample.active)) {
                reading = `${Number(sample.active.toFixed(2))}%`;
            }
            if (sample?.status === "error") reading = "未获取 · 采样失败";
            if (sample && sample.status !== "waiting" && Number.isFinite(sample.timestamp)) {
                reading += " · " + clockTime(sample.timestamp);
            }
        }
        byId("screenReading").textContent = reading;
    }

    function draft() {
        return {
            enabled: fields.enabled.checked,
            blocks: fields.blocks.valueAsNumber,
            mode: fields.mode.value,
            strength: fields.strength.valueAsNumber,
            interval: fields.interval.valueAsNumber,
            color: fields.color.value,
            baseline: fields.baseline.valueAsNumber
        };
    }

    function draw({width, height, blocks, focus: point}) {
        grid.setAttribute("viewBox", `0 0 ${width} ${height}`);
        grid.style.setProperty("--screen-ratio", width / height);
        lines.setAttribute("d", blocks.map(([l, t, r, b]) => `M${l} ${t}H${r}V${b}H${l}Z`).join(""));
        focus.toggleAttribute("hidden", !point);
        if (point) {
            focus.setAttribute("cx", point[0]);
            focus.setAttribute("cy", point[1]);
            focus.setAttribute("r", Math.min(width, height) * 0.012);
        }
        dimensions.textContent = `${width} × ${height} · ${blocks.length} 块`;
    }

    async function setup(api) {
        try {
            applied = await api.getScreenSettings();
        } catch {
            byId("screenState").textContent = "无法读取屏幕设置";
            return;
        }

        function fill(settings) {
            fields.enabled.checked = settings.enabled;
            for (const key of ["blocks", "mode", "strength", "interval", "color", "baseline"]) {
                fields[key].value = settings[key];
            }
        }

        const view = byId("settingsView");
        let x = 0.5, y = 0.5;
        let pending = false;
        let running = false;
        let revision = 0;
        let timer = 0;
        let unsavedStop = false;

        function schedulePreview() {
            if (view.hidden) return;
            pending = true;
            if (!running && !timer) timer = setTimeout(preview, 40);
        }

        async function preview() {
            timer = 0;
            pending = false;
            if (view.hidden || fields.screenFields.disabled) return;
            const valid = form.checkValidity();
            const version = revision;
            if (valid) {
                running = true;
                try {
                    const follow = fields.mode.value === "cursor";
                    const layout = await api.previewScreen(draft(), follow ? x : 0.5, follow ? y : 0.5);
                    if (version === revision) draw(layout);
                    return;
                } catch {
                    if (version !== revision) return;
                } finally {
                    running = false;
                    if (pending) schedulePreview();
                }
            }
            lines.removeAttribute("d");
            focus.setAttribute("hidden", "");
            dimensions.textContent = valid ? "预览不可用" : "请检查输入范围";
        }

        function edited() {
            const uniform = fields.mode.value === "uniform";
            if (uniform && !fields.strength.validity.valid) fields.strength.value = applied.strength;
            fields.strength.disabled = uniform;
            byId("screenStrength").hidden = uniform;
            byId("screenPreviewHint").hidden = fields.mode.value !== "cursor";
            const values = draft();
            const dirty = unsavedStop || Object.keys(values).some(key => values[key] !== applied[key]);
            apply.disabled = !dirty;
            status.toggleAttribute("data-error", unsavedStop);
            status.textContent = unsavedStop ? "本次已停止，关闭设置未保存，下次可能重新开启。请重试。"
                : dirty ? "有未保存的更改" : "";
            revision++;
            schedulePreview();
        }

        function showApplied() {
            byId("screenState").textContent = applied.enabled ? "正在记录" : "记录已关闭";
            stop.hidden = !applied.enabled;
            update(sample);
        }

        async function save(immediateStop) {
            if (fields.screenFields.disabled) return;
            const values = immediateStop ? {...applied, enabled: false} : draft();
            fields.screenFields.disabled = apply.disabled = stop.disabled = true;
            status.textContent = "保存中…";
            let succeeded = false;
            try {
                applied = await api.saveScreenSettings(values);
                unsavedStop = false;
                if (immediateStop) fields.enabled.checked = false;
                else fill(applied);
                sample = null;
                showApplied();
                succeeded = true;
            } catch {
                // 关闭先停采再写文件。区分本次已停止和关闭请求未送达。
                if (!values.enabled && applied.enabled) {
                    const current = await api.getScreenSettings().catch(() => null);
                    if (current && !current.enabled) {
                        applied = current;
                        unsavedStop = true;
                        fields.enabled.checked = false;
                        showApplied();
                    }
                }
            } finally {
                fields.screenFields.disabled = stop.disabled = false;
                edited();
                if (!succeeded && !unsavedStop) status.textContent = "保存失败，请重试";
                else if (apply.disabled) status.textContent = "已保存";
            }
        }

        fill(applied);
        fields.screenFields.disabled = false;
        edited();
        showApplied();
        form.oninput = edited;
        form.onsubmit = event => {
            event.preventDefault();
            if (!apply.disabled) save(false);
        };
        stop.onclick = () => save(true);
        new MutationObserver(schedulePreview).observe(view, {attributes: true, attributeFilter: ["hidden"]});
        grid.onpointermove = event => {
            if (fields.mode.value !== "cursor") return;
            const box = grid.getBoundingClientRect();
            x = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
            y = Math.min(1, Math.max(0, (event.clientY - box.top) / box.height));
            schedulePreview();
        };
    }

    return {setup, update};
})();
