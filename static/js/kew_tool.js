/* Xử lý KEW: nạp một ZIP, theo dõi tiến trình, tải kết quả. */
(function () {
    'use strict';

    var POLL_MS = 800;
    var RETRY_MS = 2000;
    var MAX_FAILURES = 10;
    var EXPIRED_MSG = 'Kết quả đã hết hạn (30 phút), hãy xử lý lại.';
    var GONE_MSG = 'Tiến trình không còn trên máy chủ, hãy nạp lại ZIP.';

    /* Tên dự án mặc định; phải khớp default_project_name trong modules/kew/pipeline.py */
    function defaultProjectName(fileName) {
        var parts = String(fileName || '').split(/[\\/]/);
        var name = parts[parts.length - 1].trim().replace(/\.zip$/i, '').trim();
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
        return /\.zip$/i.test(String(name || ''));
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
            $('kew1-files').querySelector('tbody').textContent = '';
            $('kew1-progress').textContent = '';
            statusEl.textContent = '';
            bar = null;
            percent = 0;
            taskId = null;
        }

        function selectFile(picked) {
            if (busy || !picked) return;
            clearResults();
            if (!isZipName(picked.name)) {
                file = null;
                $('kew1-file-label').textContent = 'Chưa chọn file';
                runBtn.disabled = true;
                showErrors(['Vui lòng chọn file .zip.']);
                return;
            }
            file = picked;
            $('kew1-file-label').textContent = picked.name + ' (' + formatSize(picked.size) + ')';
            if (!nameTouched) nameInput.value = defaultProjectName(picked.name).slice(0, 80);
            runBtn.disabled = false;
        }

        function fail(message) {
            setBusy(false);
            statusEl.textContent = 'Không hoàn tất.';
            if (bar) bar.fail();
            showErrors([message]);
        }

        function fileUrl(id, key) {
            return '/api/kew/task-file/' + encodeURIComponent(id) + '/' + encodeURIComponent(key);
        }

        function triggerDownload(id, key) {
            var a = document.createElement('a');
            a.href = fileUrl(id, key);
            a.setAttribute('download', '');
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
        }

        function download(id, key) {
            fetch('/api/kew/task-status/' + encodeURIComponent(id)).then(function (r) {
                if (r.status === 404) showErrors([EXPIRED_MSG]);
                else if (!r.ok) showErrors(['Máy chủ đang lỗi, hãy thử tải lại sau.']);
                else {
                    hideError();
                    triggerDownload(id, key);
                }
            }).catch(function () {
                showErrors(['Không kết nối được máy chủ, hãy thử tải lại.']);
            });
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

        function renderResult(data, id) {
            var info = data.input || {};
            $('kew1-kind').textContent = (info.label || '') +
                (info.devices ? ' · ' + info.devices + ' thiết bị' : '');
            var notice = $('kew1-notice');
            notice.textContent = info.notice || '';
            notice.hidden = !info.notice;
            var body = $('kew1-files').querySelector('tbody');
            body.textContent = '';
            (data.files || []).forEach(function (f) {
                var row = document.createElement('tr');
                var first = cell(row, '', 'kew1-name');
                var label = document.createElement('strong');
                label.textContent = f.label;
                var name = document.createElement('div');
                name.className = 'kew1-muted';
                name.textContent = f.filename;
                first.appendChild(label);
                first.appendChild(name);
                cell(row, statusText(f), f.status === 'failed' ? 'kew1-name kew1-failed' : 'kew1-name');
                var last = cell(row, '');
                if (f.status === 'ok') {
                    var btn = document.createElement('button');
                    btn.type = 'button';
                    btn.className = 'btn';
                    btn.textContent = 'Tải';
                    btn.setAttribute('aria-label', 'Tải ' + f.label);
                    btn.addEventListener('click', function () { download(id, f.key); });
                    last.appendChild(btn);
                }
                body.appendChild(row);
            });
            $('kew1-result').hidden = false;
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
            if (data.status === 'processing') {
                setProgress(overallPercent('server', data.progress), data.step);
                schedule(seq, POLL_MS);
                return;
            }
            setBusy(false);
            showWarnings(data.warnings);
            if (data.status === 'completed') {
                setProgress(overallPercent('done'), 'Hoàn tất.');
                if (bar) bar.done('');
                renderResult(data, taskId);
                triggerDownload(taskId, 'bundle');
            } else {
                statusEl.textContent = 'Không hoàn tất.';
                if (bar) bar.fail();
                showErrors(data.errors && data.errors.length ? data.errors : ['Xử lý thất bại.']);
            }
        }

        function poll(seq) {
            if (seq !== runSeq) return;
            fetch('/api/kew/task-status/' + encodeURIComponent(taskId)).then(function (r) {
                if (seq !== runSeq) return null;
                if (r.status === 404) {
                    fail(GONE_MSG);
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
                    failures = 0;
                    if (data.project_name) nameInput.value = data.project_name;
                    setProgress(overallPercent('upload', 1), 'Đang xử lý trên máy chủ…');
                    schedule(seq, POLL_MS);
                });
            }).catch(function () {
                if (seq === runSeq) fail('Không kết nối được máy chủ.');
            });
        }

        drop.addEventListener('click', function () { if (!busy) input.click(); });
        drop.addEventListener('keydown', function (e) {
            if (e.key !== 'Enter' && e.key !== ' ') return;
            e.preventDefault();
            if (!busy) input.click();
        });
        ['dragenter', 'dragover'].forEach(function (type) {
            drop.addEventListener(type, function (e) {
                e.preventDefault();
                e.stopPropagation();
                drop.classList.add('kew1-over');
            });
        });
        drop.addEventListener('dragleave', function () { drop.classList.remove('kew1-over'); });
        drop.addEventListener('drop', function (e) {
            e.preventDefault();
            e.stopPropagation();
            drop.classList.remove('kew1-over');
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
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
