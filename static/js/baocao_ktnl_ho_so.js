/* Báo cáo KTNL, bước 2: biểu mẫu hồ sơ sinh từ danh mục của máy chủ, tự lưu theo từng ô. */
(function (root) {
    'use strict';

    var B = root.PltBaoCao;
    if (!B) return;

    var SO = ['n', 'h24', 'd366', 'r01', 'm4'];
    var don = {};           // khoá "đối_tượng.trường" -> ô
    var bang = {};          // tên bảng -> {rows, box}
    var nhom = {};          // mã nhóm hoặc khoá phần -> phần tử
    var vet = {};
    var ban = null;         // phiên bản của lần đọc gần nhất
    var doi = [];           // ô đang chờ lưu
    var dangGui = null;
    var hen = null;
    var cho = 2000;
    var trangThai = null;
    var khung = null;       // {xem, thieu, mau}
    var lanNap = 0;
    var matDong = [];       // chữ đã gõ mà dòng không còn để gắn lại
    var nhacTam = [];
    var ycCho = {};         // bảng -> mã yêu cầu thêm dòng chưa có trả lời

    /* ── giá trị <-> chữ trong ô ── */
    function chuoi(kieu, v) {
        if (v === null || v === undefined) return '';
        if (kieu === 'ds') return Array.isArray(v) ? v.join('\n') : String(v);
        if (kieu === 'dong_chu') return (v || []).join('\n');
        if (kieu === 'b') return v ? 'co' : 'khong';
        if (SO.indexOf(kieu) >= 0 && typeof v === 'number') return String(v).replace('.', ',');
        return String(v);
    }

    function giaTri(kieu, text) {
        if (kieu === 'b') return text === '' ? null : text === 'co';
        if (kieu === 'ds' || kieu === 'dong_chu') {
            return text.split('\n').map(function (s) { return s.trim(); }).filter(Boolean);
        }
        if (kieu === 'm4') return text === '' ? null : Number(text);
        return text === '' ? null : text;
    }

    function taoInput(t, trongBang) {
        var k = t.kieu, el;
        var cls = trongBang ? 'input input--sm input--mid' : 'input';
        if (k === 'chon') el = B.chon([['', 'Chưa chọn']].concat(t.chon), '', cls);
        else if (k === 'ht') el = B.chon([['', 'Chưa chọn']].concat(B.danhMuc.he_thong), '', cls);
        else if (k === 'dm') el = B.chon([['', 'Chưa chọn']].concat(B.danhMuc.dinh_muc), '', cls);
        else if (k === 'm4') el = B.chon([['', 'Chưa chấm']].concat(B.danhMuc.muc_qlnl), '',
            trongBang ? 'input input--sm' : 'input');
        else if (k === 'b') el = B.chon([['', 'Tự động'], ['co', 'Có'], ['khong', 'Không']], '',
            trongBang ? 'input input--sm' : 'input');
        else if (k === 'ds' || k === 'dong_chu' || t.dai) {
            el = B.el('textarea', '', cls);
            el.rows = trongBang ? 2 : 4;
        } else {
            el = B.el('input', '', trongBang && SO.indexOf(k) >= 0 ? 'input input--sm input--num' : cls);
            el.type = k === 'date' ? 'date' : 'text';
            if (SO.indexOf(k) >= 0) el.inputMode = 'decimal';
        }
        return el;
    }

    /* Một ô: cu là giá trị máy chủ đang giữ mà trang đã thấy. */
    function taoO(t, cu, khoa, hang, nhan) {
        var el = taoInput(t, !!hang);
        var dang = chuoi(t.kieu, cu);
        /* mã định mức lạ đang có trong hồ sơ vẫn phải hiện ra */
        if (t.kieu === 'dm' && dang && !(B.danhMuc.dinh_muc || []).some(function (c) { return c[0] === dang; })) {
            var la = B.el('option', dang + ' (không có trong danh mục)');
            la.value = dang;
            el.append(la);
        }
        el.value = dang;
        el.id = 'bc-o' + (++B._so);
        el.setAttribute('aria-label', nhan);
        var o = { ten: t.ten, kieu: t.kieu, khoa: khoa, hang: hang, nhan: nhan, cu: cu, el: el,
                  cho: false, gui: false, ban: false, phu: B.el('div'), dau: null };
        var gioHen = null;
        el.addEventListener('change', function () { clearTimeout(gioHen); ghiNhan(o); });
        el.addEventListener('input', function () {
            o.ban = true;
            if (el.tagName !== 'TEXTAREA') return;
            clearTimeout(gioHen);
            gioHen = setTimeout(function () { ghiNhan(o); }, 800);
        });
        el.addEventListener('blur', function () { if (o.ban) ghiNhan(o); });
        veVet(o);
        return o;
    }

    /* Ô sau khi vẽ lại thay cho ô cũ. */
    function moiNhat(o) {
        while (o.thay) o = o.thay;
        return o;
    }

    function chuaXong(o) { return !o.bo && !!(o.ban || o.lech || o.loi || o.cho || o.gui); }

    function moTa(o) {
        return (o.hang ? 'dòng ' + (o.hang.i + 1) + ', ' : '') + o.nhan + ' = "' + o.el.value + '"';
    }

    function veNhac() {
        if (!khung) return;
        var box = khung.nhac;
        box.replaceChildren.apply(box, nhacTam.map(function (t) { return B.el('div', t, 'alert-warn'); }));
        if (matDong.length) {
            box.append(B.el('div', 'Chưa lưu được vì dòng đã bị sửa hoặc xoá ở nơi khác. Chép lại nếu còn cần: '
                + matDong.join('; ') + '.', 'alert-warn'), B.el('div', '', 'actions', [
                B.nut('Đã xem, bỏ qua', null, function () { matDong = []; veNhac(); })]));
        }
        box.hidden = !box.childElementCount;
    }

    function veVet(o) {
        if (o.dau) { o.dau.remove(); o.dau = null; }
        var v = vet[o.khoa];
        if (!v) return;
        var chu = v.cach === 'ai' ? 'Ô do AI điền' : 'Ô do máy tự điền';
        var chip = B.nut('', 'icon-btn', function () {
            if (o.phu.childElementCount) { o.phu.replaceChildren(); return; }
            o.phu.replaceChildren(B.el('div', (v.tep ? 'Lấy từ file ' + v.tep + '. ' : '')
                + (v.trich_dan ? 'Đoạn gốc: "' + v.trich_dan + '"' : 'Không có đoạn trích.'), 'hint'));
        }, v.cach === 'ai' ? 'bi-stars' : 'bi-magic');
        chip.title = chu + '. Bấm để xem lấy từ đâu.';
        chip.setAttribute('aria-label', chu + ': ' + o.nhan + '. Xem nguồn');
        o.dau = chip;
        if (o.choDau) o.choDau.append(chip);
        else o.el.after(chip);
    }

    function hienTrang(text, loi) {
        if (!trangThai) return;
        trangThai.textContent = text;
        trangThai.className = loi ? 'page-status text-err' : 'page-status';
    }

    /* ── hàng đợi tự lưu: một yêu cầu tại một thời điểm ── */
    function ghiNhan(o) {
        if (o.thay || o.roi || o.bo) return;
        o.ban = false;
        if (o.lech) return;
        var moi = giaTri(o.kieu, o.el.value);
        if (!o.gui && !o.cho && chuoi(o.kieu, o.cu) === o.el.value) { o.loi = false; o.phu.replaceChildren(); return; }
        o.moi = moi;
        o.phu.replaceChildren();
        if (!o.cho) { o.cho = true; doi.push(o); }
        hienTrang('Đang lưu…');
        clearTimeout(hen);
        hen = setTimeout(gui, 50);
    }

    function thongBaoO(o, text) {
        o.loiChu = text;
        o.phu.replaceChildren(B.el('div', text, 'alert-warn'));
    }

    function baoLech(o, hienTai) {
        o.lech = true;
        var box = B.el('div', 'Ô này vừa được sửa ở nơi khác: '
            + (chuoi(o.kieu, hienTai) || '(để trống)'), 'alert-warn');
        box.append(B.el('div', '', 'actions', [
            B.nut('Giữ của tôi', null, function () {
                o.lech = false;
                o.cu = hienTai;
                o.phu.replaceChildren();
                ghiNhan(o);
            }),
            B.nut('Lấy bản mới', null, function () {
                o.lech = o.loi = o.ban = false;
                o.cu = hienTai;
                o.el.value = chuoi(o.kieu, hienTai);
                o.phu.replaceChildren();
            })]));
        o.phu.replaceChildren(box);
    }

    function nhanKetQua(o, kq) {
        o.gui = false;
        if (kq.ok) {
            o.cu = kq.gia_tri;
            delete vet[o.khoa];
            veVet(o);
            if (!o.cho) {
                o.loi = false;
                if (!o.ban) o.el.value = chuoi(o.kieu, o.cu);
            }
        } else if (kq.code === 'lech') {
            if (o.cho) { o.cho = false; doi.splice(doi.indexOf(o), 1); }
            baoLech(o, kq.hien_tai);
        } else {
            o.loi = true;
            thongBaoO(o, kq.error + ' Chưa lưu ô này.');
        }
    }

    function gui() {
        if (dangGui) return dangGui;
        if (!doi.length) return Promise.resolve(true);
        clearTimeout(hen);
        var the = B.the;
        var lo = doi.splice(0, 200);
        var ops = [], nguon = [], theoHang = new Map();
        lo.forEach(function (o) {
            o.cho = false;
            o.gui = true;
            o.dangGuiGiaTri = o.moi;
            if (!o.hang) {
                ops.push({ op: 'dat', khoa: o.khoa, cu: o.cu, gia_tri: o.moi });
                nguon.push({ o: o });
                return;
            }
            var op = theoHang.get(o.hang);
            if (!op) {
                op = { op: 'dat_hang', ds: o.hang.ds, i: o.hang.i, hang: o.hang.meta, o: {} };
                theoHang.set(o.hang, op);
                ops.push(op);
                nguon.push({ hang: o.hang, o: {} });
            }
            op.o[o.ten] = { cu: o.cu, gia_tri: o.moi };
            nguon[ops.indexOf(op)].o[o.ten] = o;
        });
        dangGui = B.goi('/ho-so/sua', { body: { sua: ops } }).then(function (d) {
            dangGui = null;
            if (!d || the !== B.the) return true;
            cho = 2000;
            var mat = [];
            d.ket_qua.forEach(function (kq, i) {
                var n = nguon[i];
                if (!n.hang) { nhanKetQua(moiNhat(n.o), kq); return; }
                Object.keys(n.o).forEach(function (k) {
                    var o = moiNhat(n.o[k]);
                    if (kq.ok) {
                        o.hang.i = kq.i;
                        o.hang.meta = kq.hang;
                        nhanKetQua(o, kq.o[k]);
                        if (o.roi && !kq.o[k].ok) mat.push(moTa(o));
                        return;
                    }
                    o.gui = false;
                    if (o.cho) { o.cho = false; doi.splice(doi.indexOf(o), 1); }
                    o.bo = true;
                    mat.push(moTa(o));
                });
            });
            if (mat.length) {
                matDong = matDong.concat(mat);
                veNhac();
                /* các ô khác đang gõ được giữ khi vẽ lại */
                nap();
                if (doi.length) hen = setTimeout(gui, 50);
                return false;
            }
            if (doi.length) return gui();
            B.phat('ho-so-da-luu');
            var con = tatCa().some(function (o) { return o.lech || o.loi; });
            hienTrang(con ? 'Có ô chưa lưu, xem dưới ô' : 'Đã lưu', con);
            return !con;
        }, function (err) {
            dangGui = null;
            if (the !== B.the) return true;
            lo.forEach(function (cu) {
                var o = moiNhat(cu);
                o.gui = false;
                if (o.roi) { matDong.push(moTa(o)); veNhac(); }
                else if (!o.cho) { o.cho = true; o.moi = o.dangGuiGiaTri; doi.push(o); }
            });
            hienTrang(err.code === 'mat_mang' || err.status >= 500 || err.code === 'ban'
                ? 'Chưa lưu được, đang thử lại…' : 'Chưa lưu được: ' + err.message, true);
            cho = Math.min(10000, cho * 2);
            clearTimeout(hen);
            hen = setTimeout(gui, cho);
            return false;
        });
        return dangGui;
    }

    function tatCa() {
        var out = Object.keys(don).map(function (k) { return don[k]; });
        Object.keys(bang).forEach(function (ds) {
            bang[ds].rows.forEach(function (r) {
                Object.keys(r.o).forEach(function (k) { out.push(r.o[k]); });
            });
        });
        return out;
    }

    B.dangKyLuu({
        con: function () {
            return !!dangGui || doi.length > 0 || matDong.length > 0 || tatCa().some(chuaXong);
        },
        gui: async function () {
            tatCa().forEach(function (o) { if (o.ban) ghiNhan(o); });
            var ok = await gui();
            return ok && !doi.length && !matDong.length
                && !tatCa().some(function (o) { return o.lech || o.loi; });
        }
    });

    /* ── dựng biểu mẫu ── */
    function coChu(v) {
        return v !== null && v !== undefined && v !== '' && !(Array.isArray(v) && !v.length);
    }

    /* Nhãn và nút xem nguồn nằm chung một dòng, không chiếm thêm chỗ. */
    function dauO(o, label) {
        o.choDau = B.el('div', '', 'inline', [label]);
        if (o.dau) o.choDau.append(o.dau);
        return o.choDau;
    }

    function veDoiTuong(p, khoa, truong, data) {
        var grid = B.el('div', '', 'grid-2');
        var dai = [];
        truong.forEach(function (t) {
            var k = khoa ? khoa + '.' + t.ten : t.ten;
            var cu = data[t.ten];
            var o = taoO(t, cu === undefined ? null : cu, k, null, t.nhan);
            don[k] = o;
            var label = B.el('label', t.nhan, 'field-label');
            label.htmlFor = o.el.id;
            var f = B.el('div', '', 'field', [dauO(o, label)]);
            f.append(o.el, o.phu);
            if (t.dai) dai.push(f);
            else grid.append(f);
        });
        p.append(grid);
        dai.forEach(function (f) { p.append(f); });
    }

    function veDongChu(p, phan, data) {
        var t = { ten: phan.khoa, kieu: 'dong_chu' };
        var o = taoO(t, data[phan.khoa] || [], phan.khoa, null, phan.nhan);
        don[phan.khoa] = o;
        o.el.rows = 4;
        var label = B.el('label', phan.nhan + ' (mỗi dòng một ý)', 'field-label');
        label.htmlFor = o.el.id;
        var f = B.el('div', '', 'field', [dauO(o, label)]);
        f.append(o.el, o.phu);
        p.append(f);
    }

    /* Gửi nốt phần đang chờ; ô sai hay lệch thì không cản vì vẽ lại vẫn giữ. */
    async function guiXong() {
        await B.guiNot();
        if (!dangGui && !doi.length) return true;
        B.bao('Chưa lưu được phần vừa gõ. Chờ lưu xong rồi bấm lại.', 'nhac');
        return false;
    }

    async function thaoTacDong(op) {
        if (!(await guiXong())) return;
        try {
            var d = await B.goi('/ho-so/sua', { body: { sua: [op] } });
            if (!d) return;
            var kq = d.ket_qua[0];
            if (op.yc) delete ycCho[op.ds];
            if (kq.ok && op.op === 'xoa_hang' && bang[op.ds]) {
                bang[op.ds].rows.splice(op.i, 1);       // chữ của dòng vừa xoá bỏ luôn
                bang[op.ds].rows.forEach(function (r, j) { r.i = j; });
            }
            await nap(kq.ok ? [] : [kq.error]);
            if (kq.ok && op.op === 'them_hang') {
                var r = bang[op.ds].rows[kq.i];
                if (r) B.denO(r.o[Object.keys(r.o)[0]].el);
            }
        } catch (err) { B.loi(err); }
    }

    function veBang(p, phan, rows, meta) {
        var ds = phan.khoa;
        var st = bang[ds] = { rows: [] };
        var head = B.el('tr', '', '', [B.el('th', 'Dòng')].concat(phan.truong.map(function (t) {
            return B.el('th', t.nhan);
        }), [B.el('th', 'Xoá')]));
        var body = B.el('tbody');
        rows.forEach(function (data, i) {
            var hang = { ds: ds, i: i, meta: meta[i], o: {} };
            var tr = B.el('tr', '', '', [B.el('td', i + 1)]);
            phan.truong.forEach(function (t) {
                var cu = data && data[t.ten];
                var o = taoO(t, cu === undefined ? null : cu, ds + '[' + i + '].' + t.ten, hang,
                    phan.nhan + ' dòng ' + (i + 1) + ': ' + t.nhan);
                hang.o[t.ten] = o;
                if (o.el.tagName === 'INPUT') {
                    o.el.title = o.el.value;     // tên dài bị cắt: rê chuột để xem đủ
                    o.el.addEventListener('change', function () { o.el.title = o.el.value; });
                }
                var td = B.el('td', '', 'nowrap');
                td.append(o.el);
                if (o.dau) td.append(' ', o.dau);
                td.append(o.phu);
                tr.append(td);
            });
            var xoa = B.nut('', 'icon-btn', function () {
                var co = Object.keys(hang.o).some(function (k) { return coChu(hang.o[k].cu) || hang.o[k].el.value; });
                if (co && !confirm('Xoá dòng ' + (hang.i + 1) + ' của bảng "' + phan.nhan + '"?')) return;
                thaoTacDong({ op: 'xoa_hang', ds: ds, i: hang.i, hang: hang.meta });
            }, 'bi-trash');
            xoa.title = 'Xoá dòng';
            xoa.setAttribute('aria-label', 'Xoá dòng ' + (i + 1));
            tr.append(B.el('td', '', '', [xoa]));
            body.append(tr);
            st.rows.push(hang);
        });
        var head2 = B.el('div', '', 'panel-head', [B.el('h4', phan.nhan, 'field-label'),
            B.el('span', rows.length ? rows.length + ' dòng' : 'Chưa có dòng nào', 'page-status')]);
        var box = B.el('div', '', 'stack', [head2]);
        if (rows.length) {
            box.append(B.el('div', '', 'table-scroll', [B.el('table', '', 'table-plain',
                [B.el('thead', '', '', [head]), body])]));
        }
        st.them = B.nut('Thêm dòng', null, function () {
            ycCho[ds] = ycCho[ds] || Date.now().toString(36) + Math.random().toString(36).slice(2);
            thaoTacDong({ op: 'them_hang', ds: ds, gia_tri: {}, yc: ycCho[ds] });
        }, 'bi-plus-lg');
        box.append(B.el('div', '', 'actions', [st.them]));
        box.dataset.bang = ds;
        nhom[ds] = box;
        p.append(box);
    }

    /* Tìm lại dòng sau khi vẽ lại, cùng cách máy chủ tìm. */
    function timHang(hang, soCu) {
        var rows = bang[hang.ds] ? bang[hang.ds].rows : [];
        var meta = hang.meta, i = hang.i, dd = JSON.stringify(meta.dd);
        if (rows[i] && rows[i].meta.bam === meta.bam) return rows[i];
        var khop = rows.filter(function (r) { return r.meta.bam === meta.bam; });
        if (khop.length === 1) return khop[0];
        var cungTen = function (r) { return JSON.stringify(r.meta.dd) === dd; };
        if (meta.dd.some(Boolean)) {
            khop = rows.filter(cungTen);
            if (khop.length === 1) return khop[0];
        }
        return rows.length === soCu && rows[i] && cungTen(rows[i]) ? rows[i] : null;
    }

    /* Gắn phần chưa lưu của ô cũ sang ô mới, giữ nguyên trạng thái. */
    function chuyenNhap(cu, soDong) {
        var hang = cu.hang ? timHang(cu.hang, soDong[cu.hang.ds]) : null;
        var o = cu.hang ? hang && hang.o[cu.ten] : don[cu.khoa];
        if (!o) {
            cu.roi = true;
            if (!cu.gui) matDong.push(moTa(cu));
            var j = doi.indexOf(cu);
            if (j >= 0) doi.splice(j, 1);
            return null;
        }
        var moiNhatTuMay = o.cu;
        cu.thay = o;
        o.el.value = cu.el.value;
        ['cu', 'ban', 'cho', 'gui', 'loi', 'moi', 'dangGuiGiaTri'].forEach(function (k) { o[k] = cu[k]; });
        if (o.cho) doi[doi.indexOf(cu)] = o;
        if (cu.lech) {
            if (chuoi(o.kieu, moiNhatTuMay) === o.el.value) {
                o.cu = moiNhatTuMay;
                o.ban = o.loi = false;
            } else baoLech(o, moiNhatTuMay);
        } else if (cu.loi) thongBaoO(o, cu.loiChu);
        return o;
    }

    function veForm(d) {
        var giu = tatCa().filter(chuaXong);
        var soDong = {};
        Object.keys(bang).forEach(function (ds) { soDong[ds] = bang[ds].rows.length; });
        var dau = document.activeElement, dangGo = null, viTri = null;
        don = {};
        bang = {};
        nhom = {};
        vet = d.vet;
        var box = B.el('div', '', 'stack');
        var chips = B.el('div', '', 'chips');
        B.danhMuc.nhom.forEach(function (g) {
            var p = B.panel(g.ten);
            p.tabIndex = -1;
            nhom[g.ma] = p;
            chips.append(B.nut(g.ten, 'chip', function () { p.scrollIntoView({ block: 'start' }); p.focus({ preventScroll: true }); }));
            g.phan.forEach(function (ph) {
                if (ph.loai === 'goc') veDoiTuong(p, '', ph.truong, d.ho_so);
                else if (ph.loai === 'doi_tuong') {
                    veDoiTuong(p, ph.khoa, ph.truong, d.ho_so[ph.khoa] || {});
                    nhom[ph.khoa] = p;
                } else if (ph.loai === 'dong_chu') veDongChu(p, ph, d.ho_so);
                else veBang(p, ph, d.ho_so[ph.khoa] || [], d.hang[ph.khoa] || []);
            });
            box.append(p);
        });
        var moi = giu.map(function (cu) {
            var o = chuyenNhap(cu, soDong);
            if (o && cu.el === dau) {
                dangGo = o;
                viTri = [dau.selectionStart, dau.selectionEnd];
            }
            return o;
        });
        khung.mau.replaceChildren(chips, box);
        if (dangGo) {
            B.denO(dangGo.el);
            if (typeof viTri[0] === 'number') dangGo.el.setSelectionRange(viTri[0], viTri[1]);
        }
        moi.forEach(function (o) { if (o && o !== dangGo && o.ban && !o.lech) ghiNhan(o); });
        B.phat('ho-so-da-ve');
    }

    /* ── Cần xem, Còn thiếu ── */
    async function quyet(id, nhan) {
        await B.guiNot();
        try {
            await B.goi('/can-xem', { body: { id: id, nhan: nhan } });
        } catch (err) { B.loi(err); }
        nap();
    }

    function hienGiaTri(v) {
        if (v === null || v === undefined || v === '') return '(trống)';
        if (Array.isArray(v)) return v.join('; ');
        return typeof v === 'object' ? JSON.stringify(v) : String(v);
    }

    function veCanXem(muc) {
        var box = khung.xem;
        box.replaceChildren();
        box.hidden = !muc.length;
        if (!muc.length) return;
        var p = B.panel('Cần bạn xem (' + muc.length + ')',
            'Máy chưa chắc những giá trị dưới đây. Bấm "Nhận" nếu đúng, "Bỏ" nếu sai.');
        muc.forEach(function (m) {
            var actions = [];
            if (m.nhan_duoc) actions.push(B.nut('Nhận', 'btn-primary btn-sm', function () { quyet(m.id, true); }));
            actions.push(B.nut('Bỏ', null, function () { quyet(m.id, false); }));
            if (m.toi) actions.push(B.nut('Tới ô', null, function () { B.toi(m.toi); }));
            p.append(B.el('div', '', 'draft-item', [
                B.el('div', '', 'draft-head', [B.el('b', m.nhan)]),
                B.el('div', 'Đang có: ' + hienGiaTri(m.cu)),
                B.el('div', 'Máy đề nghị: ' + hienGiaTri(m.gia_tri)),
                m.trich_dan ? B.el('div', 'Đoạn gốc: "' + m.trich_dan + '"', 'hint') : null,
                m.tep ? B.el('div', 'Lấy từ file: ' + m.tep, 'hint') : null,
                m.ly_do ? B.el('div', 'Lý do: ' + m.ly_do, 'hint') : null,
                m.nhan_duoc ? null : B.el('div', 'Mục này không nhận tự động được: nếu đúng, bạn tự gõ vào bảng.', 'hint'),
                B.el('div', '', 'draft-actions', actions)]));
        });
        box.append(p);
    }

    B.veThieu = function (d) {
        var cap = function () { B.chayViec('nhap'); };
        var p = B.panel('Còn thiếu' + (d.co && d.thieu.length ? ' (' + d.thieu.length + ')' : ''));
        if (!d.co) {
            p.append(B.el('p', 'Chưa có danh sách. Bấm nút dưới đây để máy kiểm tra còn thiếu gì.', 'hint'),
                B.el('div', '', 'actions', [B.nut('Kiểm tra còn thiếu', null, cap, 'bi-search')]));
            return p;
        }
        if (d.cu) {
            p.append(B.el('div', 'Danh sách có thể đã cũ vì hồ sơ mới được sửa.', 'alert-warn'),
                B.el('div', '', 'actions', [B.nut('Cập nhật', null, cap, 'bi-arrow-repeat')]));
        }
        if (!d.thieu.length && !d.thieu_gop) {
            p.append(B.el('p', 'Không còn mục nào thiếu.', 'text-ok'));
            return p;
        }
        p.append(B.el('p', 'Bấm vào một mục để tới đúng chỗ cần điền.', 'hint'));
        if (d.thieu_gop) p.append(B.el('div', d.thieu_gop, 'note'));
        var list = B.el('div', '', 'chips');
        d.thieu.forEach(function (t) {
            list.append(t.toi ? B.nut(t.nhan, 'chip', function () { B.toi(t.toi); }) : B.el('span', t.nhan, 'note'));
        });
        if (d.thieu.length > 12) {
            p.append(B.el('details', '', 'more', [B.el('summary', 'Xem ' + d.thieu.length + ' mục còn thiếu'), list]));
        } else p.append(list);
        return p;
    };

    function nhay(dich) {
        var khoa = String(dich.khoa || '');
        var o = don[khoa];
        var m = /^(\w+)\[(\d+)\](?:\.(\w+))?$/.exec(khoa);
        if (!o && m && bang[m[1]]) {
            var r = bang[m[1]].rows[Number(m[2])];
            if (r) o = r.o[m[3]] || r.o[Object.keys(r.o)[0]];
        }
        if (o) { B.denO(o.el); return; }
        var ten = khoa.split(/[.\[]/)[0];
        if (bang[ten]) { B.denO(bang[ten].them); return; }
        var p = nhom[ten] || nhom[dich.nhom];
        if (p) { p.tabIndex = -1; B.denO(p); }
    }

    /* ── lấy phần lặp lại từ dự án khác ── */
    async function veLayTu() {
        var box = khung && khung.lay;
        if (!box) return;
        var d;
        try {
            d = await B.api('/du-an');
        } catch (err) { return; }
        var ds = d.du_an.filter(function (x) { return x.ma !== B.ma && !x.loi; });
        box.replaceChildren();
        box.hidden = !ds.length;
        if (!ds.length) return;
        var sel = B.chon([['', 'Chọn dự án']].concat(ds.map(function (x) {
            return [x.ma, x.ten || x.ma];
        })), '', 'input input--sm input--mid');
        sel.setAttribute('aria-label', 'Dự án để lấy thông tin');
        var p = B.panel('Lấy từ dự án khác',
            'Chép đơn vị tư vấn, kiểm toán viên và thiết bị đo vào các ô, bảng đang trống. Không đè phần đã có.');
        p.append(B.el('div', '', 'actions', [sel, B.nut('Lấy từ dự án khác', null, function () {
            layTu(sel.value);
        }, 'bi-clipboard-plus')]));
        box.append(p);
    }

    async function layTu(tu) {
        if (!tu) { B.bao('Hãy chọn dự án cần lấy.', 'nhac'); return; }
        if (!(await guiXong())) return;
        try {
            var d = await B.goi('/lay-tu', { body: { tu: tu } });
            if (!d) return;
            var x = d.da_lay, co = [];
            if (x.don_vi_tu_van) co.push(x.don_vi_tu_van + ' ô đơn vị tư vấn');
            if (x.kiem_toan_vien) co.push(x.kiem_toan_vien + ' kiểm toán viên');
            if (x.thiet_bi_do) co.push(x.thiet_bi_do + ' thiết bị đo');
            await nap();
            B.bao(co.length ? 'Đã lấy: ' + co.join(', ') + '.'
                : 'Không có gì để lấy: dự án kia để trống, hoặc ở đây đã điền rồi.', co.length ? 'xong' : 'nhac');
        } catch (err) { B.loi(err); }
    }

    /* Đã đọc dữ liệu mà chưa có danh sách còn thiếu thì tự kiểm, mỗi dự án một lần. */
    var daTuKiem = {};

    function tuKiem(nd) {
        if (nd.co || !nd.da_doc || daTuKiem[B.ma] || B.buoc !== 2 || B.dangChay() || B.chuaLuu()) return;
        daTuKiem[B.ma] = true;
        B.chayViec('nhap');
    }

    /* ── nạp ── */
    async function nap(nhac) {
        if (!B.ma || !B.danhMuc) return;
        var lan = ++lanNap;
        var goc = B.$('ho-so');
        if (!khung || !goc.childElementCount) {
            trangThai = B.el('div', '', 'page-status');
            trangThai.setAttribute('role', 'status');
            khung = { nhac: B.el('div'), xem: B.el('div'), thieu: B.el('div'), lay: B.el('div'),
                mau: B.el('div', '', 'stack') };
            goc.replaceChildren(B.el('p', 'Kiểm tra từng ô và điền phần còn thiếu. Gõ xong là máy tự lưu. '
                + 'Số thập phân dùng dấu phẩy (ví dụ 0,85).', 'hint'), trangThai, khung.nhac, khung.xem,
                khung.thieu, khung.lay, khung.mau, B.nutTiep(3, 'Xong hồ sơ, sang bước 3: Giải pháp'));
            khung.nhac.hidden = khung.xem.hidden = khung.lay.hidden = true;
            hienTrang('Đang tải hồ sơ…');
        }
        try {
            var d = await B.goi('/ho-so');
            if (!d || lan !== lanNap) return;
            var cuon = root.scrollY, main = document.querySelector('.app-main'), cuonMain = main.scrollTop;
            ban = d.phien_ban;
            veForm(d);
            hienTrang('');
            nhacTam = nhac || [];
            veNhac();
            main.scrollTop = cuonMain;
            root.scrollTo(0, cuon);
            var xem = await B.goi('/can-xem');
            var nd = await B.goi('/noi-dung');
            if (!xem || !nd || lan !== lanNap) return;
            veCanXem(xem.muc);
            khung.thieu.replaceChildren(B.veThieu(nd));
            var dich = B.layDich(2);
            if (dich) nhay(dich);
            await veLayTu();
            tuKiem(nd);
        } catch (err) { B.loi(err); }
    }

    /* 10 giây một lần: nhận phần người khác (hoặc việc nền) vừa sửa, không đè ô đang gõ. */
    async function lamMoi() {
        if (!B.ma || B.buoc !== 2 || document.hidden || !ban || dangGui || doi.length
            || document.documentElement.dataset.tool !== 'bao-cao-ktnl') return;
        var lan = lanNap;
        var d;
        try {
            d = await B.goi('/ho-so?phien_ban=' + encodeURIComponent(ban));
        } catch (err) { return; }
        if (!d || d.khong_doi || lan !== lanNap || dangGui || doi.length) return;
        /* so cả tên dòng, không chỉ số dòng, để không ghi nhầm vào dòng khác */
        var cungDong = Object.keys(bang).every(function (ds) {
            var rows = bang[ds].rows, moi = d.hang[ds] || [];
            return rows.length === moi.length && rows.every(function (r, j) {
                return r.meta.bam === moi[j].bam || (r.meta.dd.some(Boolean)
                    && JSON.stringify(r.meta.dd) === JSON.stringify(moi[j].dd));
            });
        });
        if (!cungDong) {
            if (!khung.mau.contains(document.activeElement)) nap();
            return;
        }
        ban = d.phien_ban;
        vet = d.vet;
        var dat = function (o, v) {
            if (o.el === document.activeElement || o.cho || o.gui || o.ban || o.lech || o.loi) return;
            o.cu = v === undefined ? null : v;
            o.el.value = chuoi(o.kieu, o.cu);
            veVet(o);
        };
        Object.keys(don).forEach(function (k) {
            var p = k.split('.');
            dat(don[k], p.length > 1 ? (d.ho_so[p[0]] || {})[p[1]] : d.ho_so[k]);
        });
        Object.keys(bang).forEach(function (ds) {
            bang[ds].rows.forEach(function (r, i) {
                if (Object.keys(r.o).some(function (k) { return r.o[k].cho || r.o[k].gui; })) return;
                r.meta = d.hang[ds][i];
                Object.keys(r.o).forEach(function (k) { dat(r.o[k], (d.ho_so[ds][i] || {})[k]); });
            });
        });
    }
    setInterval(lamMoi, 10000);

    B.on('doi-du-an', function () {
        lanNap++;
        doi = [];
        dangGui = null;
        clearTimeout(hen);
        don = {};
        bang = {};
        matDong = [];
        ycCho = {};
        khung = null;
        ban = null;
        B.$('ho-so').replaceChildren();
    });
    B.on('hien-buoc', function (so) {
        if (so !== 2) return;
        var dich = B._dich;
        if (khung && ban && dich && dich.buoc === 2 && (don[dich.khoa] || tatCa().some(function (o) {
            return o.khoa === dich.khoa;
        }))) { nhay(B.layDich(2)); return; }
        B.guiNot().then(function () { nap(); });
    });
    B.on('xong-viec', function () {
        if (B.buoc !== 2) return;
        B.guiNot().then(async function () {
            /* đang gõ thì không vẽ lại cả biểu mẫu, chỉ cập nhật ô khác */
            if (!khung || !khung.mau.contains(document.activeElement)) { nap(); return; }
            await lamMoi();
            try {
                var xem = await B.goi('/can-xem');
                var nd = await B.goi('/noi-dung');
                if (!xem || !nd || !khung) return;
                veCanXem(xem.muc);
                khung.thieu.replaceChildren(B.veThieu(nd));
                tuKiem(nd);
            } catch (err) { B.loi(err); }
        });
    });
})(window);
