/* Báo cáo KTNL: phần chung, dự án, bước 1 (tài liệu) và việc chạy nền.
   Mọi chữ lấy từ máy chủ chỉ chèn bằng textContent hoặc value. */
(function (root) {
    'use strict';

    var GOC = '/api/bao-cao-ktnl';
    var KHOA_DU_AN = 'plt_baocao_du_an';
    var ROLES = ['dlnl', 'gp', 'kew', 'kew_ket_qua'];
    var TEN_VIEC = {
        quet: 'Đọc danh sách file', doc: 'Đọc dữ liệu', nhap: 'Cập nhật nội dung',
        viet: 'AI viết nội dung', xuat: 'Tạo báo cáo'
    };

    var B = {
        ma: null, ten: '', the: 0, buoc: 1, danhMuc: null, ai: null, viec: null,
        _nghe: {}, _cho: []
    };
    root.PltBaoCao = B;

    B.$ = function (id) { return document.getElementById('bc-' + id); };

    /* Tạo phần tử; chữ luôn đi qua textContent. */
    B.el = function (tag, text, cls, con) {
        var el = document.createElement(tag);
        if (text !== undefined && text !== null && text !== '') el.textContent = String(text);
        if (cls) el.className = cls;
        if (con) con.forEach(function (c) { if (c) el.append(c); });
        return el;
    };

    B.nut = function (text, cls, onClick, icon) {
        var el = B.el('button', '', cls || 'btn-ghost btn-sm');
        el.type = 'button';
        if (icon) el.append(B.el('i', '', 'bi ' + icon), ' ');
        el.append(String(text));
        if (onClick) el.addEventListener('click', onClick);
        return el;
    };

    B.chon = function (cap, value, cls) {
        var el = B.el('select', '', cls || 'input');
        cap.forEach(function (c) {
            var o = B.el('option', c[1]);
            o.value = c[0];
            el.append(o);
        });
        el.value = value === null || value === undefined ? '' : String(value);
        return el;
    };

    B.o = function (nhan, control, note) {
        var label = B.el('label', nhan, 'field-label');
        if (!control.id) control.id = 'bc-o' + (++B._so);
        label.htmlFor = control.id;
        return B.el('div', '', 'field', [label, control, note]);
    };
    B._so = 0;

    B.panel = function (tieuDe, goiY) {
        var p = B.el('div', '', 'panel');
        if (tieuDe) p.append(B.el('h3', tieuDe, 'panel-title'));
        if (goiY) p.append(B.el('p', goiY, 'hint'));
        return p;
    };

    /* Thông báo ở đầu trang; loai: 'loi', 'nhac' hoặc 'xong'. */
    B.bao = function (text, loai, them) {
        var box = B.$('bao');
        box.replaceChildren();
        if (!text) return;
        var cls = loai === 'loi' ? 'alert-error text-err' : loai === 'nhac' ? 'alert-warn' : 'panel';
        var div = B.el('div', '', cls, [B.el('div', text)]);
        (them || []).forEach(function (x) { if (x) div.append(x); });
        box.append(div);
    };

    B.loi = function (err) {
        B.bao(err && err.code ? err.message : 'Không làm được: ' + (err && err.message || err), 'loi');
    };

    B.on = function (ten, fn) { (B._nghe[ten] = B._nghe[ten] || []).push(fn); };
    B.phat = function (ten, x) { (B._nghe[ten] || []).forEach(function (fn) { fn(x); }); };

    /* Gọi API; lỗi trả về có .code, .status, .data. */
    B.api = async function (path, opts) {
        opts = opts || {};
        var init = { method: opts.method || (opts.body !== undefined ? 'POST' : 'GET') };
        if (opts.body !== undefined) {
            init.headers = { 'Content-Type': 'application/json' };
            init.body = JSON.stringify(opts.body);
        }
        var res;
        try {
            res = await fetch(GOC + path, init);
        } catch (e) {
            var mat = new Error('Không nối được với phần mềm. Hãy kiểm tra cửa sổ chạy phần mềm còn mở không.');
            mat.code = 'mat_mang';
            throw mat;
        }
        var data = null;
        try { data = await res.json(); } catch (e) { data = null; }
        if (!res.ok || !data) {
            var err = new Error(data && data.error
                || (res.status === 413 ? 'File hoặc dữ liệu quá lớn.' : 'Máy chủ báo lỗi ' + res.status + '.'));
            err.code = data && data.code || 'loi';
            err.status = res.status;
            err.data = data;
            throw err;
        }
        return data;
    };

    B.duong = function (duoi) { return '/du-an/' + B.ma + (duoi || ''); };
    /* Đường dẫn đầy đủ (cho ảnh, tải về). */
    B.url = function (duoi) { return GOC + B.duong(duoi); };

    /* Gọi API của dự án đang mở; trả null nếu người dùng đã đổi dự án. */
    B.goi = async function (duoi, opts) {
        var the = B.the;
        try {
            var data = await B.api(B.duong(duoi), opts);
            return the === B.the ? data : null;
        } catch (err) {
            if (the !== B.the) return null;
            throw err;
        }
    };

    /* Các phần có tự lưu đăng ký: {gui: async -> bool, con: () -> bool}. */
    B.dangKyLuu = function (x) { B._cho.push(x); };
    B.chuaLuu = function () { return B._cho.some(function (x) { return x.con(); }); };
    B.guiNot = async function () {
        var ok = true;
        for (var i = 0; i < B._cho.length; i++) ok = (await B._cho[i].gui()) && ok;
        return ok;
    };

    B.sangBuoc = function (so) {
        switchToolSubtab(document.getElementById('bc-tab-' + so));
    };

    B.nutTiep = function (so, chu) {
        return B.el('div', '', 'actions', [B.nut(chu, 'btn-primary', function () {
            B.sangBuoc(so);
            root.scrollTo(0, 0);
            B.$('tab-' + so).scrollIntoView({ block: 'start' });
        }, 'bi-arrow-right')]);
    };

    /* Nhảy tới ô của một mục còn thiếu hoặc cần xem. */
    B.toi = function (dich) {
        if (!dich) return;
        B._dich = dich;
        if (B.buoc === dich.buoc) B.phat('hien-buoc', dich.buoc);
        else B.sangBuoc(dich.buoc);
    };

    B.layDich = function (so) {
        var d = B._dich;
        if (!d || d.buoc !== so) return null;
        B._dich = null;
        return d;
    };

    B.denO = function (el) {
        if (!el) return;
        for (var p = el.parentElement; p; p = p.parentElement) {
            if (p.tagName === 'DETAILS') p.open = true;
        }
        el.scrollIntoView({ block: 'center' });
        el.focus({ preventScroll: true });
    };

    /* ── lưu file tải về ── */
    B.taiVe = async function (duoi, tenMacDinh, headers) {
        var res = await fetch(B.url(duoi), { headers: headers || {} });
        if (!res.ok) {
            var d = null;
            try { d = await res.json(); } catch (e) { d = null; }
            throw new Error(d && d.error || 'Không tải được (lỗi ' + res.status + ').');
        }
        var blob = await res.blob();
        var name = PltProgress.parseFilename(res.headers.get('Content-Disposition'), tenMacDinh);
        name = PltArchive.received(res, name);
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = name;
        document.body.appendChild(a);
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
        return name;
    };

    /* ══════════ Dự án ══════════ */
    function nho(ma) {
        try {
            if (ma) localStorage.setItem(KHOA_DU_AN, ma);
            else localStorage.removeItem(KHOA_DU_AN);
        } catch (e) { /* trình duyệt không cho lưu */ }
    }
    function daNho() {
        try { return localStorage.getItem(KHOA_DU_AN); } catch (e) { return null; }
    }

    async function napDanhSachDuAn() {
        var data = await B.api('/du-an');
        var cap = [['', data.du_an.length ? 'Chọn dự án' : 'Chưa có dự án']];
        data.du_an.forEach(function (d) {
            cap.push([d.ma, (d.ten || d.ma) + (d.loi ? ' (lỗi, không mở được)' : '')]);
        });
        var sel = B.$('du-an');
        sel.replaceChildren.apply(sel, B.chon(cap, '').childNodes);
        sel.value = B.ma || '';
        return data.du_an;
    }

    function hienDuAn() {
        var co = !!B.ma;
        B.$('du-lieu').hidden = !co;
        B.$('quan-ly').hidden = !co;
        B.$('tao').hidden = co;
        B.$('tao-thoi').hidden = true;
        document.querySelectorAll('#workspace-bao-cao-ktnl [data-bc-chua-co]').forEach(function (p) {
            p.hidden = co;
        });
        B.$('du-an').value = B.ma || '';
        B.$('ten-moi').value = B.ten;
    }

    async function moDuAn(ma) {
        if (B.ma && !(await B.guiNot())
            && !confirm('Còn phần sửa chưa lưu được. Vẫn chuyển sang dự án khác và bỏ phần đó?')) {
            B.$('du-an').value = B.ma;
            return;
        }
        var the = ++B.the;
        B.ma = null;
        B.ten = '';
        dungHoi();
        hienViec(null);
        B.bao('');
        taiLen = [];
        veTaiLen();
        choQuet = false;
        B.phat('doi-du-an');
        if (ma) {
            var d;
            try {
                d = await B.api('/du-an/' + ma);
            } catch (err) {
                if (the !== B.the) return;
                if (err.status === 404) nho(null);
                hienDuAn();
                B.loi(err);
                return;
            }
            if (the !== B.the) return;
            B.ma = ma;
            B.ten = d.ten;
            nho(ma);
            B.viec = d.viec;
        }
        hienDuAn();
        if (!B.ma) return;
        if (B.viec && B.viec.trang_thai === 'dang_chay') {
            hienViec(B.viec);
            hoiViec();
        } else if (B.viec && B.viec.trang_thai === 'gian_doan') {
            B.bao('Lần trước phần mềm bị tắt khi đang "' + TEN_VIEC[B.viec.loai]
                + '". Dữ liệu vẫn còn, hãy bấm chạy lại.', 'nhac');
        }
        napBuoc1();
        B.phat('hien-buoc', B.buoc);
    }

    async function taoDuAn() {
        var ten = B.$('tao-ten').value.trim();
        if (!ten) {
            B.bao('Hãy nhập tên dự án.', 'loi');
            B.$('tao-ten').focus();
            return;
        }
        var nut = B.$('tao-nut');
        nut.disabled = true;
        try {
            var d = await B.api('/du-an', { body: { ten: ten, nganh: B.$('tao-nganh').value } });
            B.$('tao-ten').value = '';
            await moDuAn(d.ma);
            await napDanhSachDuAn();
            B.bao('Đã tạo dự án. Tiếp theo: bỏ tài liệu và ảnh vào ô bên dưới.', 'xong');
        } catch (err) {
            B.loi(err);
        } finally {
            nut.disabled = false;
        }
    }

    async function doiTen() {
        try {
            var d = await B.goi('/ten', { body: { ten: B.$('ten-moi').value } });
            if (!d) return;
            B.ten = d.ten;
            await napDanhSachDuAn();
            B.bao('Đã đổi tên dự án.', 'xong');
        } catch (err) { B.loi(err); }
    }

    async function xoaDuAn() {
        if (!confirm('Xoá dự án "' + B.ten + '"?\nDự án được chuyển vào thư mục "da-xoa", không mất hẳn.')) return;
        try {
            if (!(await B.goi('/xoa', { body: { xac_nhan: true } }))) return;
            nho(null);
            B.ma = null;
            await moDuAn(null);
            await napDanhSachDuAn();
            B.bao('Đã xoá dự án.', 'xong');
        } catch (err) { B.loi(err); }
    }

    async function taiGoi() {
        try {
            B.bao('Đang đóng gói dự án, chờ một chút…', 'xong');
            await B.guiNot();
            var ten = await B.taiVe('/tai/goi', 'du-an.zip', PltArchive.headers());
            B.bao('Đã tải: ' + ten + '. Xem trong thư mục Tải về (Downloads).', 'xong');
        } catch (err) { B.loi(err); }
    }

    /* ══════════ Tải tài liệu lên ══════════ */
    var taiLen = [];        // {file, duong, thuMuc, trang, loi, the}
    var dangTai = false;
    var choQuet = false;    // có file mới, cần đọc lại danh sách khi máy rảnh
    var BO_QUA = /^(\.|~\$)|^(thumbs\.db|desktop\.ini)$/i;

    function them(ds) {
        ds.forEach(function (x) {
            if (x.duong.split('/').some(function (p) { return BO_QUA.test(p); })) return;
            x.trang = 'cho';
            x.the = B.the;
            taiLen.push(x);
        });
        veTaiLen();
        chayTai();
    }

    /* Còn file đang chờ hoặc tải lỗi thì chưa đọc, để gói đo KEW không thiếu file. */
    function conTai() {
        return taiLen.some(function (i) { return i.the === B.the && i.trang !== 'xong'; });
    }

    function veTaiLen() {
        var box = B.$('tai-len');
        box.replaceChildren();
        var xong = 0, loi = 0;
        taiLen.forEach(function (x) {
            if (x.trang === 'xong') { xong++; return; }
            if (x.trang === 'loi') loi++;
            else if (box.childElementCount > 7) return;
            var chu = x.trang === 'loi' ? x.loi : x.trang === 'dang' ? 'Đang tải ' + (x.phan || 0) + '%' : 'Đang chờ';
            var row = B.el('div', '', 'file-row', [B.el('span', x.duong, 'file-name'),
                B.el('span', chu, x.trang === 'loi' ? 'text-err' : 'file-meta')]);
            if (x.trang === 'loi') {
                row.append(B.nut('Thử lại', null, function () { x.trang = 'cho'; veTaiLen(); chayTai(); }));
            }
            box.append(row);
        });
        B.$('tai-tong').textContent = taiLen.length
            ? 'Đã tải ' + xong + '/' + taiLen.length + ' file' + (loi ? ', ' + loi + ' file lỗi' : '') : '';
        if (loi) {
            box.prepend(B.el('div', 'Còn ' + loi + ' file tải lỗi, bấm Thử lại. Máy chưa đọc danh sách file '
                + 'cho tới khi tải đủ.', 'alert-warn'), B.el('div', '', 'actions', [
                B.nut('Thử lại tất cả', 'btn-primary btn-sm', function () {
                    taiLen.forEach(function (x) { if (x.trang === 'loi') x.trang = 'cho'; });
                    veTaiLen();
                    chayTai();
                }, 'bi-arrow-repeat'),
                B.nut('Bỏ qua file lỗi', null, function () {
                    taiLen = taiLen.filter(function (x) { return x.trang !== 'loi'; });
                    veTaiLen();
                    chayTai();
                })]));
        }
    }

    function khoaFile() {
        return B.viec && B.viec.trang_thai === 'dang_chay' && (B.viec.loai === 'quet' || B.viec.loai === 'doc');
    }

    async function chayTai() {
        if (dangTai) return;
        dangTai = true;
        try {
            var x;
            while (!khoaFile() && (x = taiLen.find(function (i) { return i.trang === 'cho' && i.the === B.the; }))) {
                await taiMot(x);
            }
        } finally {
            dangTai = false;
        }
        if (choQuet && !conTai()) {
            if (B.viec && B.viec.trang_thai === 'dang_chay') return;
            choQuet = false;
            B.chayViec('quet');
        }
    }

    async function taiMot(x) {
        x.trang = 'dang';
        x.phan = 0;
        veTaiLen();
        var url = B.url('/tep') + '?duong=' + encodeURIComponent(x.duong) + '&thu_muc=' + (x.thuMuc ? 1 : 0);
        try {
            var res = await PltProgress.request(url, {
                method: 'PUT', body: x.file, headers: { 'Content-Type': 'application/octet-stream' },
                onProgress: function (p) {
                    if (p.phase !== 'upload') return;
                    var v = Math.round(p.fraction * 100);
                    if (v - x.phan >= 10) { x.phan = v; veTaiLen(); }
                }
            });
            if (res.ok) {
                x.trang = 'xong';
                x.file = null;
                choQuet = true;
            } else {
                var d = null;
                try { d = await res.json(); } catch (e) { d = null; }
                x.trang = 'loi';
                x.loi = d && d.error || (res.status === 413 ? 'File quá lớn.' : 'Lỗi ' + res.status);
            }
        } catch (e) {
            x.trang = 'loi';
            x.loi = 'Không tải được, hãy thử lại.';
        }
        if (x.the === B.the) veTaiLen();
    }

    function docFile(entry) {
        return new Promise(function (ok, no) { entry.file(ok, no); });
    }

    /* readEntries chỉ trả từng đợt (khoảng 100 mục): đọc đến khi rỗng. */
    async function docThuMuc(entry, out) {
        if (entry.isFile) {
            out.push({ file: await docFile(entry), duong: entry.fullPath.replace(/^\//, ''), thuMuc: true });
            return;
        }
        var reader = entry.createReader();
        for (;;) {
            var con = await new Promise(function (ok, no) { reader.readEntries(ok, no); });
            if (!con.length) break;
            for (var i = 0; i < con.length; i++) await docThuMuc(con[i], out);
        }
    }

    async function tha(e) {
        e.preventDefault();
        var the = B.the;
        /* phải lấy hết entry trước lần await đầu tiên */
        var items = Array.from(e.dataTransfer.items || []).map(function (i) {
            return { entry: i.webkitGetAsEntry && i.webkitGetAsEntry(), file: i.getAsFile && i.getAsFile() };
        });
        var files = Array.from(e.dataTransfer.files || []);
        var out = [];
        try {
            for (var i = 0; i < items.length; i++) {
                var it = items[i];
                if (it.entry && it.entry.isDirectory) await docThuMuc(it.entry, out);
                else if (it.file) out.push({ file: it.file, duong: it.file.name, thuMuc: false });
            }
            if (!items.length) files.forEach(function (f) { out.push({ file: f, duong: f.name, thuMuc: false }); });
        } catch (err) {
            B.bao('Không đọc được thư mục. Hãy dùng nút "Chọn thư mục".', 'loi');
        }
        if (the === B.the) them(out);
    }

    function chonXong(input, thuMuc) {
        them(Array.from(input.files).map(function (f) {
            return { file: f, duong: thuMuc ? f.webkitRelativePath || f.name : f.name, thuMuc: thuMuc };
        }));
        input.value = '';
    }

    /* ══════════ File đang dùng, danh sách file ══════════ */
    var tep = null;

    async function napBuoc1() {
        if (!B.ma) return;
        napAi();
        try {
            var d = await B.goi('/tep');
            if (!d) return;
            tep = d;
            veVaiTro();
            veFile();
            if (d.can_quet && !dangTai && !conTai() && !B._dangMo && !(B.viec && B.viec.trang_thai === 'dang_chay') && !B._daTuQuet[B.ma]) {
                B._daTuQuet[B.ma] = true;
                B.chayViec('quet');
            }
        } catch (err) { B.loi(err); }
    }
    B._daTuQuet = {};

    async function datVaiTro(khoa, duong) {
        try {
            await B.goi('/tep/vai-tro', { body: { khoa: khoa, duong_dan: duong || null,
                cu: tep.vai_tro[khoa].dang_dung } });
            B.bao('');
        } catch (err) { B.loi(err); }
        napBuoc1();
    }

    function tenNgan(duong) {
        if (duong === 'ra/giai-phap.xlsx') return 'File vừa tính ở bước 3';
        if (duong === 'nguon') return 'Thư mục tài liệu đã nạp';
        return String(duong).replace(/^(nguon|anh)\//, '');
    }

    function veVaiTro() {
        var box = B.$('vai-tro');
        box.replaceChildren();
        ROLES.forEach(function (k) {
            var v = tep.vai_tro[k];
            var ds = v.ung_vien.slice();
            tep.tep.forEach(function (f) {
                if ((k === 'dlnl' || k === 'gp') && f.vai_tro_duoc.indexOf(k) >= 0
                    && !f.trong_nen && ds.indexOf(f.duong_dan) < 0) ds.push(f.duong_dan);
            });
            if (v.dang_dung && ds.indexOf(v.dang_dung) < 0) ds.push(v.dang_dung);
            var sel = B.chon([['', ds.length ? 'Chưa chọn' : 'Chưa có file loại này']].concat(
                ds.map(function (d) { return [d, tenNgan(d)]; })), v.dang_dung || '');
            sel.disabled = !ds.length;
            sel.addEventListener('change', function () { datVaiTro(k, sel.value); });
            var note = null;
            if (!v.con) note = B.el('div', 'File đang dùng đã mất, hãy chọn lại.', 'alert-warn');
            else if (!v.dang_dung && v.ung_vien.length > 1) note = B.el('div', 'Có nhiều file, hãy chọn file.', 'alert-warn');
            box.append(B.o(v.ten, sel, note));
        });
    }

    async function xoaFile(f) {
        if (!confirm('Xoá file "' + tenNgan(f.duong_dan) + '" khỏi dự án?\nFile gốc trên máy của bạn không bị ảnh hưởng.')) return;
        try {
            await B.goi('/tep/xoa', { body: { duong_dan: f.duong_dan } });
        } catch (err) { B.loi(err); return; }
        await B.chayViec('quet');
        napBuoc1();
    }

    var ANH = /\.(jpe?g|png|webp|heic|heif|bmp)$/i;
    var moAnh = false;

    function bangFile(ds) {
        var body = B.el('tbody');
        ds.forEach(function (f) {
            var dung = B.el('td');
            if (f.vai_tro_duoc.length && !f.trong_nen) {
                var sel = B.chon([['', 'Không dùng làm file chính']].concat(f.vai_tro_duoc.map(function (k) {
                    return [k, tep.vai_tro[k].ten];
                })), f.vai_tro[0] || '', 'input input--sm');
                sel.setAttribute('aria-label', 'Dùng làm: ' + f.ten);
                sel.addEventListener('change', function () {
                    if (sel.value) datVaiTro(sel.value, f.duong_dan);
                    else if (f.vai_tro[0]) datVaiTro(f.vai_tro[0], null);
                });
                dung.append(sel);
            }
            var ten = B.el('td', tenNgan(f.duong_dan));
            f.canh_bao.forEach(function (c) { ten.append(B.el('div', c, 'text-warn')); });
            var xoa = B.el('td');
            if (f.trong_nen) {
                xoa.append(B.el('span', 'trong ' + f.trong_nen, 'file-meta'));
            } else {
                var n = B.nut('', 'icon-btn', function () { xoaFile(f); }, 'bi-trash');
                n.title = 'Xoá';
                n.setAttribute('aria-label', 'Xoá ' + f.ten);
                xoa.append(n);
            }
            body.append(B.el('tr', '', '', [ten, B.el('td', f.da_quet ? f.loai_ten || 'Chưa nhận ra' : 'Chưa đọc'),
                B.el('td', PltProgress.formatBytes(f.co), 'nowrap'), dung, xoa]));
        });
        var head = B.el('tr', '', '', ['Tên file', 'Loại', 'Dung lượng', 'Dùng làm', ''].map(function (t) {
            return B.el('th', t);
        }));
        return B.el('div', '', 'table-scroll', [B.el('table', '', 'table-plain',
            [B.el('thead', '', '', [head]), body])]);
    }

    function veFile() {
        var box = B.$('file');
        box.replaceChildren();
        B.$('dem-file').textContent = tep.tep.length + ' file' + (tep.can_quet ? ', chưa đọc hết' : '');
        tep.canh_bao.forEach(function (c) { box.append(B.el('div', c, 'alert-warn')); });
        if (!tep.tep.length) {
            box.append(B.el('p', 'Chưa có file nào.', 'hint'));
            return;
        }
        var laAnh = function (f) { return f.loai === 'anh' || (!f.loai && ANH.test(f.duong_dan)); };
        var anh = tep.tep.filter(laAnh);
        var khac = tep.tep.filter(function (f) { return !laAnh(f); });
        if (khac.length) box.append(bangFile(khac));
        if (anh.length) {
            var gop = B.el('details', '', 'more', [B.el('summary', anh.length + ' ảnh'), bangFile(anh)]);
            gop.open = moAnh;
            gop.addEventListener('toggle', function () { moAnh = gop.open; });
            box.append(gop);
        }

        if (tep.bo_qua.length) {
            box.append(B.el('details', '', 'more', [B.el('summary', tep.bo_qua.length + ' file không đọc được'),
                B.el('ul', '', '', tep.bo_qua.map(function (b) {
                    return B.el('li', tenNgan(b.duong_dan) + ': ' + b.ly_do);
                }))]));
        }
    }

    /* ══════════ Đọc dữ liệu (AI) ══════════ */
    async function napAi() {
        try {
            B.ai = await B.api('/ai');
        } catch (err) { return; }
        veAi();
        B.phat('doi-ai');
    }

    function veAi() {
        var box = B.$('ai');
        box.replaceChildren();
        var caiDat = B.nut('Cài đặt AI', null, function () { ktnlAiOpen(); }, 'bi-gear');
        var khong = B.nut('Đọc không dùng AI', B.ai.co_khoa ? 'btn-ghost btn-sm' : 'btn-primary',
            function () { if (chiuThieu()) B.chayViec('doc', { ai: false }); });
        if (B.ai.co_khoa) {
            box.append(B.el('div', 'Nội dung tài liệu và ảnh của dự án sẽ được gửi tới ' + B.ai.may_chu + '.', 'alert-warn'),
                B.el('div', '', 'actions', [B.nut('Đọc dữ liệu bằng AI', 'btn-primary', docAi, 'bi-stars'), khong, caiDat]));
        } else {
            box.append(B.el('div', 'Chưa cài khoá AI. Bấm "Cài đặt AI" để máy đọc được tài liệu Word, PDF và ảnh. '
                + 'Không cài vẫn làm được, nhưng bạn phải tự điền hồ sơ nhiều hơn.', 'alert-warn'),
                B.el('div', '', 'actions', [khong, caiDat]));
        }
    }

    /* Đọc lại nơi nhận dữ liệu ngay trước khi gửi; đổi thì người dùng phải bấm lại. */
    B.kiemAi = async function () {
        var cu = B.ai && B.ai.may_chu;
        await napAi();
        if (!B.ai || !B.ai.co_khoa) {
            B.bao('Chưa cài khoá AI. Vào bước 1, bấm "Cài đặt AI".', 'loi');
            return null;
        }
        if (B.ai.may_chu !== cu) {
            B.bao('Dịch vụ AI đã đổi, giờ dữ liệu sẽ gửi tới ' + B.ai.may_chu + '. Nếu đồng ý thì bấm lại.', 'nhac');
            return null;
        }
        return B.ai.may_chu;
    };

    /* Còn file tải lỗi thì hỏi trước khi đọc thiếu. */
    function chiuThieu() {
        var loi = taiLen.filter(function (x) { return x.the === B.the && x.trang === 'loi'; }).length;
        return !loi || confirm('Còn ' + loi + ' file tải lỗi, chưa có trong dự án.\nVẫn đọc dữ liệu khi thiếu các file này?');
    }

    async function docAi() {
        if (!chiuThieu()) return;
        var may = await B.kiemAi();
        if (may) B.chayViec('doc', { ai: true, may_chu: may });
    }

    /* ══════════ Việc chạy nền ══════════ */
    var thanh = null, hen = null, cho = 1500;

    function dungHoi() {
        clearTimeout(hen);
        hen = null;
        B.viec = null;
    }

    function hienViec(v) {
        var box = B.$('viec');
        if (!v || v.trang_thai !== 'dang_chay') {
            box.style.display = 'none';
            return;
        }
        box.style.display = '';
        if (!thanh) thanh = PltProgress.create(B.$('viec-thanh'));
        thanh.set(v.phan_tram, v.dang_dung ? 'Đang dừng, chờ xong bước hiện tại…' : v.buoc);
        B.$('viec-chu').textContent = 'Đang chạy: ' + TEN_VIEC[v.loai] + '. Bạn vẫn xem và sửa được trong lúc chờ.';
        B.$('viec-dung').disabled = v.dang_dung;
    }

    B.dangChay = function () { return !!B.viec && B.viec.trang_thai === 'dang_chay'; };

    B.chayViec = async function (loai, them_) {
        if (!B.ma) return false;
        var the = B.the;
        if (B._dangMo) return false;    // đang gửi yêu cầu chạy, không gửi lần hai
        if (B.dangChay()) {
            B.bao('Máy đang chạy việc khác. Chờ xong hoặc bấm Dừng rồi làm lại.', 'nhac');
            return false;
        }
        B._dangMo = true;
        try {
            return await guiViec(loai, them_, the);
        } finally {
            B._dangMo = false;
        }
    };

    async function guiViec(loai, them_, the) {
        if (!(await B.guiNot())) {
            B.bao('Còn ô chưa lưu được (xem chữ đỏ hoặc vàng dưới ô). Sửa xong rồi bấm lại.', 'nhac');
            return false;
        }
        if (the !== B.the) return false;
        try {
            var v = await B.goi('/viec', { body: Object.assign({ loai: loai }, them_ || {}) });
            if (!v) return false;
            B.bao('');
            B.viec = v;
            hienViec(v);
            B.$('viec').scrollIntoView({ block: 'nearest' });
            hoiViec();
            B.phat('viec');
            return true;
        } catch (err) {
            if (err.code === 'may_chu_doi') napAi();
            if (err.data && err.data.viec) {
                B.viec = err.data.viec;
                hienViec(B.viec);
                hoiViec();
            }
            B.loi(err);
            return false;
        }
    }

    function hoiViec() {
        clearTimeout(hen);
        var the = B.the;
        hen = setTimeout(async function () {
            var d;
            try {
                d = await B.goi('/viec');
            } catch (err) {
                if (the !== B.the) return;
                cho = Math.min(10000, cho * 2);
                B.$('viec-chu').textContent = 'Mất kết nối với phần mềm, đang thử lại…';
                hoiViec();
                return;
            }
            if (!d) return;
            cho = 1500;
            B.viec = d.viec;
            hienViec(B.viec);
            if (B.dangChay()) hoiViec();
            else if (B.viec) ketThuc(B.viec);
        }, cho);
    }

    function ketThuc(v) {
        var kq = v.ket_qua || {};
        var them_ = [];
        (kq.tom_tat || []).forEach(function (t) { them_.push(B.el('div', t, 'note')); });
        var nhac = (kq.canh_bao || []).concat(kq.loi_goi || []);
        if (nhac.length) {
            them_.push(B.el('details', '', 'more', [B.el('summary', nhac.length + ' điều cần lưu ý (bấm để xem)'),
                B.el('ul', '', '', nhac.map(function (t) { return B.el('li', t); }))]));
        }
        if (v.trang_thai === 'loi') {
            B.bao('"' + TEN_VIEC[v.loai] + '" bị lỗi: ' + v.loi, 'loi', them_);
        } else if (v.trang_thai === 'da_dung') {
            B.bao('Đã dừng. Phần làm xong vẫn được giữ.', 'nhac', them_);
        } else if (v.trang_thai !== 'xong') {
            B.bao('"' + TEN_VIEC[v.loai] + '" bị gián đoạn (phần mềm bị tắt giữa chừng), chưa xong. '
                + 'Phần làm được vẫn còn, hãy bấm chạy lại.', 'nhac', them_);
        } else {
            var tiep = {
                quet: 'Đã đọc danh sách file. Tiếp theo: xem mục "File đang dùng", rồi bấm nút đọc ở mục "Đọc dữ liệu" ngay bên dưới.',
                doc: 'Đã đọc xong dữ liệu. Tiếp theo: sang bước 2 để kiểm tra và điền phần còn thiếu.',
                nhap: 'Đã cập nhật nội dung.',
                viet: 'AI đã viết xong. Hãy đọc lại từng mục trước khi tạo báo cáo.',
                xuat: 'Đã tạo báo cáo. Bấm "Tải Word" ở phần Tạo báo cáo (cuối bước 4).'
            }[v.loai];
            if (v.loai === 'doc') them_.push(B.nutTiep(2, 'Sang bước 2: Hồ sơ'));
            if (v.loai !== 'nhap') B.bao(tiep, 'xong', them_);
        }
        B.phat('xong-viec', v);
        if (B.buoc === 1) napBuoc1();
        chayTai();
    }

    async function dungViec() {
        try {
            var v = await B.goi('/viec/dung', { body: {} });
            if (v) { B.viec = v; hienViec(v); }
        } catch (err) { if (err.code !== 'khong_chay') B.loi(err); }
    }

    /* ══════════ Khởi động ══════════ */
    var daMo = false;

    async function khoiDong() {
        if (daMo || document.documentElement.dataset.tool !== 'bao-cao-ktnl') return;
        daMo = true;
        try {
            B.danhMuc = await B.api('/danh-muc');
            var sel = B.$('tao-nganh');
            sel.replaceChildren.apply(sel, B.chon(B.danhMuc.nganh.map(function (n) {
                return [n.ma, n.ten];
            }), '').childNodes);
            sel.selectedIndex = 0;
            var ds = await napDanhSachDuAn();
            var cu = daNho();
            await moDuAn(ds.some(function (d) { return d.ma === cu; }) ? cu : null);
        } catch (err) {
            daMo = false;
            B.loi(err);
        }
    }

    function gan() {
        if (!document.getElementById('workspace-bao-cao-ktnl')) return;
        B.$('du-an').addEventListener('change', function () { moDuAn(B.$('du-an').value || null); });
        B.$('du-an-moi').addEventListener('click', function () {
            B.sangBuoc(1);
            B.$('tao').hidden = false;
            B.$('tao-thoi').hidden = !B.ma;
            B.$('tao-ten').focus();
        });
        B.$('tao-thoi').addEventListener('click', function () { B.$('tao').hidden = true; });
        B.$('tao-nut').addEventListener('click', taoDuAn);
        B.$('tao-ten').addEventListener('keydown', function (e) { if (e.key === 'Enter') taoDuAn(); });
        B.$('doi-ten').addEventListener('click', doiTen);
        B.$('xoa-du-an').addEventListener('click', xoaDuAn);
        B.$('tai-goi').addEventListener('click', taiGoi);
        B.$('viec-dung').addEventListener('click', dungViec);

        var vung = B.$('vung');
        vung.addEventListener('click', function () { B.$('chon-file').click(); });
        vung.addEventListener('dragover', function (e) { e.preventDefault(); });
        vung.addEventListener('drop', tha);
        B.$('nut-file').addEventListener('click', function () { B.$('chon-file').click(); });
        B.$('nut-thu-muc').addEventListener('click', function () { B.$('chon-thu-muc').click(); });
        B.$('chon-file').addEventListener('change', function () { chonXong(this, false); });
        B.$('chon-thu-muc').addEventListener('change', function () { chonXong(this, true); });

        var hop = document.getElementById('ktnl_ai_dialog');
        if (hop) hop.addEventListener('close', function () { if (daMo) napAi(); });

        /* đổi bước bằng chuột hay bàn phím đều đổi aria-selected */
        [1, 2, 3, 4].forEach(function (so) {
            var tab = B.$('tab-' + so);
            new MutationObserver(function () {
                if (tab.getAttribute('aria-selected') !== 'true' || B.buoc === so) return;
                B.buoc = so;
                B.bao('');
                if (B.ma) {
                    if (so === 1) napBuoc1();
                    B.phat('hien-buoc', so);
                }
            }).observe(tab, { attributes: true, attributeFilter: ['aria-selected'] });
        });
        new MutationObserver(khoiDong).observe(document.documentElement,
            { attributes: true, attributeFilter: ['data-tool'] });
        root.addEventListener('beforeunload', function (e) {
            if (B.chuaLuu() || taiLen.some(function (x) { return x.trang === 'dang' || x.trang === 'cho'; })) {
                e.preventDefault();
                e.returnValue = '';
            }
        });
        khoiDong();
    }

    gan();
})(window);
