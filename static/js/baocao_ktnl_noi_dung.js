/* Báo cáo KTNL, bước 3 (giải pháp) và bước 4 (nội dung, ảnh, tạo báo cáo). */
(function (root) {
    'use strict';

    var B = root.PltBaoCao;
    if (!B) return;

    var hangDoi = Promise.resolve();    // các lần lưu chạy nối tiếp
    var soCho = 0;
    var coLoi = false;
    var nhapDo = {};    // khoá -> {nhan, chu, cu, trang: ban|cho|lech|loi}: chữ chưa lưu, giữ qua mọi lần vẽ lại
    var oNhap = {};     // khoá -> ô đang hiển thị

    /* Lưu theo thứ tự; mất mạng thì thử lại. Trả null nếu đã đổi dự án. */
    function luu(duoi, op, trang) {
        var the = B.the;
        soCho++;
        var viec = hangDoi.then(async function () {
            var cho = 2000;
            for (;;) {
                if (the !== B.the) return null;
                if (trang) trang.textContent = 'Đang lưu…';
                try {
                    var d = await B.goi(duoi, { body: { sua: [op()] } });
                    if (!d) return null;
                    var kq = d.ket_qua[0];
                    if (trang) trang.textContent = kq.ok ? 'Đã lưu' : 'Chưa lưu được';
                    return kq;
                } catch (err) {
                    if (err.code !== 'mat_mang' && err.code !== 'ban') {
                        if (trang) trang.textContent = 'Chưa lưu được';
                        return { ok: false, code: err.code, error: err.message };
                    }
                    if (trang) trang.textContent = 'Chưa lưu được, đang thử lại…';
                    await new Promise(function (r) { setTimeout(r, cho); });
                    cho = Math.min(10000, cho * 2);
                }
            }
        });
        hangDoi = viec.then(function (kq) {
            soCho--;
            if (kq && !kq.ok) coLoi = true;
        });
        return viec;
    }

    /* c: {nhan, cu, chuoi(v), gui(cu(), chu) -> kết quả, xong(giá trị, đã lưu)} */
    function ganNhap(khoa, el, c) {
        var w = { khoa: khoa, el: el, c: c, cu: c.cu, phu: B.el('div') };
        oNhap[khoa] = w;
        el.value = nhapDo[khoa] ? nhapDo[khoa].chu : c.chuoi(c.cu);
        el.dataset.khoa = khoa;
        el.addEventListener('input', function () { ghiNhap(w); });
        el.addEventListener('change', function () { luuNhap(w); });
        el.addEventListener('blur', function () {
            if (nhapDo[khoa] && nhapDo[khoa].trang === 'ban') luuNhap(w);
        });
        veNhap(khoa);
        return w.phu;
    }

    function ghiNhap(w) {
        var n = nhapDo[w.khoa] || (nhapDo[w.khoa] = { nhan: w.c.nhan, cu: w.cu });
        n.chu = w.el.value;
        if (n.trang !== 'lech') n.trang = 'ban';
        return n;
    }

    async function luuNhap(w) {
        if (oNhap[w.khoa] !== w) return;
        if (!nhapDo[w.khoa] && w.el.value === w.c.chuoi(w.cu)) return;
        var n = ghiNhap(w), text = n.chu;
        if (n.trang === 'lech' || n.dang === text) return;
        if (n.dang === undefined && text === w.c.chuoi(n.cu)) {
            delete nhapDo[w.khoa];
            veNhap(w.khoa);
            return;
        }
        n.trang = 'cho';
        n.dang = text;
        veNhap(w.khoa);
        var kq = await w.c.gui(function () { return n.cu; }, text);
        if (!kq || nhapDo[w.khoa] !== n) return;
        var hien = oNhap[w.khoa];
        if (kq.ok) {
            n.cu = kq.gia_tri;
            if (hien) hien.cu = kq.gia_tri;
        }
        if (n.dang !== text) return;        // còn lần lưu mới hơn
        delete n.dang;
        if (kq.ok) {
            if (n.chu === text) {
                delete nhapDo[w.khoa];
                if (hien) hien.el.value = hien.c.chuoi(kq.gia_tri);
            } else n.trang = 'ban';
            if (hien) hien.c.xong(kq.gia_tri, true);
        } else if (kq.code === 'lech') {
            n.trang = 'lech';
            n.ht = kq.hien_tai === undefined ? null : kq.hien_tai;
        } else {
            n.trang = 'loi';
            n.loi = kq.error;
        }
        veNhap(w.khoa);
    }

    function veNhap(khoa) {
        var w = oNhap[khoa], n = nhapDo[khoa];
        if (!w) return;
        w.phu.replaceChildren();
        if (!n) return;
        if (n.trang === 'loi') w.phu.append(B.el('div', n.loi + ' Chưa lưu ô này.', 'alert-warn'));
        if (n.trang !== 'lech') return;
        var box = B.el('div', 'Ô này vừa được sửa ở nơi khác: ' + (w.c.chuoi(n.ht) || '(để trống)'), 'alert-warn');
        box.append(B.el('div', '', 'actions', [
            B.nut('Giữ của tôi', null, function () {
                n.cu = n.ht;
                n.trang = 'ban';
                luuNhap(oNhap[khoa]);
            }),
            B.nut('Lấy bản mới', null, function () {
                var hien = oNhap[khoa];
                delete nhapDo[khoa];
                hien.cu = n.ht;
                hien.el.value = hien.c.chuoi(n.ht);
                hien.c.xong(n.ht, false);
                veNhap(khoa);
            })]));
        w.phu.append(box);
    }

    function quenO(tienTo) {
        Object.keys(oNhap).forEach(function (k) {
            if (tienTo.test(k)) delete oNhap[k];
        });
    }

    /* Chữ chưa lưu mà ô không còn trên trang vẫn phải thấy được. */
    function veMoCoi(tienTo) {
        var ds = Object.keys(nhapDo).filter(function (k) { return tienTo.test(k) && !oNhap[k]; });
        return B.el('div', '', 'stack', ds.map(function (k) {
            var dong = B.el('div', 'Chưa lưu, ô này không còn trên trang: ' + nhapDo[k].nhan + ' = "'
                + nhapDo[k].chu + '"', 'alert-warn');
            dong.append(B.el('div', '', 'actions', [B.nut('Bỏ phần này', null, function () {
                delete nhapDo[k];
                dong.remove();
            })]));
            return dong;
        }));
    }

    /* Sau khi vẽ lại: ô đang gõ dở mà không còn được chọn thì lưu luôn. */
    function luuDo() {
        Object.keys(oNhap).forEach(function (k) {
            if (nhapDo[k] && nhapDo[k].trang === 'ban' && document.activeElement !== oNhap[k].el) luuNhap(oNhap[k]);
        });
    }

    B.dangKyLuu({
        con: function () { return soCho > 0 || Object.keys(nhapDo).length > 0; },
        gui: async function () {
            coLoi = false;
            var el = document.activeElement;
            if (el && (B.$('giai-phap').contains(el) || B.$('noi-dung').contains(el)) && el.blur) el.blur();
            luuDo();
            await hangDoi;
            await new Promise(function (r) { setTimeout(r, 0); });
            return !coLoi && !Object.keys(nhapDo).length;
        }
    });

    /* Vẽ lại mà không làm trang nhảy, không mất ô đang gõ. */
    function giuCuon(fn) {
        var main = document.querySelector('.app-main'), a = main.scrollTop, b = root.scrollY;
        var cu = document.activeElement, khoa = cu && cu.dataset.khoa;
        var viTri = khoa ? [cu.selectionStart, cu.selectionEnd] : null;
        fn();
        var w = khoa && oNhap[khoa];
        if (w && w.el !== cu) {
            w.el.focus({ preventScroll: true });
            if (typeof viTri[0] === 'number') w.el.setSelectionRange(viTri[0], viTri[1]);
        }
        luuDo();
        main.scrollTop = a;
        root.scrollTo(0, b);
    }

    function so(v) {
        if (v === null || v === undefined || v === '') return '';
        return typeof v === 'number' ? String(v).replace('.', ',') : String(v);
    }

    function soDep(v) {
        if (v === null || v === undefined || v === '') return 'chưa tính được';
        return typeof v === 'number' ? v.toLocaleString('vi-VN', { maximumFractionDigits: 2 }) : String(v);
    }

    /* ══════════ Bước 3: giải pháp ══════════ */
    var gp = null, lanGp = 0, ketQuaTinh = null, oGp = {}, trangGp = null;

    async function napGp() {
        if (!B.ma) return;
        var lan = ++lanGp;
        var box = B.$('giai-phap');
        if (!box.childElementCount) box.replaceChildren(B.el('p', 'Đang tìm giải pháp phù hợp, chờ vài giây…', 'hint'));
        try {
            await hangDoi;
            var d = await B.goi('/giai-phap');
            if (!d || lan !== lanGp) return;
            gp = d;
            giuCuon(veGp);
        } catch (err) { B.loi(err); }
    }

    function daChon(id) { return gp.chon.some(function (c) { return c.id === id; }); }

    async function chonGp(id, value) {
        var kq = await luu('/giai-phap/sua', function () {
            return { op: 'chon', id: id, cu: !value, gia_tri: value };
        }, trangGp);
        if (!kq) return;
        if (!kq.ok) B.bao(kq.error, 'loi');
        ketQuaTinh = null;
        napGp();
    }

    function theTenGp(g, ten) {
        var check = B.el('input');
        check.type = 'checkbox';
        check.checked = daChon(g.id);
        check.addEventListener('change', function () { chonGp(g.id, check.checked); });
        return B.el('label', '', 'check', [check, B.el('b', ten || g.ten)]);
    }

    function dsChu(tieuDe, ds) {
        if (!ds || !ds.length) return null;
        return B.el('div', '', '', [B.el('div', tieuDe, 'hint'),
            B.el('ul', '', '', ds.map(function (t) {
                return B.el('li', String(t).replace(/\s*\([a-z0-9]+(_[a-z0-9]+)+\)/g, ''));
            }))]);
    }

    function veGoiY(p) {
        var ten = {};
        gp.goi_y.forEach(function (g) { ten[g.id] = g.ten; });
        var noiVi = gp.chon.find(function (c) { return c.id === gp.noi_vi; });
        var khoa = B.el('input');
        khoa.type = 'checkbox';
        khoa.checked = true;
        khoa.disabled = true;
        p.append(B.el('div', '', 'draft-item', [
            B.el('label', '', 'check', [khoa, B.el('b', noiVi ? noiVi.ten : 'Quản lý nội vi')]),
            B.el('div', 'Luôn có trong báo cáo, đứng đầu.', 'hint'),
            B.el('div', 'Mặc định 1% điện năng và 200 triệu đồng, sửa nếu cần.', 'hint')]));
        [['manh', 'Phù hợp'], ['can_xac_nhan', 'Cần bạn xác nhận thêm']].forEach(function (m) {
            var ds = gp.goi_y.filter(function (g) { return g.muc === m[0] && g.id !== gp.noi_vi; });
            if (!ds.length) return;
            p.append(B.el('h4', m[1] + ' (' + ds.length + ')', 'field-label'));
            ds.forEach(function (g) {
                p.append(B.el('div', '', 'draft-item', [theTenGp(g),
                    dsChu('Vì sao gợi ý', g.ly_do), dsChu('Hãy kiểm tra trước khi chọn', g.can_xac_nhan),
                    g.thiet_bi.length ? B.el('div', 'Thiết bị liên quan: ' + g.thiet_bi.slice(0, 8).join(', ')
                        + (g.thiet_bi.length > 8 ? ' và ' + (g.thiet_bi.length - 8) + ' thiết bị khác' : ''), 'hint') : null,
                    g.than_trong ? B.el('div', 'Lưu ý: ' + g.than_trong, 'alert-warn') : null,
                    g.thay_the.length ? B.el('div', 'Chỉ nên chọn một trong các giải pháp này với: '
                        + g.thay_the.map(function (i) { return ten[i] || i; }).join(', '), 'hint') : null]));
            });
        });
        var ngoai = gp.chon.filter(function (c) { return c.id !== gp.noi_vi && !ten[c.id]; });
        if (ngoai.length) {
            p.append(B.el('h4', 'Bạn thêm từ thư viện', 'field-label'));
            ngoai.forEach(function (c) { p.append(B.el('div', '', 'draft-item', [theTenGp(c)])); });
        }
        if (!gp.goi_y.length) {
            p.append(B.el('p', 'Chưa gợi ý được giải pháp nào. Hãy điền bảng Thiết bị ở bước 2, hoặc tìm trong thư viện dưới đây.', 'hint'));
        }
    }

    function veThuVien(p) {
        var q = B.el('input', '', 'input');
        q.type = 'search';
        q.placeholder = 'Ví dụ: biến tần, máy nén khí, lò hơi';
        var out = B.el('div');
        var hen = null, lan = 0;
        q.addEventListener('input', function () {
            clearTimeout(hen);
            var toi = ++lan;
            hen = setTimeout(async function () {
                if (!q.value.trim()) { out.replaceChildren(); return; }
                try {
                    var d = await B.goi('/giai-phap/thu-vien?q=' + encodeURIComponent(q.value));
                    if (!d || toi !== lan) return;
                    out.replaceChildren.apply(out, d.giai_phap.filter(function (g) {
                        return g.id !== gp.noi_vi;
                    }).map(function (g) {
                        return B.el('div', '', 'pick-row', [B.el('span', g.ten, 'pick-name'),
                            daChon(g.id) ? B.el('span', 'Đã chọn', 'text-ok')
                                : B.nut('Thêm', null, function () { chonGp(g.id, true); })]);
                    }));
                    if (!out.childElementCount) out.append(B.el('p', 'Không tìm thấy.', 'hint'));
                } catch (err) { B.loi(err); }
            }, 300);
        });
        p.append(B.o('Thêm giải pháp khác từ thư viện', q), out);
    }

    /* Ô số của giải pháp; op là phần chung của thao tác lưu. */
    function oSo(t, value, khoa, op, nguon) {
        var input = B.el('input', '', 'input');
        input.type = 'text';
        input.inputMode = 'decimal';
        if (t.vi_du !== null && t.vi_du !== undefined && t.vi_du !== '') {
            input.placeholder = (t.loai === 'giu' ? 'Mặc định: ' : 'Ví dụ: ') + so(t.vi_du);
        }
        var cu = value === undefined ? null : value;
        var ghiChu = nguon ? B.el('div', nguon, 'hint') : null;
        var nhan = t.nhan + (t.don_vi ? ' (' + t.don_vi + ')' : '');
        var phu = ganNhap('gp.' + khoa, input, {
            nhan: nhan, cu: cu, chuoi: so,
            gui: function (cuMoi, chu) {
                return luu('/giai-phap/sua', function () {
                    return Object.assign({ cu: cuMoi(), gia_tri: chu }, op);
                }, trangGp);
            },
            xong: function (v) {
                if (ghiChu && v !== cu) ghiChu.remove();
                cu = v;
                ketQuaTinh = null;
                if (oGp.ketQua) oGp.ketQua.replaceChildren(B.el('p', 'Số liệu đã đổi, bấm "Tính" lại.', 'hint'));
            }
        });
        oGp[khoa] = input;
        var o = B.o(nhan, input, ghiChu);
        o.append(phu);
        return o;
    }

    function veSoLieu(p) {
        var chung = B.el('div', '', 'grid-2');
        var khac = B.el('div', '', 'grid-2');
        gp.chung.o.forEach(function (t) {
            (gp.chung.khac.indexOf(t.o) >= 0 ? khac : chung).append(oSo(t, gp.chung.nhap[t.o],
                'chung.' + t.o, { op: 'chung', o: t.o }, gp.chung.nguon[t.o]));
        });
        p.append(B.el('h4', 'Thông tin chung (dùng cho mọi giải pháp)', 'field-label'), chung);
        if (khac.childElementCount) {
            p.append(B.el('details', '', 'more', [B.el('summary', 'Nhiên liệu khác'), khac]));
        }
        gp.chon.forEach(function (c) {
            var nhom = B.chon([['1', 'Nhóm 1'], ['2', 'Nhóm 2'], ['3', 'Nhóm 3']], c.nhom, 'input input--sm');
            var cu = c.nhom;
            nhom.addEventListener('change', async function () {
                var moi = Number(nhom.value);
                var kq = await luu('/giai-phap/sua', function () {
                    return { op: 'nhom', id: c.id, cu: cu, gia_tri: moi };
                }, trangGp);
                if (kq && kq.ok) cu = moi;
                else if (kq) { B.bao(kq.error, 'loi'); napGp(); }
            });
            var grid = B.el('div', '', 'grid-2');
            c.o.forEach(function (t) {
                grid.append(oSo(t, c.nhap[t.o], c.id + '.' + t.o, { op: 'o', id: c.id, o: t.o }));
            });
            p.append(B.el('div', '', 'draft-item', [
                B.el('div', '', 'draft-head', [B.el('b', c.ten),
                    B.el('label', 'Xếp vào ', 'inline-field', [nhom])]), grid]));
        });
    }

    function denOGp(khoa) {
        var el = oGp[khoa];
        if (el) B.denO(el);
    }

    function thieuNut(tienTo, ds, chu) {
        if (!ds || !ds.length) return null;
        return B.el('div', '', '', [B.el('div', chu, 'hint'), B.el('div', '', 'chips', ds.map(function (t) {
            return B.nut(t.nhan || t.o, 'chip', function () { denOGp(tienTo + '.' + t.o); });
        }))]);
    }

    function veKetQuaTinh(kq) {
        var box = oGp.ketQua;
        box.replaceChildren();
        var cot = [['dien_kwh', 'Điện tiết kiệm (kWh/năm)'], ['nhien_lieu', 'Nhiên liệu tiết kiệm'],
            ['toe', 'TOE/năm'], ['co2', 'Tấn CO2/năm'], ['dau_tu', 'Vốn (triệu đồng)'],
            ['tiet_kiem', 'Tiết kiệm (triệu đồng/năm)'], ['hoan_von_thang', 'Hoàn vốn (tháng)']];
        var head = B.el('tr', '', '', [B.el('th', 'Giải pháp')].concat(cot.map(function (c) { return B.el('th', c[1]); })));
        var body = B.el('tbody', '', '', kq.giai_phap.map(function (g) {
            return B.el('tr', '', '', [B.el('td', g.ten + (g.du ? '' : ' (chưa đủ số liệu)'), 'sol-name')].concat(
                cot.map(function (c) {
                    var v = g.ket_qua[c[0]];
                    var text = c[0] === 'nhien_lieu' && v !== null && g.ket_qua.don_vi_nhien_lieu
                        ? soDep(v) + ' ' + g.ket_qua.don_vi_nhien_lieu : v === null ? '-' : soDep(v);
                    return B.el('td', text, 'num');
                })));
        }));
        box.append(B.el('div', '', 'table-scroll', [B.el('table', '', 'table-plain', [B.el('thead', '', '', [head]), body])]));
        box.append(thieuNut('chung', kq.chung.thieu, 'Thông tin chung còn thiếu (bấm để điền):') || '');
        kq.chung.loi.forEach(function (l) { box.append(B.el('div', l.ly_do, 'alert-warn')); });
        kq.giai_phap.forEach(function (g) {
            if (g.du) return;
            var div = B.el('div', '', 'draft-item', [B.el('b', g.ten),
                thieuNut(g.id, g.thieu, 'Còn thiếu (bấm để điền):'),
                thieuNut(g.id, g.con_vi_du, 'Đang dùng số ví dụ, hãy nhập số thật:')]);
            g.loi.forEach(function (l) { div.append(B.el('div', l.ly_do, 'alert-warn')); });
            if (g.id === gp.noi_vi) div.append(B.el('div', 'Giải pháp này vẫn được đưa vào báo cáo dù còn thiếu số.', 'hint'));
            box.append(div);
        });
    }

    async function tinh() {
        if (!(await B.guiNot())) { B.bao('Còn ô chưa lưu được, sửa trước rồi bấm Tính.', 'nhac'); return; }
        try {
            var d = await B.goi('/giai-phap/tinh', { body: {} });
            if (!d) return;
            ketQuaTinh = d;
            veKetQuaTinh(d);
        } catch (err) { B.loi(err); }
    }

    async function ghiGp() {
        if (!(await B.guiNot())) { B.bao('Còn ô chưa lưu được, sửa trước rồi bấm lại.', 'nhac'); return; }
        var t = gp.tep_gp, dung = true;
        if (t.dang_dung && !t.la_file_tinh) {
            dung = confirm('Dự án đang dùng file giải pháp bạn đã nạp.\nThay bằng file vừa tính?\n\n'
                + 'OK: báo cáo dùng phần bạn chọn ở đây.\nCancel: vẫn dùng file bạn đã nạp.');
        }
        try {
            var d = await B.goi('/giai-phap/ghi', { body: { dung: dung } });
            if (!d) return;
            B.bao(d.dang_dung ? 'Đã đưa giải pháp vào báo cáo. Tiếp theo: sang bước 4.'
                : 'Đã lưu file vừa tính, báo cáo vẫn dùng file bạn đã nạp.', 'xong', [B.nutTiep(4, 'Sang bước 4')]);
            B.$('bao').scrollIntoView({ block: 'nearest' });
            napGp();
        } catch (err) {
            if (err.code === 'chua_du') {
                ketQuaTinh = { giai_phap: err.data.giai_phap, chung: err.data.chung };
                veKetQuaTinh(ketQuaTinh);
                B.bao('Chưa đưa vào báo cáo được: có giải pháp thiếu số liệu. Xem bảng kết quả bên dưới, '
                    + 'điền đủ hoặc bỏ chọn giải pháp đó.', 'loi');
                B.$('bao').scrollIntoView({ block: 'nearest' });
            } else B.loi(err);
        }
    }

    function veGp() {
        oGp = {};
        quenO(/^gp\./);
        trangGp = B.el('div', '', 'page-status');
        trangGp.setAttribute('role', 'status');
        var t = gp.tep_gp;
        var file = B.panel('File Excel giải pháp');
        if (!t.dang_dung) {
            file.append(B.el('p', 'Chưa có. Chọn giải pháp, nhập số, rồi bấm "Đưa vào báo cáo" ở cuối trang.', 'hint'));
        } else if (t.la_file_tinh) {
            file.append(B.el('p', 'Đang dùng file tính từ phần chọn dưới đây.', 'text-ok'));
            if (t.file_tinh.cu) file.append(B.el('div', 'Bạn đã đổi lựa chọn hoặc số liệu. Bấm "Đưa vào báo cáo" lại.', 'alert-warn'));
        } else {
            file.append(B.el('p', 'Đang dùng file bạn đã nạp: ' + String(t.dang_dung).replace(/^nguon\//, '')
                + '. Phần chọn dưới đây không thay file này trừ khi bạn chọn dùng.', 'alert-warn'));
        }
        var goiY = B.panel('1. Chọn giải pháp', 'Máy chỉ gợi ý. Bạn đánh dấu giải pháp nào thì báo cáo mới có giải pháp đó.');
        gp.canh_bao.forEach(function (c) { goiY.append(B.el('div', c, 'alert-warn')); });
        veGoiY(goiY);
        veThuVien(goiY);
        if (gp.khong_phu_hop.length) {
            goiY.append(B.el('details', '', 'more', [B.el('summary', 'Không phù hợp (' + gp.khong_phu_hop.length + ')'),
                B.el('ul', '', '', gp.khong_phu_hop.map(function (r) { return B.el('li', r.ten + ': ' + r.ly_do); }))]));
        }
        var lieu = B.panel('2. Nhập số liệu', 'Chữ mờ trong ô chỉ là ví dụ, chưa phải số của bạn. Gõ xong là máy tự lưu.');
        lieu.append(trangGp);
        veSoLieu(lieu);
        var cuoi = B.panel('3. Tính và đưa vào báo cáo');
        oGp.ketQua = B.el('div', '', 'stack');
        cuoi.append(B.el('div', '', 'actions', [B.nut('Tính', 'btn-ghost', tinh, 'bi-calculator'),
            B.nut('Đưa vào báo cáo', 'btn-primary', ghiGp, 'bi-check-lg')]), oGp.ketQua);
        B.$('giai-phap').replaceChildren(veMoCoi(/^gp\./), file, goiY, lieu, cuoi,
            B.nutTiep(4, 'Sang bước 4: Nội dung và xuất'));
        if (ketQuaTinh) veKetQuaTinh(ketQuaTinh);
    }

    /* ══════════ Bước 4: nội dung, ảnh, xuất ══════════ */
    var nd = null, kq4 = null, lanNd = 0, daTuChay = null, trangNd = null;
    var mo = {};            // nhóm nội dung đang mở
    var daDanh = {};        // mã ảnh chưa đặt đang được đánh dấu
    var choCu = '';         // chỗ đặt vừa chọn
    var oMuc = {}, khungAnh = null, khungXuat = null;

    async function napNd(vaoBuoc) {
        if (!B.ma || !B.danhMuc) return;
        var lan = ++lanNd;
        var box = B.$('noi-dung');
        if (!box.childElementCount) box.replaceChildren(B.el('p', 'Đang tải nội dung…', 'hint'));
        try {
            await hangDoi;
            if (!B.ai) B.ai = await B.api('/ai');
            var d = await B.goi('/noi-dung');
            var k = await B.goi('/ket-qua');
            if (!d || !k || lan !== lanNd) return;
            nd = d;
            kq4 = k.ket_qua;
            giuCuon(veNd);
            var dich = B.layDich(4);
            if (dich) nhay(dich);
            if (vaoBuoc && (!d.co || d.cu) && !B.dangChay() && !B.chuaLuu() && daTuChay !== d.phien_ban) {
                daTuChay = d.phien_ban;
                B.chayViec('nhap');
            }
        } catch (err) { B.loi(err); }
    }

    function nhay(dich) {
        var khoa = String(dich.khoa || '').replace(/^van_ban\./, '');
        if (oMuc[khoa]) { B.denO(oMuc[khoa]); return; }
        if (khungAnh) B.denO(khungAnh);
    }

    async function nhoAi(muc) {
        var may = await B.kiemAi();
        if (!may) return;
        B.chayViec('viet', muc ? { may_chu: may, muc: muc } : { may_chu: may });
    }

    function datChu(id, cu, chu) {
        return luu('/ho-so/sua', function () {
            return { op: 'dat', khoa: 'van_ban.' + id, cu: cu(), gia_tri: chu };
        }, trangNd);
    }

    function trangThaiMuc(m) {
        if (m.cu) return ['Số liệu đã đổi, nên nhờ AI viết lại hoặc kiểm tra', 'text-warn'];
        if (m.cach === 'ai') return ['AI viết', 'text-ok'];
        if (m.cach === 'nguoi') return ['Bạn đã sửa', 'text-ok'];
        return m.giu_cho ? ['Đoạn chờ, cần bạn viết', 'text-warn'] : ['Mặc định', 'hint'];
    }

    function veMuc(m) {
        var area = B.el('textarea', '', 'input');
        area.rows = 5;
        area.setAttribute('aria-label', m.tieu_de);
        oMuc[m.id] = area;
        var trang = B.el('span');
        var ve = function () {
            var t = trangThaiMuc(m);
            trang.textContent = t[0];
            trang.className = t[1];
        };
        var actions = B.el('div', '', 'draft-actions');
        var veNut = function () {
            actions.replaceChildren();
            if (B.ai && B.ai.co_khoa) {
                if (m.ai_duoc) actions.append(B.nut('Nhờ AI viết', null, function () { nhoAi([m.id]); }, 'bi-stars'));
                else if (m.cach === 'nguoi') actions.append(B.el('span', 'Muốn AI viết thì bấm "Dùng đoạn mặc định" trước.', 'hint'));
            }
            if (m.chu !== null) {
                actions.append(B.nut('Dùng đoạn mặc định', null, async function () {
                    if (m.cach === 'nguoi' && !confirm('Bỏ phần bạn đã sửa ở mục này?')) return;
                    var kq = await datChu(m.id, function () { return m.chu; }, null);
                    if (!kq) return;
                    if (!kq.ok) { B.bao(kq.error, 'loi'); return; }
                    delete nhapDo['vb.' + m.id];
                    m.chu = null;
                    m.cach = null;
                    m.cu = false;
                    area.value = m.mac_dinh || '';
                    oNhap['vb.' + m.id].cu = null;
                    veNhap('vb.' + m.id);
                    ve();
                    veNut();
                }));
            }
        };
        var phu = ganNhap('vb.' + m.id, area, {
            nhan: m.tieu_de, cu: m.chu,
            chuoi: function (v) { return v === null || v === undefined ? m.mac_dinh || '' : v; },
            gui: function (cu, chu) { return datChu(m.id, cu, chu); },
            xong: function (v, daLuu) {
                m.chu = v;
                if (daLuu) {
                    m.cach = v === null ? null : 'nguoi';
                    m.cu = false;
                    m.ai_duoc = false;
                }
                ve();
                veNut();
            }
        });
        ve();
        veNut();
        return B.el('div', '', 'draft-item', [B.el('div', '', 'draft-head', [B.el('b', m.tieu_de), trang]),
            area, phu, actions]);
    }

    function vePhanChu() {
        var p = B.panel('1. Đọc và sửa nội dung (không bắt buộc)',
            'Bấm vào từng phần để mở. Sửa trực tiếp trong ô, máy tự lưu.');
        p.append(trangNd);
        if (nd.cu) p.append(B.el('div', 'Hồ sơ đã đổi sau lần cập nhật nội dung này.', 'alert-warn'));
        var nut = [B.nut('Cập nhật nội dung', null, function () { B.chayViec('nhap'); }, 'bi-arrow-repeat')];
        if (B.ai && B.ai.co_khoa) {
            nut.push(B.nut('Nhờ AI viết các mục trống', null, function () { nhoAi(null); }, 'bi-stars'));
        }
        p.append(B.el('div', '', 'actions', nut));
        if (B.ai && B.ai.co_khoa) {
            p.append(B.el('div', 'Khi nhờ AI, nội dung dự án được gửi tới ' + B.ai.may_chu + '.', 'alert-warn'));
        }
        if (!nd.co) {
            p.append(B.el('p', 'Chưa có nội dung. Bấm "Cập nhật nội dung".', 'hint'));
            return p;
        }
        var nhom = new Map();
        nd.muc.forEach(function (m) {
            if (!nhom.has(m.nhom)) nhom.set(m.nhom, []);
            nhom.get(m.nhom).push(m);
        });
        nhom.forEach(function (ds, ten) {
            var d = B.el('details', '', 'more', [B.el('summary', (ten || 'Khác') + ' (' + ds.length + ' mục)')]);
            d.open = !!mo[ten] || ds.some(function (m) { return nhapDo['vb.' + m.id]; });
            d.addEventListener('toggle', function () { mo[ten] = d.open; });
            ds.forEach(function (m) { d.append(veMuc(m)); });
            p.append(d);
        });
        return p;
    }

    /* ── ảnh ── */
    function urlAnh(file, xoay) {
        return B.url('/anh') + '?file=' + encodeURIComponent(file) + '&co=320&xoay=' + (xoay || 0);
    }

    function hinh(file, xoay, ten) {
        var img = B.el('img');
        img.loading = 'lazy';
        img.alt = ten;
        img.src = urlAnh(file, xoay);
        return img;
    }

    function choDat() {
        return B.danhMuc.cho_hinh.map(function (c) { return [c.id, c.tieu_de]; });
    }

    async function thaoTacAnh(ops) {
        await B.guiNot();       // phần chưa lưu được vẫn giữ qua lần vẽ lại
        try {
            var loi = [];
            for (var i = 0; i < ops.length; i += 200) {
                var d = await B.goi('/ho-so/sua', { body: { sua: ops.slice(i, i + 200) } });
                if (!d) return;
                d.ket_qua.forEach(function (k) {
                    if (!k.ok) loi.push(k.error);
                    else if (k.o) Object.keys(k.o).forEach(function (t) { if (!k.o[t].ok) loi.push(k.o[t].error); });
                });
            }
            if (loi.length) B.bao(loi.length + ' ảnh chưa làm được: ' + loi[0], 'loi');
        } catch (err) { B.loi(err); }
        napNd();
    }

    function theAnh(a) {
        var ten = a.file.split('/').pop();
        var img = hinh(a.file, a.xoay, ten);
        var sel = B.chon(choDat(), a.muc);
        sel.setAttribute('aria-label', 'Chỗ đặt ảnh ' + ten);
        sel.addEventListener('change', function () {
            thaoTacAnh([{ op: 'dat_anh', file: a.file, o: { muc: { cu: a.muc, gia_tri: sel.value } } }]);
        });
        var chu = B.el('input', '', 'input');
        chu.type = 'text';
        chu.placeholder = 'Chú thích dưới ảnh';
        chu.setAttribute('aria-label', 'Chú thích ảnh ' + ten);
        var phu = ganNhap('ct.' + a.file, chu, {
            nhan: 'Chú thích ảnh ' + ten, cu: a.chu_thich === undefined ? null : a.chu_thich,
            chuoi: function (v) { return v || ''; },
            gui: async function (cu, moi) {
                var kq = await luu('/ho-so/sua', function () {
                    return { op: 'dat_anh', file: a.file, o: { chu_thich: { cu: cu(), gia_tri: moi } } };
                }, trangNd);
                return kq && kq.ok ? kq.o.chu_thich : kq;
            },
            xong: function (v) { a.chu_thich = v; }
        });
        var xoay = B.nut('Xoay', null, async function () {
            var moi = (a.xoay + 90) % 360;
            var kq = await luu('/ho-so/sua', function () {
                return { op: 'dat_anh', file: a.file, o: { xoay: { cu: a.xoay, gia_tri: moi } } };
            }, trangNd);
            var o = kq && kq.ok && kq.o.xoay;
            if (o && o.ok) {
                a.xoay = moi;
                img.src = urlAnh(a.file, moi);
            } else if (kq) napNd();
        }, 'bi-arrow-clockwise');
        var bo = B.nut('Bỏ', null, function () {
            thaoTacAnh([{ op: 'bo_anh', file: a.file, cu: a.muc }]);
        }, 'bi-x-lg');
        return B.el('div', '', 'result-card stack', [img, sel, chu, phu, B.el('div', '', 'actions', [xoay, bo])]);
    }

    function veAnhChuaDat(p) {
        var ds = nd.anh_chua_dat;
        var con = {};
        ds.forEach(function (a) { if (daDanh[a.ma]) con[a.ma] = true; });
        daDanh = con;
        var o = [], thanhs = [];
        var capNhat = function () {
            var chu = 'Đã đánh dấu ' + Object.keys(daDanh).length + ' ảnh';
            thanhs.forEach(function (t) { t.dem.textContent = chu; });
        };
        var tatCa = function (bat) {
            daDanh = {};
            o.forEach(function (x) {
                x.check.checked = bat;
                if (bat) daDanh[x.ma] = true;
            });
            capNhat();
        };
        var datNhom = function (sel) {
            var ma = ds.filter(function (a) { return daDanh[a.ma]; });
            var nhac = !ma.length ? 'Hãy đánh dấu ít nhất một ảnh.'
                : !sel.value ? 'Hãy chọn chỗ đặt trong ô bên cạnh nút.' : '';
            if (nhac) {
                B.bao(nhac, 'nhac');
                B.$('bao').scrollIntoView({ block: 'nearest' });
                return;
            }
            var muc = sel.value;
            daDanh = {};
            B.bao('');
            thaoTacAnh(ma.map(function (a) { return { op: 'them_anh', ma: a.ma, muc: muc }; }));
        };
        /* Thanh đặt ảnh: có ở cả trên và dưới lưới ảnh để khỏi cuộn lại. */
        var thanhDat = function () {
            var sel = B.chon([['', 'Chọn chỗ đặt']].concat(choDat()), choCu, 'input input--sm input--mid');
            sel.setAttribute('aria-label', 'Đặt ảnh đã đánh dấu vào');
            var t = { dem: B.el('b'), sel: sel };
            sel.addEventListener('change', function () {
                choCu = sel.value;
                thanhs.forEach(function (x) { x.sel.value = choCu; });
            });
            thanhs.push(t);
            return B.el('div', '', 'actions', [t.dem, sel,
                B.nut('Đặt ảnh đã đánh dấu', 'btn-primary btn-sm', function () { datNhom(sel); }, 'bi-check2-square'),
                B.nut('Đánh dấu tất cả', null, function () { tatCa(true); }),
                B.nut('Bỏ đánh dấu', null, function () { tatCa(false); })]);
        };
        var grid = B.el('div', '', 'ei-gallery', ds.map(function (a) {
            var check = B.el('input');
            check.type = 'checkbox';
            check.checked = !!daDanh[a.ma];
            check.addEventListener('change', function () {
                if (check.checked) daDanh[a.ma] = true;
                else delete daDanh[a.ma];
                capNhat();
            });
            o.push({ ma: a.ma, check: check });
            var img = hinh(a.file, 0, a.ten);
            img.addEventListener('click', function () {
                check.checked = !check.checked;
                check.dispatchEvent(new Event('change'));
            });
            return B.el('div', '', 'result-card stack', [img, B.el('label', '', 'check', [check, B.el('span', a.ten)])]);
        }));
        p.append(B.el('h4', 'Ảnh chưa đặt (' + ds.length + ')', 'field-label'),
            B.el('p', 'Bấm vào các ảnh cùng loại để đánh dấu, chọn chỗ đặt, rồi bấm nút "Đặt".', 'hint'),
            thanhDat(), grid);
        if (ds.length > 6) p.append(thanhDat());
        capNhat();
    }

    function vePhanAnh() {
        var p = B.panel('2. Ảnh trong báo cáo');
        p.tabIndex = -1;
        khungAnh = p;
        B.danhMuc.cho_hinh.forEach(function (c) {
            var ds = nd.anh.filter(function (a) { return a.muc === c.id; })
                .sort(function (a, b) { return (a.thu_tu || 0) - (b.thu_tu || 0); });
            if (!ds.length) return;
            p.append(B.el('h4', c.tieu_de + ' (' + ds.length + ')', 'field-label'),
                B.el('div', '', 'ei-gallery', ds.map(theAnh)));
        });
        var thieu = B.danhMuc.cho_hinh.filter(function (c) {
            return c.bat_buoc && !nd.anh.some(function (a) { return a.muc === c.id; });
        });
        if (thieu.length) {
            p.append(B.el('div', 'Còn thiếu ảnh bắt buộc: ' + thieu.map(function (c) { return c.tieu_de; }).join(', ') + '.', 'alert-warn'));
        }
        if (nd.anh_chua_dat.length) veAnhChuaDat(p);
        else if (!nd.anh.length) p.append(B.el('p', 'Dự án chưa có ảnh. Thêm ảnh ở bước 1.', 'hint'));
        return p;
    }

    /* ── xuất ── */
    async function taiWord() {
        try {
            var ten = await B.taiVe('/tai/word', 'bao-cao-ktnl.docx');
            B.bao('Đã tải: ' + ten + '. Xem trong thư mục Tải về (Downloads).', 'xong');
        } catch (err) { B.loi(err); }
        B.$('bao').scrollIntoView({ block: 'nearest' });
    }

    async function taoBaoCao() {
        if (await B.chayViec('xuat')) veXuat();
    }

    function veXuat() {
        var p = khungXuat;
        var chay = B.dangChay() && B.viec.loai === 'xuat';
        var tao = B.nut(kq4 ? 'Tạo lại báo cáo' : 'Tạo báo cáo', kq4 && !kq4.cu ? 'btn-ghost' : 'btn-primary',
            taoBaoCao, 'bi-file-earmark-word');
        tao.disabled = chay;
        var nut = [tao];
        if (kq4) nut.push(B.nut('Tải Word', kq4.cu ? 'btn-ghost' : 'btn-primary', taiWord, 'bi-download'));
        p.replaceChildren(B.el('h3', '3. Tạo báo cáo', 'panel-title'));
        if (nd && nd.gp_cu) {
            p.append(B.el('div', 'File giải pháp cũ hơn số liệu hiện tại. Vào bước 3, bấm "Đưa vào báo cáo" lại.',
                'alert-warn'), B.el('div', '', 'actions', [B.nut('Sang bước 3', null, function () {
                B.sangBuoc(3);
            }, 'bi-arrow-left')]));
        }
        p.append(B.el('p', chay ? 'Đang tạo báo cáo, xem thanh tiến độ ở đầu trang.'
                : 'Còn thiếu vẫn tạo được; chỗ thiếu sẽ được ghi rõ để bạn bổ sung.', 'hint'),
            B.el('div', '', 'actions', nut));
        if (!kq4) return;
        p.append(B.el('p', 'Báo cáo tạo lúc ' + String(kq4.luc).replace('T', ' ') + '.', 'hint'));
        if (kq4.cu) p.append(B.el('div', 'Hồ sơ đã đổi sau lần tạo này. Bấm "Tạo lại báo cáo" để có bản mới.', 'alert-warn'));
        if (kq4.thieu_gop) p.append(B.el('div', kq4.thieu_gop, 'note'));
        if (kq4.thieu.length) {
            p.append(B.el('details', '', 'more', [B.el('summary', 'Còn thiếu ' + kq4.thieu.length + ' mục'),
                B.el('div', '', 'chips', kq4.thieu.map(function (t) {
                    return t.toi ? B.nut(t.nhan, 'chip', function () { B.toi(t.toi); }) : B.el('span', t.nhan, 'note');
                }))]));
        }
        if (kq4.canh_bao.length) {
            p.append(B.el('details', '', 'more', [B.el('summary', kq4.canh_bao.length + ' điều cần lưu ý'),
                B.el('ul', '', '', kq4.canh_bao.map(function (c) { return B.el('li', c); }))]));
        }
        if (kq4.doi_chieu.length) {
            var cot = [['chuong', 'Chương'], ['noi_dung', 'Nội dung yêu cầu'], ['trang_thai', 'Tình trạng'],
                ['vi_tri', 'Mục'], ['ghi_chu', 'Ghi chú']];
            p.append(B.el('details', '', 'more', [B.el('summary', 'Đối chiếu với Thông tư 64/2026 ('
                + kq4.doi_chieu.length + ' dòng)'),
                B.el('div', '', 'table-scroll', [B.el('table', '', 'table-plain', [
                    B.el('thead', '', '', [B.el('tr', '', '', cot.map(function (c) { return B.el('th', c[1]); }))]),
                    B.el('tbody', '', '', kq4.doi_chieu.map(function (r) {
                        return B.el('tr', '', '', cot.map(function (c) { return B.el('td', r[c[0]]); }));
                    }))])])]));
        }
    }

    function veNd() {
        oMuc = {};
        quenO(/^(vb|ct)\./);
        trangNd = B.el('div', '', 'page-status');
        trangNd.setAttribute('role', 'status');
        khungXuat = B.panel();
        veXuat();
        var xuong = B.nut('Xuống phần Tạo báo cáo', null, function () {
            khungXuat.scrollIntoView({ block: 'start' });
        }, 'bi-arrow-down');
        var chu = vePhanChu(), anh = vePhanAnh();
        B.$('noi-dung').replaceChildren(veMoCoi(/^(vb|ct)\./), B.el('div', '', 'actions', [xuong]), chu, anh, khungXuat);
    }

    B.on('doi-du-an', function () {
        lanGp++;
        lanNd++;
        gp = nd = kq4 = ketQuaTinh = null;
        daTuChay = null;
        mo = {};
        daDanh = {};
        oGp = {};
        oMuc = {};
        nhapDo = {};
        oNhap = {};
        B.$('giai-phap').replaceChildren();
        B.$('noi-dung').replaceChildren();
    });
    B.on('hien-buoc', function (s) {
        if (s === 3) napGp();
        if (s === 4) napNd(true);
    });
    /* Đang gõ thì chờ rời ô rồi mới vẽ lại, để không mất chữ. */
    function khiRanh(box, fn) {
        var el = document.activeElement;
        if (el && box.contains(el) && (el.tagName === 'TEXTAREA' || el.type === 'text' || el.type === 'search')) {
            el.addEventListener('blur', function () { setTimeout(fn, 0); }, { once: true });
        } else fn();
    }
    B.on('xong-viec', function () {
        if (B.buoc === 3) khiRanh(B.$('giai-phap'), napGp);
        if (B.buoc === 4) khiRanh(B.$('noi-dung'), napNd);
    });
    B.on('viec', function () {
        if (B.buoc === 4 && khungXuat) veXuat();
    });
})(window);
