/* Bảng thiết bị KEW: sửa tên, loại, số liệu, đổi thứ tự, dán nhiều ô. */
(function () {
    'use strict';

    /* Thứ tự cột; quy tắc số phải khớp modules/kew/device_table.py */
    var COLUMNS = [
        { field: 'name', className: 'kew1-col-name', label: 'Tên thiết bị', kind: 'text' },
        { field: 'type', className: 'kew1-col-type', label: 'Loại', kind: 'select' },
        { field: 'pdm', className: 'kew1-col-pdm', label: 'Pđm', kind: 'number' },
        { field: 'nominal_voltage', className: 'kew1-col-nominal_voltage', label: 'U danh định', kind: 'number' },
        { field: 'p', className: 'kew1-col-p', label: 'P (kW)', kind: 'number' },
        { field: 'cos_phi', className: 'kew1-col-cos_phi', label: 'cosφ', kind: 'number' },
        { field: 'i_max', className: 'kew1-col-i_max', label: 'Imax (A)', kind: 'number' },
        { field: 'u_min', className: 'kew1-col-u_min', label: 'Umin (V)', kind: 'number' },
        { field: 'u_max', className: 'kew1-col-u_max', label: 'Umax (V)', kind: 'number' },
        { field: 'delta_u', className: 'kew1-col-delta_u', label: 'ΔU (%)', kind: 'number' },
        { field: 'delta_i', className: 'kew1-col-delta_i', label: 'ΔI (%)', kind: 'number' },
        { field: 'thd', className: 'kew1-col-thd', label: 'THD (%)', kind: 'number' },
        { field: 'tdd', className: 'kew1-col-tdd', label: 'TDD (%)', kind: 'number' },
        { field: 'current_char', className: 'kew1-col-current_char', label: 'Đặc tính dòng điện', kind: 'select' }
    ];
    var NON_NEGATIVE = ['pdm', 'i_max', 'u_min', 'u_max', 'delta_u', 'delta_i', 'thd', 'tdd'];

    function formatNumber(n) {
        return String(n).replace('.', ',');
    }

    function parseNumber(text, field) {
        var s = String(text === null || text === undefined ? '' : text).trim();
        if (!s) return { value: null };
        if (!/^[+-]?\d+([.,]\d+)?$/.test(s)) return { error: 'Không phải là số, ví dụ đúng: 12,5.' };
        var n = Number(s.replace(',', '.'));
        var m = /^[+-]?(\d+)[.,](\d{3})$/.exec(s);
        if ((field === 'pdm' || field === 'nominal_voltage') && m && Number(m[1]) !== 0) {
            var whole = Number(s.replace(/^[+-]+/, '').replace(/[.,]/g, ''));
            return { error: 'Không rõ là ' + whole + ' hay ' + formatNumber(whole / 1000) + ', hãy bỏ dấu ngăn nghìn.' };
        }
        if (!isFinite(n) || Math.abs(n) >= 1e9) return { error: 'Số quá lớn hoặc không hợp lệ.' };
        if (field === 'cos_phi' && !(n >= 0 && n <= 1)) return { error: 'cosφ phải từ 0 đến 1.' };
        if (field === 'nominal_voltage' && n <= 0) return { error: 'Phải lớn hơn 0.' };
        if (NON_NEGATIVE.indexOf(field) !== -1 && n < 0) return { error: 'Không được âm.' };
        return { value: n };
    }

    /* Văn bản bảng tính (tab, xuống dòng, ô trong ngoặc kép) → mảng hai chiều */
    function parseClipboard(text) {
        var s = String(text || '');
        var rows = [], row = [], cell = '', quoted = false, start = true;
        for (var i = 0; i < s.length; i++) {
            var c = s[i];
            if (quoted) {
                if (c !== '"') cell += c;
                else if (s[i + 1] === '"') { cell += '"'; i++; }
                else quoted = false;
                continue;
            }
            if (c === '"' && start) { quoted = true; start = false; continue; }
            if (c === '\t') { row.push(cell); cell = ''; start = true; continue; }
            if (c === '\r' || c === '\n') {
                if (c === '\r' && s[i + 1] === '\n') i++;
                row.push(cell); rows.push(row);
                row = []; cell = ''; start = true;
                continue;
            }
            cell += c;
            start = false;
        }
        if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
        while (rows.length && rows[rows.length - 1].every(function (v) { return v === ''; })) rows.pop();
        return rows;
    }

    function fold(s) {
        return String(s).normalize('NFC').trim().toLowerCase();
    }

    function el(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function create(host, opts) {
        var onChange = (opts && opts.onChange) || function () {};
        var onSubmit = (opts && opts.onSubmit) || function () {};
        var payload = null;
        var rows = [];      // theo thứ tự đang hiển thị
        var original = [];  // thứ tự lúc nạp
        var tbody = null;
        var busy = false;
        var errorSeq = 0;
        var drag = null;

        function options(column) {
            if (column.field === 'type') {
                return payload.type_groups.map(function (g) {
                    return { group: g.label, items: g.options };
                });
            }
            return [{
                group: null,
                items: payload.current_chars.map(function (v) { return { value: v, label: v }; })
            }];
        }

        function textOf(column, value) {
            if (value === null || value === undefined) return '';
            if (column.kind === 'number' && typeof value === 'number') return formatNumber(value);
            return String(value);
        }

        /* Giá trị sẽ gửi: ô không đổi giữ nguyên giá trị máy chủ đã trả */
        function read(row, column) {
            var cell = row.cells[column.field];
            var text = cell.control.value;
            var old = row.values[column.field];
            if (text === cell.initial) return { value: old, changed: false };
            if (column.kind === 'number') {
                var parsed = parseNumber(text, column.field);
                if (parsed.error) return { error: parsed.error, changed: true };
                return { value: parsed.value, changed: parsed.value !== old };
            }
            var value = text.trim().normalize('NFC');
            if (column.field === 'name' && !value) return { error: 'Chưa nhập tên thiết bị.', changed: true };
            value = value || null;
            return { value: value, changed: value !== (old === undefined ? null : old) };
        }

        function isDirty() {
            return rows.some(function (row, i) {
                return row !== original[i] || COLUMNS.some(function (c) { return read(row, c).changed; });
            });
        }

        function changed(message) {
            onChange({ dirty: isDirty(), message: message || '' });
        }

        function setError(row, field, message) {
            var cell = row.cells[field];
            if (cell.error) {
                cell.error.remove();
                cell.error = null;
                cell.control.removeAttribute('aria-invalid');
                cell.control.removeAttribute('aria-describedby');
            }
            if (!message) return;
            var note = el('div', 'kew1-cell-error text-err', message);
            note.id = 'kew1-cell-error-' + (++errorSeq);
            cell.td.appendChild(note);
            cell.error = note;
            cell.control.setAttribute('aria-invalid', 'true');
            cell.control.setAttribute('aria-describedby', note.id);
        }

        function nameOf(row) {
            return row.cells.name.control.value.trim() || row.values.name || '';
        }

        function relabel(row) {
            var name = nameOf(row);
            row.cells.name.control.title = name;
            COLUMNS.forEach(function (c) {
                row.cells[c.field].control.setAttribute('aria-label', c.label + ', ' + name);
            });
            row.handle.setAttribute('aria-label', 'Kéo để đổi vị trí ' + name);
            row.up.setAttribute('aria-label', 'Chuyển lên: ' + name);
            row.down.setAttribute('aria-label', 'Chuyển xuống: ' + name);
        }

        function renumber() {
            rows.forEach(function (row, i) {
                row.number.textContent = String(i + 1);
                row.up.disabled = busy || i === 0;
                row.down.disabled = busy || i === rows.length - 1;
            });
        }

        function place() {
            rows.forEach(function (row) { tbody.appendChild(row.tr); });
            renumber();
        }

        function positionMessage(row) {
            return '«' + nameOf(row) + '» đang ở vị trí ' + (rows.indexOf(row) + 1) + '/' + rows.length + '.';
        }

        function move(row, step, button) {
            var from = rows.indexOf(row);
            var to = from + step;
            if (busy || to < 0 || to >= rows.length) return;
            rows.splice(from, 1);
            rows.splice(to, 0, row);
            place();
            var target = button.disabled ? (button === row.up ? row.down : row.up) : button;
            target.focus();
            changed(positionMessage(row));
        }

        /* ── Kéo thả bằng Pointer Events ── */
        function dragMove(e) {
            if (!drag) return;
            var from = rows.indexOf(drag.row);
            var to = from;
            rows.forEach(function (row, i) {
                var box = row.tr.getBoundingClientRect();
                var middle = box.top + box.height / 2;
                if (i < from && e.clientY < middle) to = Math.min(to, i);
                if (i > from && e.clientY > middle) to = Math.max(to, i);
            });
            if (to === from) return;
            rows.splice(from, 1);
            rows.splice(to, 0, drag.row);
            place();
        }

        function dragEnd(cancel) {
            if (!drag) return;
            var state = drag;
            drag = null;
            document.removeEventListener('pointermove', dragMove);
            document.removeEventListener('pointerup', dragUp);
            document.removeEventListener('pointercancel', dragCancel);
            document.removeEventListener('keydown', dragKey);
            state.row.tr.classList.remove('kew1-dragging');
            if (cancel) {
                rows = state.order;
                place();
            }
            changed(positionMessage(state.row));
        }

        function dragUp() { dragEnd(false); }
        function dragCancel() { dragEnd(true); }
        function dragKey(e) {
            if (e.key === 'Escape') {
                e.preventDefault();
                dragEnd(true);
            }
        }

        function dragStart(row, e) {
            if (busy || drag || (e.button !== undefined && e.button !== 0)) return;
            e.preventDefault();
            drag = { row: row, order: rows.slice() };
            row.tr.classList.add('kew1-dragging');
            document.addEventListener('pointermove', dragMove);
            document.addEventListener('pointerup', dragUp);
            document.addEventListener('pointercancel', dragCancel);
            document.addEventListener('keydown', dragKey);
        }

        function button(className, text) {
            var b = el('button', className, text);
            b.type = 'button';
            return b;
        }

        function buildControl(column, value) {
            var control;
            if (column.kind === 'select') {
                control = el('select', 'input input--sm');
                var known = [''];
                var empty = el('option', '', '(để trống)');
                empty.value = '';
                control.appendChild(empty);
                options(column).forEach(function (group) {
                    var parent = control;
                    if (group.group) {
                        parent = el('optgroup');
                        parent.label = group.group;
                        control.appendChild(parent);
                    }
                    group.items.forEach(function (item) {
                        var option = el('option', '', item.label);
                        option.value = item.value;
                        parent.appendChild(option);
                        known.push(item.value);
                    });
                });
                var current = textOf(column, value);
                if (known.indexOf(current) === -1) {
                    var extra = el('option', '', current);
                    extra.value = current;
                    control.appendChild(extra);
                }
            } else {
                control = el('input', 'input input--sm');
                control.type = 'text';
                if (column.kind === 'number') control.setAttribute('inputmode', 'decimal');
                control.setAttribute('autocomplete', 'off');
            }
            control.value = textOf(column, value);
            return control;
        }

        function buildRow(device) {
            var row = { id: device.id, values: device, cells: {} };
            row.tr = el('tr');
            var pos = el('td', 'kew1-pos');
            var box = el('div', 'kew1-pos-box');
            row.handle = button('icon-btn kew1-handle', '⠿');
            row.handle.tabIndex = -1;
            row.number = el('span', 'kew1-number');
            var arrows = el('span', 'kew1-arrows');
            row.up = button('icon-btn kew1-up', '↑');
            row.down = button('icon-btn kew1-down', '↓');
            arrows.appendChild(row.up);
            arrows.appendChild(row.down);
            box.appendChild(row.handle);
            box.appendChild(row.number);
            box.appendChild(arrows);
            pos.appendChild(box);
            row.tr.appendChild(pos);
            COLUMNS.forEach(function (column) {
                var td = el('td', column.className);
                var control = buildControl(column, device[column.field]);
                control.dataset.field = column.field;
                td.appendChild(control);
                row.tr.appendChild(td);
                row.cells[column.field] = { td: td, control: control, initial: control.value, error: null };
                function edited() {
                    var result = read(row, column);
                    setError(row, column.field, result.error);
                    if (column.field === 'name') relabel(row);
                    changed('');
                }
                control.addEventListener('input', edited);
                control.addEventListener('change', edited);
                control.addEventListener('keydown', function (e) {
                    if (e.key === 'Enter' && column.kind !== 'select') {
                        e.preventDefault();
                        submit();
                    }
                });
                control.addEventListener('paste', function (e) { paste(row, column, e); });
            });
            row.up.addEventListener('click', function () { move(row, -1, row.up); });
            row.down.addEventListener('click', function () { move(row, 1, row.down); });
            row.handle.addEventListener('pointerdown', function (e) { dragStart(row, e); });
            relabel(row);
            return row;
        }

        function matchOption(control, text) {
            var wanted = fold(text);
            if (!wanted) return '';
            var list = control.querySelectorAll('option');
            var i;
            for (i = 0; i < list.length; i++) if (fold(list[i].value) === wanted) return list[i].value;
            for (i = 0; i < list.length; i++) if (fold(list[i].textContent) === wanted) return list[i].value;
            return null;
        }

        function paste(row, column, e) {
            var data = e.clipboardData;
            if (busy || !data) return;
            var grid = parseClipboard(data.getData('text/plain'));
            if (!grid.length || (grid.length === 1 && grid[0].length === 1)) return;
            e.preventDefault();
            var top = rows.indexOf(row);
            var left = COLUMNS.indexOf(column);
            var dropped = 0;
            var unknown = [];
            grid.forEach(function (values, i) {
                var target = rows[top + i];
                values.forEach(function (text, j) {
                    var col = COLUMNS[left + j];
                    if (!target || !col) { dropped++; return; }
                    var control = target.cells[col.field].control;
                    if (col.kind === 'select') {
                        var value = matchOption(control, text);
                        if (value === null) { unknown.push('«' + text + '» (' + col.label + ')'); return; }
                        control.value = value;
                    } else {
                        control.value = text.trim();
                    }
                    setError(target, col.field, read(target, col).error);
                    if (col.field === 'name') relabel(target);
                });
            });
            var notes = ['Đã dán vào bảng.'];
            if (dropped) notes.push('Bỏ ' + dropped + ' ô nằm ngoài bảng.');
            if (unknown.length) notes.push('Không có trong danh sách, giữ ô cũ: ' + unknown.join(', ') + '.');
            changed(notes.join(' '));
        }

        function render(order) {
            host.textContent = '';
            var table = el('table', 'table-plain kew1-devtable');
            var thead = el('thead');
            var head = el('tr');
            head.appendChild(el('th', 'kew1-pos', 'Vị trí'));
            COLUMNS.forEach(function (c) {
                var th = el('th', c.className, c.label);
                th.scope = 'col';
                head.appendChild(th);
            });
            thead.appendChild(head);
            table.appendChild(thead);
            tbody = el('tbody');
            table.appendChild(tbody);
            host.appendChild(table);
            original = order.map(buildRow);
            rows = original.slice();
            place();
        }

        function load(data) {
            payload = data;
            busy = false;
            render(data.devices || []);
            changed('');
        }

        function reset() {
            if (!payload || busy) return;
            render(payload.devices || []);
            changed('Đã hoàn tác các thay đổi.');
        }

        function clear() {
            dragEnd(true);
            payload = null;
            rows = [];
            original = [];
            host.textContent = '';
        }

        function setBusy(on) {
            if (on) dragEnd(true);
            busy = !!on;
            rows.forEach(function (row) {
                COLUMNS.forEach(function (c) { row.cells[c.field].control.disabled = busy; });
                row.handle.disabled = busy;
            });
            renumber();
        }

        /* Gắn lỗi của máy chủ vào ô; trả về các lỗi không thuộc ô nào */
        function showErrors(errors) {
            var general = [];
            var first = null;
            var byCell = {};
            rows.forEach(function (row) {
                COLUMNS.forEach(function (c) { setError(row, c.field, ''); });
            });
            (errors || []).forEach(function (error) {
                var row = rows.filter(function (r) { return r.id === error.id; })[0];
                if (!row || !row.cells[error.field]) {
                    general.push(error.message);
                    return;
                }
                var key = error.id + '/' + error.field;
                byCell[key] = byCell[key] ? byCell[key] + ' ' + error.message : error.message;
                setError(row, error.field, byCell[key]);
            });
            rows.some(function (row) {
                return COLUMNS.some(function (c) {
                    if (!row.cells[c.field].error) return false;
                    first = row.cells[c.field].control;
                    return true;
                });
            });
            if (first) first.focus();
            return general;
        }

        function submit() {
            if (busy || !payload || !isDirty()) return false;
            var errors = [];
            var devices = rows.map(function (row) {
                var device = { id: row.id };
                COLUMNS.forEach(function (c) {
                    var result = read(row, c);
                    if (result.error) errors.push({ id: row.id, field: c.field, message: result.error });
                    else device[c.field] = result.value === undefined ? null : result.value;
                });
                return device;
            });
            if (errors.length) {
                showErrors(errors);
                changed('Còn ' + errors.length + ' ô cần sửa.');
                return false;
            }
            onSubmit(devices, payload.revision);
            return true;
        }

        /* Thanh nút dính đáy không được che ô đang có tiêu điểm */
        host.addEventListener('focusin', function (e) {
            var bar = host.parentNode.querySelector('.kew1-savebar');
            if (!bar) return;
            var target = e.target;
            requestAnimationFrame(function () {
                if (target.getBoundingClientRect().bottom > bar.getBoundingClientRect().top) {
                    target.scrollIntoView({ block: 'center', inline: 'nearest' });
                }
            });
        });

        return {
            load: load,
            isDirty: isDirty,
            reset: reset,
            setBusy: setBusy,
            showErrors: showErrors,
            clear: clear,
            submit: submit
        };
    }

    window.KewDevices = { parseNumber: parseNumber, parseClipboard: parseClipboard, create: create };
})();
