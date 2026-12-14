/* PltProgress: helper thanh tiến trình dùng chung (XHR upload/process/download). */
(function (root) {
    'use strict';

    var PHASES = { upload: [0, 40], process: [40, 90], download: [90, 100] };

    function clamp01(x) {
        x = Number(x);
        if (!isFinite(x)) return 0;
        return x < 0 ? 0 : (x > 1 ? 1 : x);
    }

    function overallPercent(phase, fraction) {
        if (phase === 'done') return 100;
        var r = PHASES[phase];
        if (!r) return 0;
        return Math.round(r[0] + (r[1] - r[0]) * clamp01(fraction));
    }

    function estimateProcessing(elapsedMs, expectedMs) {
        var exp = Number(expectedMs);
        if (!(exp > 0)) exp = 8000;
        var el = Number(elapsedMs);
        if (!(el > 0)) el = 0;
        return Math.min(0.95, 1 - Math.exp(-el / exp));
    }

    function estimateMs(bytes, opts) {
        opts = opts || {};
        var baseMs = opts.baseMs !== undefined ? opts.baseMs : 3000;
        var msPerMB = opts.msPerMB !== undefined ? opts.msPerMB : 1500;
        var minMs = opts.minMs !== undefined ? opts.minMs : 2000;
        var maxMs = opts.maxMs !== undefined ? opts.maxMs : 120000;
        var v = baseMs + (Number(bytes) || 0) / (1024 * 1024) * msPerMB;
        return Math.min(maxMs, Math.max(minMs, v));
    }

    function formatBytes(n) {
        n = Number(n) || 0;
        if (n <= 0) return '0 B';
        var units = ['B', 'KB', 'MB', 'GB', 'TB'];
        var i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
        var v = n / Math.pow(1024, i);
        return (Math.round(v * 100) / 100) + ' ' + units[i];
    }

    function parseFilename(cd, fallback) {
        if (!cd) return fallback;
        var m = /filename\*\s*=\s*(?:UTF-8|utf-8)?''([^;]+)/i.exec(cd);
        if (m) {
            try {
                var v = decodeURIComponent(m[1].trim().replace(/^"|"$/g, ''));
                if (v) return v;
            } catch (e) { /* bỏ qua */ }
        }
        m = /filename\s*=\s*("([^"]*)"|[^;]+)/i.exec(cd);
        if (m) {
            var s = (m[2] !== undefined ? m[2] : m[1]).trim().replace(/^"|"$/g, '');
            if (s) return s;
        }
        return fallback;
    }

    function request(url, opts) {
        opts = opts || {};
        var method = opts.method || 'POST';
        var onProgress = opts.onProgress;
        return new Promise(function (resolve, reject) {
            var xhr = new XMLHttpRequest();
            var timer = null;
            var procStart = 0;
            var inProcess = false;

            function emit(info) {
                if (typeof onProgress !== 'function') return;
                try { onProgress(info); } catch (e) { /* bỏ qua */ }
            }
            function stopTimer() {
                if (timer) { clearInterval(timer); timer = null; }
            }
            function startProcess() {
                if (inProcess) return;
                inProcess = true;
                procStart = Date.now();
                emit({ phase: 'process', fraction: 0, percent: overallPercent('process', 0) });
                timer = setInterval(function () {
                    var f = estimateProcessing(Date.now() - procStart, opts.expectedMs);
                    emit({ phase: 'process', fraction: f, percent: overallPercent('process', f) });
                }, 250);
            }

            xhr.open(method, url, true);
            xhr.responseType = 'blob';
            var headers = opts.headers || {};
            Object.keys(headers).forEach(function (k) { xhr.setRequestHeader(k, headers[k]); });

            if (xhr.upload) {
                xhr.upload.onprogress = function (e) {
                    var total = e.lengthComputable ? e.total : 0;
                    var fr = total ? e.loaded / total : 0;
                    emit({ phase: 'upload', loaded: e.loaded, total: total, fraction: fr,
                           percent: overallPercent('upload', fr) });
                };
                xhr.upload.onload = function () { startProcess(); };
            }
            xhr.onreadystatechange = function () {
                if (xhr.readyState === 2) startProcess();
            };
            xhr.onprogress = function (e) {
                stopTimer();
                inProcess = true;
                if (e.lengthComputable && e.total) {
                    var fr = e.loaded / e.total;
                    emit({ phase: 'download', loaded: e.loaded, total: e.total, fraction: fr,
                           percent: overallPercent('download', fr) });
                } else {
                    emit({ phase: 'download', loaded: e.loaded, total: 0, fraction: 0, percent: 90 });
                }
            };
            xhr.onload = function () {
                stopTimer();
                emit({ phase: 'done', fraction: 1, percent: 100 });
                function blobToText() {
                    var b = xhr.response;
                    if (b == null) return Promise.resolve('');
                    if (typeof b.text === 'function') return b.text();
                    return new Promise(function (res, rej) {
                        var fr = new FileReader();
                        fr.onload = function () { res(String(fr.result)); };
                        fr.onerror = function () { rej(fr.error); };
                        fr.readAsText(b);
                    });
                }
                resolve({
                    ok: xhr.status >= 200 && xhr.status < 300,
                    status: xhr.status,
                    statusText: xhr.statusText,
                    headers: { get: function (name) { return xhr.getResponseHeader(name); } },
                    blob: function () { return Promise.resolve(xhr.response); },
                    text: function () { return blobToText(); },
                    json: function () { return blobToText().then(function (t) { return JSON.parse(t); }); }
                });
            };
            xhr.onerror = function () {
                stopTimer();
                reject(new TypeError('Failed to fetch (NetworkError)'));
            };
            xhr.onabort = xhr.ontimeout = function () {
                stopTimer();
                reject(new Error('Yêu cầu đã bị huỷ hoặc quá thời gian'));
            };

            try { xhr.send(opts.body === undefined ? null : opts.body); }
            catch (e) { stopTimer(); reject(e); }
        });
    }

    function labelFor(info, labels) {
        labels = labels || {};
        var p = info.phase;
        if (labels[p]) return labels[p];
        if (p === 'upload') return 'Đang tải lên… ' + Math.round((info.fraction || 0) * 100) + '%';
        if (p === 'process') return 'Đang xử lý trên máy chủ…';
        if (p === 'download') return 'Đang tải kết quả về…';
        if (p === 'done') return 'Hoàn tất';
        return '';
    }

    function makeController(els, simple) {
        var c = {
            show: function () { if (els.container) els.container.style.display = ''; },
            hide: function () { if (els.container) els.container.style.display = 'none'; },
            set: function (percent, text) {
                var p = Math.max(0, Math.min(100, Math.round(Number(percent) || 0)));
                if (els.root) {
                    els.root.classList.remove('is-indeterminate');
                    els.root.classList.remove('is-error');
                    els.root.classList.remove('is-done');
                    els.root.setAttribute('aria-valuenow', String(p));
                }
                if (els.bar) {
                    els.bar.style.animation = 'none';
                    els.bar.style.width = p + '%';
                }
                if (els.percent) els.percent.textContent = p + '%';
                if (text !== undefined && els.text) els.text.textContent = text;
            },
            indeterminate: function (text) {
                if (els.root) els.root.classList.add('is-indeterminate');
                if (els.bar && !simple) els.bar.style.animation = '';
                if (els.percent) els.percent.textContent = '';
                if (text !== undefined && els.text) els.text.textContent = text;
            },
            done: function (text) {
                c.set(100, text !== undefined ? text : 'Hoàn tất');
                if (els.root) els.root.classList.add('is-done');
            },
            fail: function (text, percent) {
                if (els.root) {
                    els.root.classList.remove('is-indeterminate');
                    els.root.classList.remove('is-done');
                    els.root.classList.add('is-error');
                }
                if (percent !== undefined) {
                    var p = Math.max(0, Math.min(100, Math.round(Number(percent) || 0)));
                    if (els.root) els.root.setAttribute('aria-valuenow', String(p));
                    if (els.bar) els.bar.style.width = p + '%';
                    if (els.percent) els.percent.textContent = p + '%';
                }
                if (els.bar) { els.bar.style.animation = 'none'; }
                if (text !== undefined && els.text) els.text.textContent = text;
            },
            update: function (info, labels) {
                if (!info) return;
                c.show();
                c.set(info.percent, labelFor(info, labels));
                if (info.phase === 'done' && els.root) els.root.classList.add('is-done');
            }
        };
        return c;
    }

    function create(host, opts) {
        opts = opts || {};
        if (typeof host === 'string' && root.document) host = root.document.getElementById(host);
        if (!host || !root.document) return makeController({}, true);
        var d = root.document;
        var rootEl = d.createElement('div');
        rootEl.className = 'plt-progress' + (opts.size === 'sm' ? ' plt-progress--sm' : '');
        rootEl.setAttribute('role', 'progressbar');
        rootEl.setAttribute('aria-valuemin', '0');
        rootEl.setAttribute('aria-valuemax', '100');
        rootEl.setAttribute('aria-valuenow', '0');
        var head = d.createElement('div');
        head.className = 'plt-progress-head';
        var text = d.createElement('span');
        text.className = 'plt-progress-text';
        var pct = d.createElement('span');
        pct.className = 'plt-progress-percent';
        head.appendChild(text);
        head.appendChild(pct);
        var track = d.createElement('div');
        track.className = 'plt-progress-track';
        var fill = d.createElement('div');
        fill.className = 'plt-progress-fill';
        fill.style.width = '0%';
        track.appendChild(fill);
        rootEl.appendChild(head);
        rootEl.appendChild(track);
        host.innerHTML = '';
        host.appendChild(rootEl);
        return makeController({ container: host, root: rootEl, bar: fill, percent: pct, text: text }, false);
    }

    function bind(o) {
        o = o || {};
        var d = root.document;
        function el(x) { return (typeof x === 'string' && d) ? d.getElementById(x) : (x || null); }
        var container = el(o.container);
        return makeController({
            container: container, root: null,
            bar: el(o.bar), percent: el(o.percent), text: el(o.text)
        }, true);
    }

    function runQueue(items, worker, opts) {
        opts = opts || {};
        items = items || [];
        var conc = Math.max(1, opts.concurrency || 1);
        var results = new Array(items.length);
        var next = 0;
        var doneCount = 0;
        function lane() {
            if (next >= items.length) return Promise.resolve();
            var idx = next++;
            var item = items[idx];
            var p;
            try { p = Promise.resolve(worker(item, idx)); } catch (e) { p = Promise.reject(e); }
            return p.then(function (v) {
                results[idx] = { item: item, ok: true, value: v };
            }, function (err) {
                results[idx] = { item: item, ok: false, error: err };
            }).then(function () {
                doneCount++;
                if (typeof opts.onUpdate === 'function') {
                    try { opts.onUpdate(doneCount, items.length, results[idx]); } catch (e) { /* bỏ qua */ }
                }
                return lane();
            });
        }
        var lanes = [];
        for (var i = 0; i < Math.min(conc, items.length); i++) lanes.push(lane());
        return Promise.all(lanes).then(function () { return results; });
    }

    root.PltProgress = {
        PHASES: PHASES,
        overallPercent: overallPercent,
        estimateProcessing: estimateProcessing,
        estimateMs: estimateMs,
        formatBytes: formatBytes,
        parseFilename: parseFilename,
        request: request,
        create: create,
        bind: bind,
        runQueue: runQueue
    };
})(typeof window !== 'undefined' ? window : this);
