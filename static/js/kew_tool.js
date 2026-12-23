/* Xử lý KEW: nạp một ZIP/RAR, theo dõi tiến trình, sửa bảng thiết bị, tải kết quả. */
(function () {
    'use strict';

    var POLL_MS = 800;
    var RETRY_MS = 2000;
    var MAX_FAILURES = 10;
    var EXPIRED_MSG = 'Kết quả đã hết hạn (4 giờ không dùng), hãy xử lý lại.';
    var GONE_MSG = 'Tiến trình không còn trên máy chủ, hãy nạp lại file đo.';
    var DISCARD_MSG = 'Bảng có thay đổi chưa cập nhật. Bấm lần nữa để bỏ thay đổi và xử lý file đo mới.';
    var STORE_KEY = 'kew1.task';
    var DOWNLOAD_GAP_MS = 400;     // nghỉ giữa hai file khi tải nhiều file
    var REVOKE_MS = 60000;

    /* Tên dự án mặc định; phải khớp default_project_name trong modules/kew/pipeline.py */
    function defaultProjectName(fileName) {
        var parts = String(fileName || '').split(/[\\/]/);
        var name = parts[parts.length - 1].trim().replace(/\.(zip|rar)$/i, '').trim();
        for (;;) {
            var shorter = name.replace(/(_tron_bo|_processed)(\s*\(\d+\))?$/i, '').trim();
            if (shorter === name) return name;
            name = shorter;
        }
    }

    /* 'upload': value là tỉ lệ 0..1; 'server': value là phần trăm máy chủ 0..100; 'done': 100 */
    function overallPercent(phase, value) {
        if (phase === 'done') return 100;
        var v = Number(value);
        if (!isFinite(v) || v < 0) v = 0;
        if (phase === 'upload') return Math.round(15 * Math.min(1, v));
        if (phase === 'server') return Math.round(15 + 0.85 * Math.min(100, v));
        return 0;
    }

    function isZipName(name) {
        return /\.(zip|rar)$/i.test(String(name || ''));
    }

    window.KewTool = {
        defaultProjectName: defaultProjectName,
        overallPercent: overallPercent,
        isZipName: isZipName
    };

    function init() {
        function $(id) { return document.getElementById(id); }
        var drop = $('kew1-drop');
        if (!drop) return;

        var input = $('kew1-zip-input');
        var nameInput = $('kew1-project-name');
        var runBtn = $('btn-kew1-run');
        var resumeBtn = $('btn-kew1-resume');
        var reportBox = $('kew1-reports');
        var statusEl = $('kew1-status');
        var errorEl = $('kew1-error');

        var file = null;
        var nameTouched = false;
        var busy = false;
        var runSeq = 0;
        var taskId = null;
        var failures = 0;
        var percent = 0;
        var bar = null;
        var table = null;       // bảng thiết bị (KewDevices)
        var tableReady = false;
        var updating = false;   // đang dựng lại báo cáo từ bảng
        var restoring = false;  // đang khôi phục task sau khi tải lại trang
        var discardArmed = false;
        var picks = [];         // file tải được đang hiện: {key, filename, label, box, button}
        var names = [];         // ô tên file trong bảng: {el, filename}
        var unpicked = Object.create(null);  // khóa file người dùng đã bỏ tích
        var pickAll = $('kew1-pick-all');
        var downloadBtn = $('btn-kew1-download');
        var downloadStatus = $('kew1-dl-status');

        function store(id) {
            try {
                if (id) window.sessionStorage.setItem(STORE_KEY, id);
                else window.sessionStorage.removeItem(STORE_KEY);
            } catch (e) { /* trình duyệt chặn lưu trữ: chỉ mất khả năng khôi phục */ }
        }

        function stored() {
            try {
                return window.sessionStorage.getItem(STORE_KEY);
            } catch (e) {
                return null;
            }
        }

        function dirty() {
            return !!(table && tableReady && table.isDirty());
        }

        function syncButtons() {
            var changed = dirty();
            if (!table) return;
            $('btn-kew1-update').disabled = busy || !changed;
            $('btn-kew1-undo').disabled = busy || !changed;
            $('kew1-stale').hidden = !changed;
        }

        function picked() {
            return picks.filter(function (p) { return p.box.checked; });
        }

        function syncPicks() {
            var n = picked().length;
            var total = picks.length;
            downloadBtn.textContent = !n ? 'Chưa chọn file' :
                (n === total ? 'Tải tất cả (' + total + ')' : 'Tải ' + n + ' file đã chọn');
            downloadBtn.disabled = busy || !n;
            pickAll.checked = n > 0 && n === total;
            pickAll.indeterminate = n > 0 && n < total;
            pickAll.disabled = busy || !total;
            picks.forEach(function (p) {
                p.box.disabled = busy;
                p.button.disabled = busy;
            });
            $('kew1-multi-hint').hidden = n < 2;
        }

        /* Tên hiện trên trang theo loại file nén đang chọn */
        function shownName(filename) {
            return typeof PltArchive === 'undefined' ? filename : PltArchive.nameFor(filename);
        }

        function checkboxes() {
            return Array.prototype.slice.call(reportBox.querySelectorAll('input[type="checkbox"]'));
        }

        function formatSize(n) {
            if (typeof PltProgress !== 'undefined') return PltProgress.formatBytes(n);
            return Math.round((Number(n) || 0) / 1024) + ' KB';
        }

        function setBusy(on) {
            busy = on;
            runBtn.disabled = on || !file;
            nameInput.disabled = on;
            input.disabled = on;
            drop.setAttribute('aria-disabled', on ? 'true' : 'false');
            checkboxes().forEach(function (c) { c.disabled = on; });
            if (table) table.setBusy(on);
            syncPicks();
            syncButtons();
        }

        function setProgress(value, text) {
            percent = Math.max(percent, value);
            if (bar) bar.set(percent, '');
            else $('kew1-progress').textContent = percent + '%';
            if (text !== undefined) statusEl.textContent = text;
        }

        function resetProgress() {
            percent = 0;
            var host = $('kew1-progress');
            host.textContent = '';
            bar = typeof PltProgress === 'undefined' ? null : PltProgress.create(host);
        }

        function addItems(list, items) {
            (items || []).forEach(function (text) {
                var li = document.createElement('li');
                li.textContent = String(text);
                list.appendChild(li);
            });
        }

        function hideError() {
            errorEl.hidden = true;
            errorEl.textContent = '';
        }

        function showErrors(errors) {
            errorEl.textContent = '';
            var list = document.createElement('ul');
            addItems(list, errors);
            errorEl.appendChild(list);
            errorEl.hidden = false;
        }

        function showWarnings(warnings) {
            var box = $('kew1-warnings');
            var list = $('kew1-warnings-list');
            list.textContent = '';
            addItems(list, warnings);
            $('kew1-warnings-count').textContent = String((warnings || []).length);
            box.hidden = !(warnings && warnings.length);
        }

        function clearResults() {
            hideError();
            showWarnings([]);
            resumeBtn.hidden = true;
            $('kew1-result').hidden = true;
            picks = [];
            names = [];
            unpicked = Object.create(null);
            downloadStatus.textContent = '';
            syncPicks();
            updating = false;
            restoring = false;
            discardArmed = false;
            tableReady = false;
            if (table) {
                table.clear();
                $('kew1-devices').hidden = true;
                $('kew1-devices-note').textContent = '';
                $('kew1-stale').hidden = true;
            }
            $('kew1-files').querySelector('tbody').textContent = '';
            $('kew1-progress').textContent = '';
            statusEl.textContent = '';
            bar = null;
            percent = 0;
            taskId = null;
        }

        function selectFile(picked) {
            if (busy || !picked) return;
            hideError();
            discardArmed = false;
            if (!isZipName(picked.name)) {
                file = null;
                $('kew1-file-label').textContent = 'Chưa chọn file';
                runBtn.disabled = true;
                showErrors(['Vui lòng chọn file .zip hoặc .rar.']);
                return;
            }
            file = picked;
            $('kew1-file-label').textContent = picked.name + ' (' + formatSize(picked.size) + ')';
            if (!nameTouched) nameInput.value = defaultProjectName(picked.name).slice(0, 80);
            runBtn.disabled = false;
        }

        function fail(message) {
            updating = false;
            setBusy(false);
            statusEl.textContent = 'Không hoàn tất.';
            if (bar) bar.fail();
            showErrors([message]);
        }

        function saveBlob(blob, filename) {
            var url = URL.createObjectURL(blob);
            var a = document.createElement('a');
            a.href = url;
            a.setAttribute('download', filename);
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            setTimeout(function () { URL.revokeObjectURL(url); }, REVOKE_MS);
        }

        function downloadError(status) {
            if (status === 404 || status === 410) return EXPIRED_MSG;
            if (status === 400) return 'Máy chủ đang cập nhật báo cáo, hãy thử tải lại sau.';
            return 'Máy chủ đang lỗi, hãy thử tải lại sau.';
        }

        /* Tải lần lượt từng file qua blob: máy chủ trả lỗi thì trang không bị điều hướng */
        function downloadFiles(items, button) {
            if (busy || !taskId || !items.length) return;
            var base = '/api/kew/task-file/' + encodeURIComponent(taskId) + '/';
            var list = items.slice();
            var total = list.length;
            hideError();
            setBusy(true);

            function finish(message, error) {
                downloadStatus.textContent = message;
                if (error) showErrors([error]);
                setBusy(false);
                /* Khóa nút làm mất focus bàn phím: trả về nút vừa bấm */
                if (document.activeElement === document.body) button.focus();
            }

            function next(i) {
                var f = list[i];
                var stopped = 'Dừng ở file ' + (i + 1) + '/' + total + '.';
                downloadStatus.textContent = 'Đang tải ' + (i + 1) + '/' + total + ': ' + shownName(f.filename);
                var options = { cache: 'no-store' };
                if (typeof PltArchive !== 'undefined') options.headers = PltArchive.headers();
                fetch(base + encodeURIComponent(f.key), options).then(function (r) {
                    if (!r.ok) {
                        finish(stopped, downloadError(r.status));
                        return null;
                    }
                    return r.blob().then(function (blob) {
                        saveBlob(blob, typeof PltArchive === 'undefined' ? f.filename :
                            PltArchive.received(r, f.filename));
                        if (i + 1 < total) setTimeout(function () { next(i + 1); }, DOWNLOAD_GAP_MS);
                        else finish('Đã gửi ' + total + ' file, xem trong mục tải xuống của trình duyệt.');
                    });
                }).catch(function () {
                    finish(stopped, 'Không kết nối được máy chủ, hãy thử tải lại.');
                });
            }

            next(0);
        }

        function cell(row, text, className) {
            var td = document.createElement('td');
            td.textContent = text;
            if (className) td.className = className;
            row.appendChild(td);
            return td;
        }

        function statusText(f) {
            if (f.status === 'ok') return 'Đã tạo · ' + formatSize(f.size);
            if (f.status === 'skipped') return 'Không có: ' + f.reason;
            return 'Lỗi: ' + f.reason;
        }

        function renderResult(data) {
            var info = data.input || {};
            $('kew1-kind').textContent = (info.label || '') +
                (info.devices ? ' · ' + info.devices + ' thiết bị' : '');
            var notice = $('kew1-notice');
            notice.textContent = info.notice || '';
            notice.hidden = !info.notice;
            var body = $('kew1-files').querySelector('tbody');
            body.textContent = '';
            picks = [];
            names = [];
            (data.files || []).forEach(function (f) {
                var row = document.createElement('tr');
                var pickCell = cell(row, '', 'kew1-pick');
                var first = cell(row, '', 'kew1-name');
                var label = document.createElement('strong');
                label.textContent = f.label;
                var name = document.createElement('div');
                name.className = 'muted';
                name.textContent = shownName(f.filename);
                names.push({ el: name, filename: f.filename });
                first.appendChild(label);
                first.appendChild(name);
                cell(row, statusText(f), f.status === 'failed' ? 'kew1-name kew1-failed text-err' : 'kew1-name');
                var last = cell(row, '');
                if (f.status === 'ok') {
                    var btn = document.createElement('button');
                    btn.type = 'button';
                    btn.className = 'btn-ghost btn-sm';
                    btn.textContent = 'Tải';
                    btn.setAttribute('aria-label', 'Tải ' + f.label);
                    var box = document.createElement('input');
                    box.type = 'checkbox';
                    box.autocomplete = 'off';
                    box.checked = !unpicked[f.key];
                    box.setAttribute('aria-label', 'Chọn ' + f.label);
                    box.addEventListener('change', function () {
                        if (box.checked) delete unpicked[f.key];
                        else unpicked[f.key] = true;
                        syncPicks();
                    });
                    var item = { key: f.key, filename: f.filename, label: f.label, box: box, button: btn };
                    btn.addEventListener('click', function () { downloadFiles([item], btn); });
                    picks.push(item);
                    pickCell.appendChild(box);
                    last.appendChild(btn);
                }
                body.appendChild(row);
            });
            $('kew1-result').hidden = false;
            syncPicks();
        }

        function loadDevices(id, seq) {
            if (!table) return;
            tableReady = false;
            syncButtons();
            fetch('/api/kew/devices/' + encodeURIComponent(id)).then(function (r) {
                if (seq !== runSeq) return null;
                if (r.status === 404) {
                    table.clear();
                    $('kew1-devices').hidden = true;
                    return null;
                }
                if (!r.ok) throw new Error('HTTP ' + r.status);
                return r.json().then(function (data) {
                    if (seq !== runSeq) return;
                    $('kew1-devices').hidden = false;
                    tableReady = true;
                    table.load(data);
                    if (busy) table.setBusy(true);  // load() tự mở khóa bảng
                });
            }).catch(function () {
                if (seq === runSeq) showErrors(['Không tải được bảng thiết bị, hãy tải lại trang.']);
            });
        }

        function schedule(seq, ms) {
            setTimeout(function () { poll(seq); }, ms);
        }

        function retry(seq) {
            if (seq !== runSeq) return;
            failures += 1;
            if (failures >= MAX_FAILURES) {
                setBusy(false);
                statusEl.textContent = 'Tạm dừng theo dõi tiến trình.';
                showErrors(['Mất kết nối với máy chủ. Bấm «Kiểm tra lại tiến trình» khi mạng ổn định.']);
                resumeBtn.hidden = false;
                return;
            }
            statusEl.textContent = 'Mất kết nối, đang thử lại (' + failures + '/' + MAX_FAILURES + ')…';
            schedule(seq, RETRY_MS);
        }

        function handle(data, seq) {
            restoring = false;
            if (data.status === 'processing') {
                setProgress(overallPercent('server', data.progress), data.step);
                schedule(seq, POLL_MS);
                return;
            }
            var wasUpdate = updating;
            updating = false;
            setBusy(false);
            showWarnings(data.warnings);
            if (data.status !== 'completed') {
                statusEl.textContent = 'Không hoàn tất.';
                if (bar) bar.fail();
                showErrors(data.errors && data.errors.length ? data.errors : ['Xử lý thất bại.']);
                return;
            }
            var failed = data.update_errors && data.update_errors.length ? data.update_errors : null;
            if (failed) {
                statusEl.textContent = 'Không cập nhật được, giữ kết quả cũ.';
                if (bar) bar.fail();
                showErrors(failed);
                if (wasUpdate) return;  // giữ kết quả cũ và nội dung đang sửa
            } else {
                setProgress(overallPercent('done'), 'Hoàn tất.');
                if (bar) bar.done('');
            }
            renderResult(data);
            loadDevices(taskId, seq);
        }

        function poll(seq) {
            if (seq !== runSeq) return;
            fetch('/api/kew/task-status/' + encodeURIComponent(taskId)).then(function (r) {
                if (seq !== runSeq) return null;
                if (r.status === 404) {
                    if (restoring) {
                        store(null);
                        clearResults();
                        setBusy(false);
                    } else fail(GONE_MSG);
                    return null;
                }
                if (!r.ok) throw new Error('HTTP ' + r.status);
                return r.json().then(function (data) {
                    if (seq !== runSeq) return;
                    failures = 0;
                    handle(data, seq);
                });
            }).catch(function () { retry(seq); });
        }

        function send(body) {
            var url = '/api/kew/process';
            if (typeof PltProgress === 'undefined') return fetch(url, { method: 'POST', body: body });
            var seq = runSeq;
            return PltProgress.request(url, {
                method: 'POST',
                body: body,
                onProgress: function (info) {
                    if (seq === runSeq && info.phase === 'upload') {
                        setProgress(overallPercent('upload', info.fraction), 'Đang tải lên…');
                    }
                }
            });
        }

        function run() {
            if (busy || !file) return;
            if (dirty() && !discardArmed) {
                discardArmed = true;
                showErrors([DISCARD_MSG]);
                return;
            }
            var seq = ++runSeq;
            clearResults();
            resetProgress();
            setBusy(true);
            setProgress(0, 'Đang tải lên…');
            var body = new FormData();
            body.append('zip', file, file.name);
            body.append('project_name', nameInput.value);
            body.append('reports', checkboxes()
                .filter(function (c) { return c.checked; })
                .map(function (c) { return c.value; })
                .join(','));
            send(body).then(function (r) {
                return r.json().catch(function () { return {}; }).then(function (data) {
                    if (seq !== runSeq) return;
                    if (!r.ok || !data.task_id) {
                        fail(data.error || ('Máy chủ trả lỗi ' + r.status + '.'));
                        return;
                    }
                    taskId = data.task_id;
                    store(taskId);
                    failures = 0;
                    if (data.project_name) nameInput.value = data.project_name;
                    setProgress(overallPercent('upload', 1), 'Đang xử lý trên máy chủ…');
                    schedule(seq, POLL_MS);
                });
            }).catch(function () {
                if (seq === runSeq) fail('Không kết nối được máy chủ.');
            });
        }

        function update(devices, revision) {
            if (busy || !taskId) return;
            var seq = ++runSeq;
            var id = taskId;
            hideError();
            updating = true;
            resumeBtn.hidden = true;
            downloadStatus.textContent = '';
            setBusy(true);
            resetProgress();
            setProgress(0, 'Đang gửi bảng thiết bị…');

            function stop(messages) {
                updating = false;
                setBusy(false);
                statusEl.textContent = 'Không cập nhật được.';
                if (bar) bar.fail();
                if (messages.length) showErrors(messages);
            }

            fetch('/api/kew/rebuild/' + encodeURIComponent(id), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ revision: revision, devices: devices })
            }).then(function (r) {
                return r.json().catch(function () { return {}; }).then(function (data) {
                    if (seq !== runSeq) return;
                    if (r.ok) {
                        failures = 0;
                        schedule(seq, POLL_MS);
                        return;
                    }
                    if (r.status === 404) stop([EXPIRED_MSG]);
                    else if (data.errors && data.errors.length) {
                        stop([]);
                        var general = table.showErrors(data.errors);
                        $('kew1-devices-note').textContent = data.error || '';
                        if (general.length) showErrors(general);
                    } else stop([data.error || ('Máy chủ trả lỗi ' + r.status + '.')]);
                });
            }).catch(function () {
                if (seq === runSeq) stop(['Không kết nối được máy chủ, nội dung đang sửa vẫn còn.']);
            });
        }

        if (window.KewDevices && $('kew1-grid')) {
            table = window.KewDevices.create($('kew1-grid'), {
                onChange: function (info) {
                    discardArmed = false;
                    $('kew1-devices-note').textContent = info.message;
                    syncButtons();
                },
                onSubmit: update
            });
            $('btn-kew1-update').addEventListener('click', function () { table.submit(); });
            $('btn-kew1-undo').addEventListener('click', function () {
                hideError();
                table.reset();
            });
            if (window.addEventListener) {
                window.addEventListener('beforeunload', function (e) {
                    if (!dirty()) return;
                    e.preventDefault();
                    e.returnValue = '';
                });
            }
        }
        downloadBtn.addEventListener('click', function () { downloadFiles(picked(), downloadBtn); });
        if (typeof PltArchive !== 'undefined') {
            PltArchive.onChange(function () {
                names.forEach(function (n) { n.el.textContent = shownName(n.filename); });
            });
        }
        pickAll.addEventListener('change', function () {
            var on = pickAll.checked;
            picks.forEach(function (p) {
                p.box.checked = on;
                if (on) delete unpicked[p.key];
                else unpicked[p.key] = true;
            });
            syncPicks();
        });

        drop.addEventListener('click', function () { if (!busy) input.click(); });
        // Enter/Space và viền khi kéo thả do handler .dropzone chung trong tool_switcher lo
        ['dragenter', 'dragover'].forEach(function (type) {
            drop.addEventListener(type, function (e) {
                e.preventDefault();
                e.stopPropagation();
            });
        });
        drop.addEventListener('drop', function (e) {
            e.preventDefault();
            e.stopPropagation();
            var files = e.dataTransfer && e.dataTransfer.files;
            if (files && files.length) selectFile(files[0]);
        });
        input.addEventListener('change', function () {
            var picked = input.files && input.files[0];
            selectFile(picked);
            input.value = '';
        });
        nameInput.addEventListener('input', function () { nameTouched = nameInput.value !== ''; });
        runBtn.addEventListener('click', run);
        resumeBtn.addEventListener('click', function () {
            if (busy || !taskId) return;
            failures = 0;
            resumeBtn.hidden = true;
            hideError();
            setBusy(true);
            statusEl.textContent = 'Đang kiểm tra lại…';
            poll(runSeq);
        });

        var previous = stored();
        if (previous) {
            taskId = previous;
            restoring = true;
            resetProgress();
            setBusy(true);
            poll(runSeq);
        }
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
