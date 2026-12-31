const replayTotalRate = typeof module === "undefined" ? totalRate : require("./scope-data.js").totalRate;
const replayKinds = {"进程": "processes", "窗口": "windows", "前台": "foreground"};
const REPLAY_SECONDS = 60;
const REPLAY_RECENT_RUNS = 50;

function replayUpperBound(rows, timestamp, timeOf) {
    let left = 0;
    let right = rows.length;
    while (left < right) {
        const middle = Math.floor((left + right) / 2);
        if (timeOf(rows[middle]) <= timestamp) left = middle + 1;
        else right = middle;
    }
    return left;
}

function replaySamples(rows, cutoff, timestamp) {
    const timeOf = row => row[0];
    return rows.slice(replayUpperBound(rows, cutoff, timeOf), replayUpperBound(rows, timestamp, timeOf));
}

// 按开始时间二分；用子树的最晚结束时间跳过游标窗口之前的记录。
function replayTree(rows, left = 0, right = rows.length) {
    if (left >= right) return null;
    const middle = Math.floor((left + right) / 2);
    const row = rows[middle];
    const before = replayTree(rows, left, middle);
    const after = replayTree(rows, middle + 1, right);
    const lastEnd = Math.max(row.end, before?.lastEnd ?? -Infinity, after?.lastEnd ?? -Infinity);
    return {row, before, after, lastEnd};
}

function replayOverlaps(node, cutoff, timestamp, result = []) {
    if (node && node.lastEnd > cutoff) {
        replayOverlaps(node.before, cutoff, timestamp, result);
        if (node.row.start <= timestamp) {
            if (node.row.end > cutoff) result.push(node.row);
            replayOverlaps(node.after, cutoff, timestamp, result);
        }
    }
    return result;
}

function replayRun(row, timestamp) {
    const {start, end, seconds, status, ...fields} = row;
    if (end <= timestamp) return {...fields, start, end, seconds};
    return {...fields, start, end: null, seconds: timestamp - start};
}

function replayByDuration(a, b) {
    return b.seconds - a.seconds || a.start - b.start;
}

class ReplayData {
    constructor(day) {
        this.day = day;
        const groups = {processes: [], windows: [], foreground: []};
        for (const [kind, name, title, pid, hwnd, start, end, seconds, status] of day.runs) {
            const run = {pid, name, start, end, seconds, status};
            if (kind === "窗口") {
                Object.assign(run, {hwnd, name: title, owner: name});
            } else if (kind === "前台") {
                Object.assign(run, {hwnd, title});
            }
            groups[replayKinds[kind]].push(run);
        }
        this.groups = Object.fromEntries(Object.entries(groups).map(([kind, rows]) => [
            kind, {
                tree: replayTree(rows),
                ended: rows.sort((a, b) => a.end - b.end || a.start - b.start)
            }
        ]));
    }

    frame(timestamp) {
        const cutoff = timestamp - REPLAY_SECONDS;
        const visible = kind => replayOverlaps(this.groups[kind].tree, cutoff, timestamp)
            .map(row => replayRun(row, timestamp));
        const samples = rows => replaySamples(rows, cutoff, timestamp);
        const audio = rows => samples(rows).map(([timestamp, active, peak]) => ({timestamp, active, peak}));
        const screenSamples = samples(this.day.screen)
            .map(([timestamp, active, status, start]) => ({timestamp, active, status, start}));
        return {
            start: this.day.start,
            timestamp,
            processes: visible("processes").sort(replayByDuration),
            windows: visible("windows").sort(replayByDuration),
            foreground: visible("foreground"),
            activity: samples(this.day.activity).map(([timestamp, keys, clicks, wheel, moves, rapidClicks]) => {
                const point = {timestamp, keys, clicks, wheel, moves};
                if (rapidClicks != null) point.rapidClicks = rapidClicks;
                return {...point, total: replayTotalRate(point)};
            }),
            audio: audio(this.day.audio),
            audioInput: audio(this.day.audioInput),
            screen: screenSamples.at(-1) ?? null,
            screenSamples
        };
    }

    list(timestamp) {
        return Object.fromEntries(Object.entries(this.groups).map(([kind, {tree, ended}]) => {
            const active = replayOverlaps(tree, timestamp, timestamp).map(row => ({
                ...replayRun(row, timestamp), status: "运行中"
            }));
            if (kind !== "foreground") active.sort(replayByDuration);
            const index = replayUpperBound(ended, timestamp, row => row.end);
            const recent = ended.slice(Math.max(0, index - REPLAY_RECENT_RUNS), index).reverse().map(row => ({
                ...replayRun(row, timestamp), status: row.status
            }));
            return [kind, active.concat(recent)];
        }));
    }
}

if (typeof module !== "undefined") module.exports = {ReplayData};
