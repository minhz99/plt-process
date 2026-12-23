/* PltArchive: lựa chọn loại file nén tải về (RAR hoặc ZIP), dùng chung mọi công cụ. */
(function (root) {
    'use strict';

    var KEY = 'plt_archive_format';
    var HEADER = 'X-PLT-Archive';
    var FALLBACK_HEADER = 'X-PLT-Archive-Fallback';
    var NOTES = {
        missing: 'Máy chủ chưa có WinRAR nên đã tải file ZIP thay cho RAR.',
        error: 'Không nén được RAR nên đã tải file ZIP thay thế.'
    };
    var TYPES = {
        'application/vnd.rar': 'rar',
        'application/x-rar-compressed': 'rar',
        'application/x-rar': 'rar',
        'application/zip': 'zip',
        'application/x-zip-compressed': 'zip'
    };
    var EXT_RE = /\.(zip|rar)$/i;
    var memory = 'rar';
    var blocked = false;   // trình duyệt không cho ghi: chỉ giữ lựa chọn trong biến
    var listeners = [];

    function normalize(v) {
        return v === 'zip' ? 'zip' : 'rar';
    }

    function get() {
        if (blocked) return memory;
        try {
            var saved = root.localStorage.getItem(KEY);
            return saved === null ? memory : normalize(saved);
        } catch (e) {
            return memory;
        }
    }

    function elements(selector) {
        var d = root.document;
        if (!d || !d.querySelectorAll) return [];
        return Array.prototype.slice.call(d.querySelectorAll(selector));
    }

    function showNote(text) {
        elements('[data-archive-note]').forEach(function (el) { el.textContent = text; });
    }

    function sync() {
        var value = get();
        elements('[data-archive-format]').forEach(function (el) { el.value = value; });
    }

    function changed() {
        sync();
        showNote('');
        var value = get();
        listeners.forEach(function (fn) { fn(value); });
    }

    function set(v) {
        memory = normalize(v);
        try {
            root.localStorage.setItem(KEY, memory);
            blocked = false;
        } catch (e) {
            blocked = true;
        }
        changed();
    }

    function headers() {
        var h = {};
        if (get() === 'rar') h[HEADER] = 'rar';
        return h;
    }

    function withExt(name, ext) {
        return String(name).replace(EXT_RE, '.' + ext);
    }

    function nameFor(name) {
        return EXT_RE.test(String(name)) ? withExt(name, get()) : name;
    }

    /* Tên lưu theo loại file máy chủ thật sự trả về */
    function received(res, name) {
        var type = String((res.headers && res.headers.get('Content-Type')) || '')
            .split(';')[0].trim().toLowerCase();
        if (!Object.prototype.hasOwnProperty.call(TYPES, type)) return name;
        var ext = TYPES[type];
        var reason = res.headers.get(FALLBACK_HEADER);
        showNote(Object.prototype.hasOwnProperty.call(NOTES, reason) ? NOTES[reason] : '');
        var match = EXT_RE.exec(String(name));
        if (!match) return name + '.' + ext;
        return match[1].toLowerCase() === ext ? name : withExt(name, ext);
    }

    function onChange(fn) {
        listeners.push(fn);
    }

    function init() {
        sync();
        elements('[data-archive-format]').forEach(function (el) {
            el.addEventListener('change', function () { set(el.value); });
        });
    }

    if (root.document && root.document.addEventListener) {
        root.document.addEventListener('DOMContentLoaded', init);
    }
    if (root.addEventListener) {
        root.addEventListener('storage', function (e) {
            if (e.key === KEY) changed();
        });
    }

    root.PltArchive = {
        get: get,
        set: set,
        headers: headers,
        nameFor: nameFor,
        received: received,
        onChange: onChange
    };
})(typeof window !== 'undefined' ? window : this);
